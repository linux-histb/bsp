#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Test the board build and recovery contract with local fixtures."""

import copy
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from board_plan import LOCK, TOP, current, resolve
from compile_board import standby
from image_contract import check_modules, compress, validate_memory
from package import boot_bytes, verify_boot
from sources import git, prepare


class BoardPlan(unittest.TestCase):
    """Isolate board discovery, build inputs and production write permission."""

    def setUp(self) -> None:
        """Use only a private copy of the verified board definition."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.name = current().board["board"]
        self.board = self.root / current().directory
        shutil.copytree(TOP / "boards", self.root / "boards")
        shutil.copytree(TOP / "boot", self.root / "boot")
        self.file = self.board / "board.toml"
        self.lock = copy.deepcopy(LOCK)

    def test_reserved_artifacts(self) -> None:
        """Role names must be unique on the host and the FAT32 volume."""
        path = self.board / "layout.toml"
        original = path.read_text()
        for key, name in (
            ("daily_file", "ReScUe.IMG"),
            ("daily_file", "BOOTLOADER.img"),
            ("daily_file", "hwconfig.img"),
            ("daily_file", current().layout["usb_file"].lower()),
            ("usb_file", "BOOTARGS.IMG"),
            ("usb_file", "ROOTFS.IMG"),
            ("usb_file", "RESCUE.IMG"),
            ("usb_file", "KERNEL.IMG"),
        ):
            with self.subTest(key=key, name=name):
                path.write_text(
                    re.sub(rf"(?m)^{key}\s*=.*$", f'{key} = "{name}"', original)
                )
                with self.assertRaisesRegex(ValueError, "storage contract"):
                    resolve(self.name, self.root, self.lock)

    def test_usb_window(self) -> None:
        """Reject overlap with low memory, the loader stack and the load limit."""
        base = current()
        soc = base.soc
        path = (
            self.root
            / "boards"
            / base.board["soc_vendor"]
            / base.board["soc"]
            / "soc.toml"
        )
        original = path.read_text()
        for key, new in (
            ("usb_buffer", f"0x{soc['dtb']:x}"),
            ("usb_chunk", f"0x{soc['usb_lmb_start'] - soc['usb_buffer']:x}"),
            ("usb_chunk", f"0x{soc['usb_chunk'] + 1:x}"),
            ("usb_chunks", str(soc["usb_chunks"] + 1)),
            ("usb_pgood_delay", "0"),
        ):
            with self.subTest(key=key, new=new):
                updated, count = re.subn(
                    rf"^{key}\s*=.*$",
                    f"{key} = {new}",
                    original,
                    count=1,
                    flags=re.M,
                )
                self.assertEqual(count, 1)
                path.write_text(updated)
                with self.assertRaisesRegex(ValueError, "USB staging"):
                    resolve(self.name, self.root, self.lock)

    def test_selection(self) -> None:
        """Reject unverified boards and additional source repositories."""
        with self.assertRaisesRegex(ValueError, "one board"):
            resolve("unverified", self.root, self.lock)
        self.lock["sources"]["extra"] = {}
        with self.assertRaisesRegex(ValueError, "source set"):
            resolve(self.name, self.root, self.lock)

    def test_board_data(self) -> None:
        """Board settings must come from TOML, including the bootloader target."""
        plan = current()
        self.assertTrue(plan.board["identity_header"])
        self.assertTrue(plan.layout["root_label"])
        if plan.board["rc_map"]:
            self.assertIn(plan.board["rc_map"], plan.board["rescue_modules"])
        self.assertGreater(plan.board["emmc_hz"], 0)
        if plan.board["uboot_defconfig"]:
            self.assertTrue(plan.board["uboot_defconfig"].endswith("_defconfig"))
            self.file.write_text(
                self.file.read_text().replace(
                    plan.board["uboot_defconfig"], "../invalid"
                )
            )
            with self.assertRaisesRegex(ValueError, "identifier"):
                resolve(self.name, self.root, self.lock)

    def test_empty_standby_keys(self) -> None:
        """An omitted or empty NEC list must never select another board's keys."""
        plan = resolve(self.name, self.root, self.lock)
        plan.board["pmoc_wake_keys"] = []
        with self.assertRaisesRegex(ValueError, "HISTB_PMOC_KEYS"):
            standby(plan)
        original = self.file.read_text()
        for setting in ("", "pmoc_wake_keys = []"):
            with self.subTest(setting=setting):
                self.file.write_text(
                    re.sub(r"(?m)^pmoc_wake_keys\s*=\s*\[[^\]]*\]", setting, original)
                )
                with self.assertRaisesRegex(ValueError, "pmoc_wake_keys"):
                    resolve(self.name, self.root, self.lock)

    def test_standby_protocol(self) -> None:
        """Require explicit DATAL words when selecting an alternate protocol."""
        original = self.file.read_text()
        no_keys = re.sub(r"(?ms)^pmoc_wake_keys\s*=\s*\[[^\]]*\]\s*\n", "", original)
        plan = resolve(self.name, self.root, self.lock)
        self.assertIn("HISTB_PMOC_IR_PROTOCOL=nec", standby(plan))
        for protocol in ("tc9012", "nec-2-header", "sony-12"):
            with self.subTest(protocol=protocol):
                selected = f'pmoc_ir_protocol = "{protocol}"\n' + no_keys
                self.file.write_text(selected)
                with self.assertRaisesRegex(ValueError, "standby profile"):
                    resolve(self.name, self.root, self.lock)
                self.file.write_text("pmoc_wake_keys = [0x1243]\n" + selected)
                plan = resolve(self.name, self.root, self.lock)
                self.assertIn(f"HISTB_PMOC_IR_PROTOCOL={protocol}", standby(plan))
                self.assertIn("HISTB_PMOC_KEYS=0x00001243", standby(plan))
        self.file.write_text('pmoc_ir_protocol = "raw"\n' + no_keys)
        with self.assertRaisesRegex(ValueError, "standby profile"):
            resolve(self.name, self.root, self.lock)

    def test_optional_compilers(self) -> None:
        """Make optional Kconfig tool probes independent of the host PATH."""
        initial = resolve(self.name, self.root, self.lock).board["kernel_tools"]
        self.assertIsInstance(initial, list)
        text = self.file.read_text()
        if "kernel_tools" not in text:
            self.file.write_text(text + 'kernel_tools = ["pahole"]\n')
            self.assertEqual(
                resolve(self.name, self.root, self.lock).board["kernel_tools"],
                ["pahole"],
            )
            self.file.write_text(
                self.file.read_text().replace('"pahole"', '"unexpected"')
            )
            with self.assertRaisesRegex(ValueError, "optional kernel tool"):
                resolve(self.name, self.root, self.lock)

    def test_offline_selection(self) -> None:
        """Use real checkout directories and prove no unused fetch is attempted."""
        base = current()
        defconfig = base.board["uboot_defconfig"]
        if defconfig:
            self.file.write_text(self.file.read_text().replace(defconfig, ""))
        expected = sorted(set(base.sources) - {"u-boot"})
        root = self.root / "src"
        root.mkdir()
        for name in expected:
            git(root, "init", "-q", name)
            git(
                root / name,
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "commit",
                "-qm",
                "fixture",
                "--allow-empty",
            )
            bucket = (
                self.lock["sources"]
                if name in self.lock["sources"]
                else self.lock["optional_sources"]
            )
            bucket[name].update(
                commit=git(root / name, "rev-parse", "HEAD"),
                tree=git(root / name, "rev-parse", "HEAD^{tree}"),
            )
        prepare(resolve(self.name, self.root, self.lock), root=root)
        self.assertEqual(
            {p.name for p in root.iterdir() if p.is_dir()},
            set(expected),
        )

    def test_policy(self) -> None:
        """Changing the approved geometry must disable flashing."""
        if current().flash_enabled:
            (self.board / "flash-policy.toml").write_text("[approved]\n")
        else:
            text = self.file.read_text()
            updated, count = re.subn(
                r"^flash_enabled\s*=\s*false\s*$",
                "flash_enabled = true",
                text,
                count=1,
                flags=re.M,
            )
            self.file.write_text(
                updated if count else text.rstrip("\n") + "\nflash_enabled = true\n"
            )
        with self.assertRaisesRegex(ValueError, "flash policy"):
            resolve(self.name, self.root, self.lock)

    def test_disabled_binary(self) -> None:
        """The gate must precede USB access on a write-disabled board."""
        header = subprocess.check_output(
            [sys.executable, TOP / "scripts/layout_header.py"]
        )
        if current().flash_enabled:
            self.assertIn(b"#define FLASH_ENABLED 1", header)
            header = header.replace(
                b"#define FLASH_ENABLED 1", b"#define FLASH_ENABLED 0"
            )
        else:
            self.assertIn(b"#define FLASH_ENABLED 0", header)
        (self.root / "layout.h").write_bytes(header)
        binary = self.root / "guard"
        subprocess.run(
            [
                "gcc",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-DFILE_TEST",
                "-I",
                self.root,
                TOP / "rescue/flash.c",
                "-o",
                binary,
            ],
            check=True,
        )
        result = subprocess.run(
            [binary, "--simulate"], cwd=self.root, capture_output=True
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"flashing disabled", result.stderr + result.stdout)

    def test_duplicate(self) -> None:
        """Fail rather than silently selecting a duplicate ID."""
        shutil.copytree(self.board, self.root / "boards/another" / self.name)
        with self.assertRaisesRegex(ValueError, "one board"):
            resolve(self.name, self.root, self.lock)

    def test_bad_lock(self) -> None:
        """Reject malformed source pins."""
        self.lock["sources"]["linux"]["commit"] = "short"
        with self.assertRaises(ValueError):
            resolve(self.name, self.root, self.lock)

    def test_bad_geometry(self) -> None:
        """Fail closed on a different partition order."""
        plan = current()
        path = self.board / "layout.toml"
        text = path.read_text()
        if plan.layout["kind"] == "emmc-5part":
            path.write_text(text.replace('"kernel"', '"other"'))
            pattern = "geometry"
        else:
            p0 = plan.layout["partitions"][0]["index"]
            p1 = plan.layout["partitions"][1]["index"]
            updated, count = re.subn(
                rf'\bindex\s*=\s*(?:"p{p1}"|{p1})(?=\s*(?:[,}}#\r\n]|$))',
                f"index = {p0}",
                text,
                count=1,
            )
            self.assertEqual(count, 1)
            path.write_text(updated)
            pattern = "partition"
        with self.assertRaisesRegex(ValueError, pattern):
            resolve(self.name, self.root, self.lock)

    def test_soc_firmware_contract(self) -> None:
        """Validate tracked SoC microcode files and allow firmware-free SoCs."""
        base = current()
        chip_dir = self.root / "boards" / base.board["soc_vendor"] / base.board["soc"]
        soc_file = chip_dir / "soc.toml"
        original = soc_file.read_text()
        cleared = re.sub(
            r"(?m)^aux_firmware\s*=.*$", 'aux_firmware = ""', original, count=1
        )
        cleared = re.sub(
            r"(?ms)^soc_firmware\s*=\s*\[[^\]]*\]", "soc_firmware = []", cleared
        )
        soc_file.write_text(cleared)
        plan = resolve(self.name, self.root, self.lock)
        self.assertEqual(plan.soc["aux_firmware"], "")
        self.assertEqual(plan.soc["soc_firmware"], [])

        soc_file.write_text(original)
        aux_path = chip_dir / base.soc["aux_firmware"]
        aux_bytes = aux_path.read_bytes()
        aux_path.write_bytes(bytes([aux_bytes[0] ^ 1]) + aux_bytes[1:])
        with self.assertRaisesRegex(ValueError, "Auxcode firmware"):
            resolve(self.name, self.root, self.lock)
        aux_path.write_bytes(aux_bytes)

        soc_file.write_text(
            original.replace(base.soc["aux_firmware"], "../outside.bin", 1)
        )
        with self.assertRaisesRegex(ValueError, "Auxcode firmware"):
            resolve(self.name, self.root, self.lock)

        entry = base.soc["soc_firmware"][0]
        src_rel, dst_rel, digest = entry.split()
        for bad_entry in (
            f"{src_rel} etc/bad.bin {digest}",
            f"{src_rel} {dst_rel} {'0' * 64}",
            f'{entry}", "{src_rel} {dst_rel} {digest}',
        ):
            soc_file.write_text(original.replace(entry, bad_entry, 1))
            with self.assertRaisesRegex(ValueError, "SoC firmware"):
                resolve(self.name, self.root, self.lock)


