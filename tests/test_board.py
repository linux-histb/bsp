#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check board geometry, device identities and Git privacy gates."""

import base64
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
from layout_header import identity_offsets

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
        if plan.board["rc_map"]:
            self.assertGreaterEqual(len(keymaps), 1)
        for keymap in keymaps:
            self.assertIn("protocols", tomllib.loads(keymap.read_text()))
        if plan.board["board"] == "cm311-5-mv033v02":
            self.assertEqual(
                boot.parts(plan),
                "blkdevparts=mmcblk0:1M(fastboot),1M(bootargs),1M(hwconfig),16M(kernel),-(rootfs)",
            )
            self.assertEqual(len(boot.command(True)), 446)
            self.assertIn("mmc read 0 0x1ffffc0 0x1800 0x8000", boot.command(True))
            self.assertEqual(plan.partition("root")["start_lba"] // 2048, 19)
            self.assertEqual(len(keymaps), 7)

    def test_crc_and_boot_model(self) -> None:
        """Detect bit flips and distinguish fallback from controller hangs."""
        plan = boot.current()
        if plan.layout["env_format"] == "none":
            self.assertRaisesRegex(ValueError, "No U-Boot environment", boot.encode)
            return
        if plan.board["board"] != "cm311-5-mv033v02":
            self.skipTest("CM311 stock U-Boot environment fixture")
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
        self.assertEqual(boot.simulate(boot.encode(False), "hang"), "emmc")
        with patch.object(
            boot, "decode", return_value={**boot.decode(data), "verify": "n"}
        ):
            self.assertEqual(boot.simulate(data, "bad-crc"), "unchecked")

    def test_usb_loader(self) -> None:
        """Check the stack gap, word counts, contiguous copies and eMMC fallback."""
        plan = boot.current()
        if plan.layout["env_format"] == "none":
            self.assertRaisesRegex(
                ValueError, "No U-Boot environment", boot.encode, True
            )
            return
        if plan.board["board"] != "cm311-5-mv033v02":
            self.skipTest("CM311 stock U-Boot environment fixture")
        self.assertEqual(boot.encode(), boot.encode(True))
        env = boot.decode(boot.encode())
        self.assertEqual(env["usb_pgood_delay"], "200000")
        self.assertEqual(env["verify"], "y")
        self.assertNotIn("usb_pgood_delay", boot.decode(boot.encode(False)))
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

    def test_multiple_profile_keys(self) -> None:
        """Keep each selected public key and verify even the last entry."""
        prefix = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"
        first, second = [
            b"ssh-ed25519 " + base64.b64encode(prefix + bytes([i]) * 32) + b"\n"
            for i in range(2)
        ]
        expected = first + second
        with tempfile.TemporaryDirectory() as tmp:
            public = Path(tmp) / "keys"
            text = first.rstrip() + b" first\n\n" + second.rstrip() + b" second\n"
            public.write_bytes(text)
            self.assertEqual(hw.keys(public.read_text()), expected)
            self.assertEqual(hw.keys(text.decode().replace("\n\n", ";")), expected)
            with self.assertRaises(ValueError):
                hw.keys(text.decode() + "invalid\n")
            self.assertEqual(hw.authorized_keys(boot.current(), public, None), expected)

    def test_identity(self) -> None:
        """Compare the board identity header and the two factory records."""
        plan = boot.current()
        conf = (TOP / plan.directory) / "device.example.conf"
        d = hw.profile(conf)
        img = hw.encode(d, plan)
        self.assertTrue(hw.matches(img, d, plan))
        self.assertRaises(ValueError, hw.keys, "")
        self.assertEqual(len(img), plan.partition("identity")["num_sectors"] * 512)
        start = plan.layout["identity_offset"]
        mac, serial = identity_offsets(plan.layout["identity_format"])
        record = img[start : start + 512]
        self.assertEqual(
            record[mac : mac + 6], bytes.fromhex(d["MAC"].replace(":", ""))
        )
        self.assertEqual(
            record[serial : serial + 32].rstrip(b"\0"), d["SERIAL"].encode()
        )
        if plan.board["board"] == "cm311-5-mv033v02":
            self.assertEqual(img[160:166], bytes.fromhex("020000000001"))
            self.assertIn(d["SERIAL"].encode(), img[168:200])
            self.assertEqual(len(img), MIB)
            self.assertIn(("mac=" + d["MAC"]).encode(), img[:160])
            self.assertTrue(img.startswith(b"HISTB-HWCONFIG-v1\n"))

    def test_private_identity(self) -> None:
        """Create a CM311 identity with private permissions and refuse overwrite."""
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "hwconfig.img"
            command = [
                sys.executable,
                TOP / "scripts/hwconfig_tool.py",
                TOP / "boards/cmcc/cm311-5-mv033v02/device.example.conf",
                "--output",
                output,
            ]
            env = {**os.environ, "BOARD": "cm311-5-mv033v02"}
            subprocess.run(command, env=env, umask=0o022, check=True)
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            result = subprocess.run(command, env=env, capture_output=True)
            self.assertNotEqual(result.returncode, 0)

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

    def test_reference_checksums(self) -> None:
        """Exempt only the digest, keeping both filenames and paths in scope."""
        path = "boards/vendor-a/board-b/reference/SHA256SUMS.txt"
        digits = b"1" * 17
        digest = b"a" + digits + b"b" * 46
        row = digest + b"  data/ledger.json\n"
        self.assertIsNone(gate.scan(path, row, "100644", set()))
        for name, data in [
            (path, row + digest + b"  data/board-" + digits + b".md\n"),
            (path.replace("board-b", digits.decode()), row),
            (path, row[1:]),
            ("README.md", row),
        ]:
            with self.subTest(name=name, data=data):
                self.assertEqual(
                    gate.scan(name, data, "100644", set()), "numeric serial"
                )
        self.assertEqual(
            gate.scan(path, row, "100644", {digits}), "private device value"
        )

    def test_short_serial(self) -> None:
        """Reject the shortest supported device serial without a local denylist."""
        self.assertEqual(
            gate.scan("profile.conf", b"SERIAL=ABCD\n", "100644", set()),
            "device serial",
        )

    def test_usb_serial_length(self) -> None:
        """USB debugfs can report a UUID or a full 100-character identifier."""
        for value in ("aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee", "x" * 100):
            data = f"S:  SerialNumber={value}\n".encode()
            self.assertEqual(gate.scan("log", data, "100644", set()), "device serial")

    def test_storage_serial(self) -> None:
        """Reject CID suffixes and udev properties without a local profile."""
        cid = "0x1a2b3c4d"
        for line in (
            f"E: ID_SERIAL={cid}",
            f"link /dev/disk/by-id/mmc-Fixture_{cid}-part5",
            f"mmc-Fixture_{cid[:8]}",
        ):
            self.assertEqual(
                gate.scan("log", line.encode(), "100644", set()), "device serial"
            )
        for safe in (
            b"Serial Number: None",
            b"Serial Number: EXAMPLE_ONLY",
            b"ID_SERIAL_SHORT=unknown",
            b"ID_SERIAL=EXAMPLE_ONLY",
            b"OTHER_ID_SERIAL=public",
            b"/dev/disk/by-id/mmc-Fixture_0x12345",
        ):
            self.assertIsNone(gate.scan("log", safe, "100644", set()))

    def test_dts_and_inline_identity(self) -> None:
        """Redact labeled identities in patches and logs even without a profile."""
        mac = bytes([2, 11, 12, 13, 14, 15])
        value = "Unit" + "Fixture42"
        samples = [
            (f"+local-mac-address = [ {mac.hex(' ')} ];", "MAC address"),
            (f"ethernet {{ mac-address = [{mac.hex(' ').upper()}]; }}", "MAC address"),
            (f'-serial-number = "{value}";', "device serial"),
            (f"S:  SerialNumber={value}", "device serial"),
            (f"USB log `S:  SerialNumber={value}` in notes", "device serial"),
            (f"+[  12.345678] usb 1-2: SerialNumber: {value}", "device serial"),
            (f"usb 1-2.3: SerialNumber: {value}", "device serial"),
            (f"Serial Number: {value}", "device serial"),
            (f"E: ID_SERIAL_SHORT={value}", "device serial"),
            (f'udev `ID_SERIAL="{value}"` in notes', "device serial"),
            (f"udev ID_SERIAL_SHORT='{value}'", "device serial"),
            (f"ro.serialno={value}", "device serial"),
            (f"Property `ro.serialno={value}` in notes", "device serial"),
            (f"[ro.serialno]: [{value}]", "device serial"),
            (f"Dump `[ro.serialno]: [{value}]` in notes", "device serial"),
            (f"ro.boot.serialno={value}", "device serial"),
            (f"[ro.boot.serialno]: [{value}]", "device serial"),
            (f"Serial: {value}", "device serial"),
            (f"log: `SERIAL={value}`", "device serial"),
            (f"uboot: serial#={value}, next", "device serial"),
            (f"bootargs=quiet androidboot.serialno={value} ro", "device serial"),
        ]
        for safe in (
            b' serial-number = "EXAMPLE_ONLY";',
            b"mac-address = [02 00 00 00 00 01];",
            b"Serial: console",
            b"S:  SerialNumber=EXAMPLE_ONLY",
            b"New USB device strings: Mfr=1, Product=2, SerialNumber=3",
            b"usb 1-2: SerialNumber: unknown",
            b"[ro.serialno]: [unknown]",
            b"console=ttyS0 serial_port=UART device_serial=public",
        ):
            self.assertIsNone(gate.scan("example.dts", safe, "100644", set()))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q", root], check=True)
            profile = root / "unit"
            profile.write_text(f"MAC={mac.hex(':')}\nSERIAL={value}\n")
            for line, reason in samples:
                (root / "notes").write_text(line)
                subprocess.run(["git", "add", "notes"], cwd=root, check=True)
                env = {"PATH": os.environ["PATH"], "HOME": tmp}
                for private in (False, True):
                    if private:
                        env["HISTB_DEVICE"] = str(profile)
                    result = subprocess.run(
                        [sys.executable, TOP / "scripts/privacy_scan.py", "--index"],
                        env=env,
                        cwd=root,
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(
                        "private device value" if private else reason, result.stderr
                    )
                    self.assertNotIn(value, result.stdout + result.stderr)
                    self.assertNotIn(
                        mac.hex(" "), (result.stdout + result.stderr).lower()
                    )

    def test_ssh_index_and_history(self) -> None:
        """Block OpenSSH security keys and login files without printing either."""
        payload = base64.b64encode(bytes(range(64))).decode()
        files = {
            "notes": f"sk-ssh-ed25519@openssh.com {payload}",
            "keys": f"sk-ecdsa-sha2-nistp256@openssh.com {payload}",
            "rootfs/overlay/root/.ssh/authorized_keys": "fixture",
            "authorized_keys2": "fixture",
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scanner = root / "scripts/privacy_scan.py"
            scanner.parent.mkdir()
            scanner.write_bytes((TOP / "scripts/privacy_scan.py").read_bytes())
            subprocess.run(["git", "init", "-q", "-b", "main", root], check=True)
            changes = "".join(
                f"M 100644 inline {path}\ndata {len(data)}\n{data}\n"
                for path, data in files.items()
            )
            # Keep the tip clean, then stage the deleted files from its parent.
            subprocess.run(
                ["git", "fast-import", "--quiet"],
                cwd=root,
                check=True,
                text=True,
                input=(
                    "commit refs/heads/main\nmark :1\n"
                    "committer Test <test@example.invalid> 1 +0000\ndata 4\nbase\n"
                    f"{changes}\n"
                    "commit refs/heads/main\n"
                    "committer Test <test@example.invalid> 2 +0000\ndata 5\nclean\n"
                    "from :1\ndeleteall\n\n"
                ),
            )
            subprocess.run(["git", "read-tree", "HEAD^"], cwd=root, check=True)
            for args in (("--index",), ("--workspace", "--all-refs")):
                with self.subTest(args=args):
                    result = subprocess.run(
                        [sys.executable, scanner, *args],
                        cwd=root,
                        env={"PATH": os.environ["PATH"], "HOME": tmp},
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stderr.count("key material"), 2)
                    self.assertEqual(result.stderr.count("blocked path"), 2)
                    for private in (payload, "authorized_keys", "openssh.com"):
                        self.assertNotIn(private, result.stdout + result.stderr)

    def test_tag_only_history(self) -> None:
        """Scan a private blob reachable only through a tag with --all-refs."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scanner = root / "scripts/privacy_scan.py"
            scanner.parent.mkdir()
            scanner.write_bytes((TOP / "scripts/privacy_scan.py").read_bytes())
            subprocess.run(["git", "init", "-q", "-b", "main", root], check=True)
            subprocess.run(
                ["git", "fast-import", "--quiet"],
                cwd=root,
                check=True,
                input=(
                    b"commit refs/heads/main\nmark :1\n"
                    b"committer Test <test@example.invalid> 1 +0000\ndata 4\nbase\n"
                    b"commit refs/tags/fixture\n"
                    b"committer Test <test@example.invalid> 2 +0000\ndata 3\ntag\n"
                    b"from :1\nM 100644 inline profile.conf\n"
                    b"data <<END\nSERIAL=TAG_ONLY\nEND\n\n"
                ),
            )
            for args, expected in [((), 0), (("--all-refs",), 1)]:
                with self.subTest(args=args):
                    result = subprocess.run(
                        [sys.executable, scanner, "--workspace", *args],
                        env={**os.environ, "HISTB_PRIVATE": str(root / "empty")},
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(result.returncode, expected, result.stderr)
                    self.assertIn(f"rejected={expected}", result.stdout)
                    if expected:
                        self.assertIn("device serial", result.stderr)
                        self.assertNotIn("TAG_ONLY", result.stderr)

    def test_private_ref_metadata(self) -> None:
        """Reject a bare external identifier in a tag message, tagger or ref."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "bsp"
            scanner = root / "scripts/privacy_scan.py"
            scanner.parent.mkdir(parents=True)
            scanner.write_bytes((TOP / "scripts/privacy_scan.py").read_bytes())
            subprocess.run(["git", "init", "-q", "-b", "main", root], check=True)
            subprocess.run(
                ["git", "fast-import", "--quiet"],
                cwd=root,
                check=True,
                input=(
                    b"commit refs/heads/main\n"
                    b"committer Test <test@example.invalid> 1 +0000\ndata 4\nbase\n"
                ),
            )
            fake = "Unit" + "TagFixture"
            profile = Path(tmp) / "selected"
            profile.write_text("SERIAL=" + fake + "\n")
            env = {
                "PATH": os.environ["PATH"],
                "HOME": tmp,
                "HISTB_DEVICE": str(profile),
            }

            def verify(tags: int, refs: int) -> None:
                result = subprocess.run(
                    [sys.executable, scanner, "--workspace", "--all-refs"],
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, int(tags + refs > 0), result.stderr)
                self.assertIn(f"rejected={tags + refs}", result.stdout)
                self.assertEqual(result.stderr.count("blocked tag metadata"), tags)
                self.assertEqual(result.stderr.count("blocked ref metadata"), refs)
                self.assertNotIn(fake, result.stdout + result.stderr)

            verify(0, 0)
            for count, (user, message) in enumerate(
                [("Test", fake), (fake, "clean")], 1
            ):
                subprocess.run(
                    [
                        "git",
                        "-c",
                        "user.email=test@example.invalid",
                        "-c",
                        f"user.name={user}",
                        "tag",
                        "-a",
                        f"test-{count}",
                        "-m",
                        message,
                    ],
                    cwd=root,
                    env=env,
                    check=True,
                )
                verify(count, 0)
            subprocess.run(["git", "branch", fake], cwd=root, check=True)
            verify(2, 1)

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
                "authorized_keys",
                ".ssh/authorized_keys2",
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
            external = Path(tmp) / "selected"
            mac = bytes([2, 1, 2, 3, 4, 5])
            external.write_text(f"SERIAL={fake}\nMAC={mac.hex(':')}\n")
            (config / "test.conf").write_bytes(external.read_bytes())
            vault = Path(tmp) / "vault"
            (vault / "private").mkdir(parents=True)
            (vault / "private/test.conf").write_bytes(external.read_bytes())
            for key, location, data, ok in [
                ("HISTB_PRIVATE", config, b"example", True),
                ("HISTB_PRIVATE", config, fake.encode(), False),
                ("HISTB_PRIVATE", config, b"not text\0", False),
                ("HISTB_VAULT", vault, fake.encode(), False),
                ("HISTB_DEVICE", external, fake.encode(), False),
                ("HISTB_DEVICE", external, mac.hex().encode(), False),
            ]:
                hook_env = {"PATH": os.environ["PATH"], "HOME": tmp, key: str(location)}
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
                self.assertNotIn(mac.hex().encode(), p.stderr)
                if not ok and b"\0" not in data:
                    self.assertIn(b"private device value", p.stderr)

    def test_soc_firmware_privacy_gate(self) -> None:
        """Allow only SHA-256-pinned SoC microcode without device identifiers."""
        fw_path = "boards/goke/gk6323v100c/firmware/sample.bin"
        blob = b"\x02\x37\x74\x00\xff\xfe\x22\xff"
        digest = hashlib.sha256(blob).hexdigest()
        allowed = {fw_path: digest}
        self.assertIsNone(gate.scan(fw_path, blob, "100644", set(), allowed))
        self.assertEqual(
            gate.scan(fw_path, blob, "100644", set()), "undeclared firmware"
        )
        self.assertEqual(
            gate.scan(fw_path, blob + b"\x00", "100644", set(), allowed),
            "firmware digest mismatch",
        )
        self.assertEqual(
            gate.scan(fw_path, blob, "100755", set(), allowed), "unsupported mode"
        )
        self.assertEqual(
            gate.scan(fw_path, b"target.bin", "120000", set(), allowed),
            "symlinks disabled",
        )
        for bad_path, reason in (
            ("boards/cmcc/cm311-5-mv033v02/firmware/sample.bin", "undeclared firmware"),
            ("boards/goke/gk6323v100c/firmware/sub/sample.bin", "blocked path"),
        ):
            self.assertEqual(
                gate.scan(bad_path, blob, "100644", set(), allowed),
                reason,
            )
        secret = b"unitsecret99"
        leaked = blob + secret
        leaked_sha = hashlib.sha256(leaked).hexdigest()
        self.assertEqual(
            gate.scan(fw_path, leaked, "100644", {secret}, {fw_path: leaked_sha}),
            "private device value",
        )
        digits = "1" * 17
        soc_toml = (
            'chip = "gk6323v100c"\n'
            'aux_firmware = "firmware/sample.bin"\n'
            f"aux_bytes = {len(blob)}\n"
            f'aux_sha256 = "a{digits}{"b" * 46}"\n'
            "soc_firmware = [\n"
            f' "firmware/mcu.bin usr/lib/firmware/goke/mcu.bin c{digits}{"d" * 46}",\n'
            "]\n"
        ).encode()
        self.assertIsNone(
            gate.scan("boards/goke/gk6323v100c/soc.toml", soc_toml, "100644", set())
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "bsp"
            scanner = root / "scripts/privacy_scan.py"
            scanner.parent.mkdir(parents=True)
            scanner.write_bytes((TOP / "scripts/privacy_scan.py").read_bytes())
            subprocess.run(["git", "init", "-q", "-b", "main", root], check=True)
            soc_dir = root / "boards/goke/gk6323v100c/firmware"
            soc_dir.mkdir(parents=True)
            (soc_dir / "sample.bin").write_bytes(blob)
            soc_file = soc_dir.parent / "soc.toml"
            valid_soc = (
                'chip = "gk6323v100c"\n'
                'aux_firmware = "firmware/sample.bin"\n'
                f"aux_bytes = {len(blob)}\n"
                f'aux_sha256 = "{digest}"\n'
            )
            soc_file.write_text(valid_soc)
            env = {"PATH": os.environ["PATH"], "HOME": tmp}
            subprocess.run(["git", "add", "."], cwd=root, check=True)
            self.assertEqual(
                subprocess.run(
                    [sys.executable, scanner, "--index"],
                    cwd=root,
                    env=env,
                    capture_output=True,
                ).returncode,
                0,
            )
            subprocess.run(
                [
                    "git",
                    "-c",
                    "user.name=Test",
                    "-c",
                    "user.email=test@example.invalid",
                    "commit",
                    "-qm",
                    "soc firmware",
                ],
                cwd=root,
                env=env,
                check=True,
            )
            self.assertEqual(
                subprocess.run(
                    [sys.executable, scanner, "--workspace", "--all-refs"],
                    cwd=root,
                    env=env,
                    capture_output=True,
                ).returncode,
                0,
            )
            soc_file.write_text(valid_soc.replace(digest, "0" * 64))
            subprocess.run(["git", "add", str(soc_file)], cwd=root, check=True)
            bad_index = subprocess.run(
                [sys.executable, scanner, "--index"],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(bad_index.returncode, 1)
            self.assertIn("firmware digest mismatch", bad_index.stderr)
            subprocess.run(["git", "rm", "-qf", str(soc_file)], cwd=root, check=True)
            removed = subprocess.run(
                [sys.executable, scanner, "--index"],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(removed.returncode, 1)
            self.assertIn("undeclared firmware", removed.stderr)
