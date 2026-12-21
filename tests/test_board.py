#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check board geometry, device identities and Git privacy gates."""

import hashlib
import os
import struct
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bootargs_tool as boot
import hwconfig_tool as hw
import privacy_scan as gate

TOP = Path(__file__).resolve().parents[1]
MIB = 1 << 20


class Board(unittest.TestCase):
    """Test HiSTB compatibility and index-based privacy checks."""

    def test_language_boundary(self) -> None:
        """Check documentation, diagrams and tracked file names alike."""
        sample = "\u4e2d".encode()
        self.assertIsNone(gate.scan("README.zh-CN.md", sample, "100644", set()))
        for name in ("README.md", "boards/README.zh-CN.md", "board.svg", "board.toml"):
            self.assertEqual(
                gate.scan(name, sample, "100644", set()),
                "CJK text outside README.zh-CN.md",
            )

    def test_layout(self) -> None:
        """Check the layout, boot command length and candidate keymaps."""
        plan = boot.current()
        keymaps = list(((TOP / plan.directory) / "ir").glob("*.toml"))
        self.assertGreaterEqual(len(keymaps), 1)
        for keymap in keymaps:
            self.assertIn("protocols", tomllib.loads(keymap.read_text()))
        if plan.layout["env_format"] != "none":
            self.assertEqual(
                boot.parts(plan),
                "blkdevparts=mmcblk0:1M(fastboot),1M(bootargs),1M(hwconfig),16M(kernel),-(rootfs)",
            )
            self.assertEqual(len(boot.command(True)), 446)
            self.assertIn("mmc read 0 0x1ffffc0 0x1800 0x8000", boot.command(True))
            self.assertEqual(plan.partition("root")["start_lba"] // 2048, 19)
            self.assertEqual(len(keymaps), 7)
        else:
            self.assertEqual(len(plan.layout["partitions"]), 25)
            self.assertTrue(
                boot.parts(plan).startswith(
                    "blkdevparts=mmcblk0:1M(fastboot),524288(bootargs),524288(bootargsbak),"
                )
            )
            self.assertEqual(plan.partition("kernel")["index"], 15)
            self.assertEqual(plan.partition("identity")["index"], 17)
            self.assertEqual(plan.partition("root")["index"], 25)

    def test_crc_and_boot_model(self) -> None:
        """Detect bit flips and distinguish fallback from controller hangs."""
        if boot.current().layout["env_format"] == "none":
            self.assertRaisesRegex(ValueError, "No U-Boot environment", boot.encode)
            return
        for flag, crc, expected in [
            (
                False,
                0x929E259F,
                "5beb5ce01b731c235c1b9e805c8ffcdb509a2177c0df4ff1973daf0ccd342427",
            ),
            (
                True,
                0x3E419D2F,
                "ab0b5360b42e93ff606663bd93f682a341c211c895ed51abf420ab7e1bea5f0b",
            ),
        ]:
            data = boot.encode(flag)
            self.assertEqual(hashlib.sha256(data).hexdigest(), expected)
            self.assertEqual(struct.unpack_from("<I", data)[0], crc)
            for offset in [0, 4, 288, 524288, 524300, 1048575]:
                bad = bytearray(data)
                bad[offset] ^= 1
                self.assertRaises(ValueError, boot.decode, bad)
            bad = bytearray(data)
            bad[9] ^= 1
            bad[524288 + 9] ^= 1
            self.assertRaisesRegex(ValueError, "CRC32", boot.decode, bad)
        for medium in [
            "absent",
            "ordinary",
            "missing-file",
            "bad-header",
            "bad-crc",
            "rescue",
            "hang",
        ]:
            self.assertEqual(
                boot.simulate(data, medium),
                {"rescue": "rescue", "hang": "blocked"}.get(medium, "emmc"),
            )
        self.assertEqual(boot.simulate(boot.encode(), "hang"), "emmc")
        with patch.object(
            boot, "decode", return_value={**boot.decode(data), "verify": "n"}
        ):
            self.assertEqual(boot.simulate(data, "bad-crc"), "unchecked")

    def test_usb_loader(self) -> None:
        """Check the stack gap, word counts, contiguous copies and eMMC fallback."""
        if boot.current().layout["env_format"] == "none":
            self.assertEqual(boot.current().usb_limit, 0xFC0000)
            self.assertRaisesRegex(
                ValueError, "No U-Boot environment", boot.encode, True
            )
            return
        env = boot.decode(boot.encode(True))
        self.assertEqual(env["usb_pgood_delay"], "200000")
        self.assertEqual(env["verify"], "y")
        self.assertNotIn("usb_pgood_delay", boot.decode(boot.encode()))
        cmds = env["bootcmd"].split("; ")
        self.assertEqual(
            cmds[:4],
            [
                "usb start",
                "mw.l 0x80000 0 0x10",
                "mw.l 0x1ffffc0 0 0x10",
                "mw.l 0x21fffc0 0 1",
            ],
        )
        dest = 0x1FFFFC0
        file = boot.current().layout["usb_file"]
        for i, pos in enumerate(["0", "0x540000", "0xa80000"]):
            load, copy = cmds[4 + i * 2 : 6 + i * 2]
            self.assertEqual(
                load,
                f"fatload usb 0:1 0x80000 {file} 0x540000 {pos}",
            )
            self.assertEqual(copy, f"cp.l 0x80000 {dest:#x} 0x150000")
            dest += 4 * 0x150000
        self.assertEqual(dest - boot.current().layout["load"], boot.current().usb_limit)
        self.assertEqual(boot.current().usb_limit, 0xFC0000)
        self.assertEqual(
            boot.current().soc["usb_buffer"] + boot.current().soc["usb_chunk"], 0x5C0000
        )
        self.assertEqual(boot.current().soc["usb_lmb_start"] - 0x5C0000, 248 * 1024)
        self.assertEqual(
            cmds[10:],
            [
                "bootm 0x1ffffc0",
                *cmds[2:4],
                "mmc read 0 0x1ffffc0 0x1800 0x8000",
                "bootm 0x1ffffc0",
            ],
        )
        with patch.object(
            boot,
            "decode",
            return_value={
                **env,
                "bootcmd": env["bootcmd"].replace("0x253ffc0", "0x253ffc4"),
            },
        ):
            self.assertEqual(boot.simulate(b"", "rescue"), "emmc")

    def test_identity(self) -> None:
        """Compare the board identity header and the two factory records."""
        plan = boot.current()
        conf = (TOP / plan.directory) / "device.example.conf"
        d = hw.profile(conf)
        img = hw.encode(d)
        self.assertTrue(hw.matches(img, d, plan))
        self.assertRaises(ValueError, hw.keys, "")
        if plan.layout["identity_format"] == "skyworth-macid-v1":
            self.assertEqual(int.from_bytes(img[:4], "little"), 0x000022EA)
            self.assertEqual(img[4:36].split(b"\x00", 1)[0], d["SERIAL"].encode())
            self.assertEqual(img[132:138], bytes.fromhex("020000000001"))
            self.assertEqual(len(img), 8 * MIB)
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "refused.img"
                run = subprocess.run(
                    [
                        sys.executable,
                        TOP / "scripts/hwconfig_tool.py",
                        "--output",
                        out,
                        conf,
                    ],
                    capture_output=True,
                )
                self.assertNotEqual(run.returncode, 0)
                self.assertFalse(out.exists())
        else:
            self.assertEqual(img[160:166], bytes.fromhex("020000000001"))
            self.assertIn(d["SERIAL"].encode(), img[168:200])
            self.assertEqual(len(img), MIB)
            self.assertIn(("mac=" + d["MAC"]).encode(), img[:160])
            self.assertTrue(img.startswith(b"HISTB-HWCONFIG-v1\n"))

    def test_git_object_ids(self) -> None:
        """A decimal run is only exempt inside a complete lock object ID."""
        digits = b"1" * 17
        row = b'  "commit": "' + b"a" + digits + b"b" * 22 + b'",'
        self.assertIsNone(gate.scan("sources.lock", row, "100644", set()))
        for path, content in [
            ("README.md", row),
            ("sources.lock", row + b"\\n" + digits),
            ("sources.lock", row[0:-4] + b'"'),
        ]:
            self.assertEqual(
                gate.scan(path, content, "100644", set()), "numeric serial"
            )
        self.assertEqual(
            gate.scan("sources.lock", row, "100644", {digits}), "private device value"
        )
        policy_path = "boards/vendor-a/board-b/flash-policy.toml"
        policy_row = b'board-b = "' + b"c" + digits + b"d" * 46 + b'"'
        self.assertIsNone(gate.scan(policy_path, policy_row, "100644", set()))
        wrong_key = b'other-board = "' + b"c" + digits + b"d" * 46 + b'"'
        for path, content in [
            ("README.md", policy_row),
            (policy_path, policy_row + b"\n" + digits),
            (policy_path, policy_row + b"\n" + policy_row),
            (policy_path, wrong_key),
            (policy_path, policy_row[0:-4] + b'"'),
        ]:
            self.assertEqual(
                gate.scan(path, content, "100644", set()), "numeric serial"
            )
        self.assertEqual(
            gate.scan(policy_path, policy_row, "100644", {digits}),
            "private device value",
        )

    def test_private_and_binary_rejections(self) -> None:
        """Reject identifiers, keys, unsafe links and binary assets."""
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)
            fake = "UNIQUE" + "0123456789"
            mac = ":".join(["aa", "10", "09", "08", "07", "06"])
            (p / "test.conf").write_text("MAC=" + mac + "\nSERIAL=" + fake + "\n")
            bad = gate.blacklist(p)
            for val in [
                mac,
                mac.replace(":", ""),
                fake,
                "1" * 17,
                "-" * 5 + "BEGIN RSA PRIVATE KEY" + "-" * 5,
                "12" + ":ab" * 5,
                "x" * (gate.MAX + 1),
                "a\0b",
                "line\r\n",
            ]:
                self.assertTrue(gate.scan("notes.md", val.encode(), "100644", bad))
            for pth in [
                "f.img",
                "f.uImage",
                "f.bin",
                "a.tar.zst",
                "devices/h.conf",
                "f.ko",
                "foo.zip",
            ]:
                self.assertTrue(gate.scan(pth, b"", "100644", bad))
            self.assertTrue(gate.scan("x", b"../outside", "120000", bad))
            self.assertTrue(gate.scan("x", b"", "160000", bad))
            self.assertIsNone(gate.scan("README.md", b"OK\n", "100644", bad))

    def test_staged_content(self) -> None:
        """Ensure an unstaged edit cannot hide a staged violation."""
        with tempfile.TemporaryDirectory() as t:
            repo = Path(t)
            f = repo / "n"
            subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
            f.write_bytes(b"bad\0data")
            subprocess.run(["git", "-C", repo, "add", "n"], check=True)
            f.write_text("good")
            self.assertTrue(gate.scan(*next(gate.staged(repo)), set()))

    def test_precommit_hook_in_disposable_repository(self) -> None:
        """Exercise the installed hook without touching workspace history."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "bsp"
            subprocess.run(["git", "init", "-q", "-b", "main", root], check=True)
            (root / "scripts").mkdir()
            for name in ("privacy_scan.py", "install_hooks.sh"):
                (root / "scripts" / name).write_bytes(
                    (TOP / "scripts" / name).read_bytes()
                )
            subprocess.run(
                ["bash", "scripts/install_hooks.sh"],
                cwd=root,
                check=True,
                capture_output=True,
            )
            config = Path(tmp) / "private-fixtures"
            config.mkdir(parents=True)
            fake = "Temporary" + "ExampleId"
            (config / "test.conf").write_text("SERIAL=" + fake + "\n")
            hook_env = {**os.environ, "HISTB_PRIVATE": str(config)}
            for data, ok in [
                (b"example", True),
                (fake.encode(), False),
                (b"not text\0", False),
            ]:
                (root / "notes").write_bytes(data)
                subprocess.run(["git", "add", "notes"], cwd=root, check=True)
                (root / "notes").write_bytes(b"clean working copy")
                p = subprocess.run(
                    ["git", "hook", "run", "pre-commit"],
                    cwd=root,
                    env=hook_env,
                    capture_output=True,
                )
                self.assertEqual(p.returncode == 0, ok, p.stderr)
                self.assertNotIn(fake.encode(), p.stderr)