class Structure(unittest.TestCase):
    """Protect release invariants independently of one reference digest."""

    def test_crc(self) -> None:
        """Corrupt either CRC domain and require rejection."""
        data = boot_bytes(b"sample", "sample")
        self.assertEqual(
            compress(b"sample")[:10], bytes.fromhex("1f 8b 08 00 00 00 00 00 02 03")
        )
        for index in (4, 66):
            bad = bytearray(data)
            bad[index] ^= 1
            with self.assertRaises(ValueError):
                verify_boot(bytes(bad), b"sample")

    def test_window(self) -> None:
        """The ARM64 image size field can extend past its stored bytes."""
        plan = current()
        image = bytearray(64)
        image[56:60] = b"ARM\x64"
        struct.pack_into("<Q", image, 16, plan.soc["bl31"])
        blobs = {
            "arm64_dtb": bytes.fromhex("d00dfeed00000008"),
            "arm64_bl31": b"x",
            "arm64_image": bytes(image),
        }
        if plan.board["allow_daily_initrd"]:
            blobs["rescue_ramfs"] = b"x"
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            validate_memory(plan, blobs, 1024, False)

    def test_modules(self) -> None:
        """Reject unresolved dependencies, alias drift and mixed ABIs."""
        plan = current()
        elf = (
            b"\x7fELF\x02\x01"
            + bytes(12)
            + b"\xb7\0vermagic="
            + plan.board["release"].encode()
            + b" SMP\0"
        )
        files = {
            name + ".ko": elf
            for name in plan.board["rescue_modules"] + plan.board["required_modules"]
        }
        count = len(files)
        files["modules.dep"] = "".join(name + ":\n" for name in files).encode()
        files["modules.alias"] = "".join(
            f"alias {entry}\n" for entry in plan.board["modaliases"]
        ).encode()
        self.assertEqual(check_modules(plan, files), count)
        sample = next(iter(files))
        cases = [
            ("modules.dep", f"{sample}: missing.ko\n".encode()),
            (sample, elf.replace(b"SMP", b"BAD")),
        ]
        if plan.board["modaliases"]:
            cases.insert(0, ("modules.alias", b""))
        for key, value in cases:
            with self.assertRaises(ValueError):
                check_modules(plan, {**files, key: value})
