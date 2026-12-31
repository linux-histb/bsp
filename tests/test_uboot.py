# SPDX-License-Identifier: GPL-2.0-only
"""Protect bootloader selection and offline builds."""

import copy
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from board_plan import LOCK, TOP, current, resolve
from sources import prepare, sha
from uboot_donor import default_donor
from uboot_provenance import variant_products


class Bootloader(unittest.TestCase):
    """Keep U-Boot independent of daily kernel and rescue inputs."""

    def test_independent(self) -> None:
        """Build the bootloader separately from kernel and rescue inputs."""
        plan = current()
        expected = {"linux", "trusted-firmware-a", *plan.board["external_modules"]}
        if plan.board["uboot_defconfig"]:
            expected.add("u-boot")
        self.assertEqual(set(plan.sources), expected)
        if plan.board["board"] == "cm311-5-mv033v02":
            self.assertIn("u-boot", plan.sources)

    def test_bad_pin(self) -> None:
        """Reject a changed tag syntax, non-object ID or unexpected branch."""
        for key, value in (("base", "abc"), ("tag", "--tags"), ("branch", "other")):
            lock = copy.deepcopy(LOCK)
            lock["sources"]["u-boot"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                resolve("cm311-5-mv033v02", lock=lock)

    def test_missing_mirror(self) -> None:
        """Do not use a network fallback if the requested mirror is absent."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with (
                patch.dict(os.environ, HISTB_MIRROR=tmp),
                self.assertRaises(FileNotFoundError),
            ):
                prepare(resolve("cm311-5-mv033v02"), root=root, uboot=True)
            self.assertEqual([p.name for p in root.iterdir()], [".sources.lock"])

    def test_bundled_firmware_contract(self) -> None:
        """GK6323 boards resolve the tracked Auxcode slice without UBOOT_DONOR."""
        plan = resolve("cm311-5-mv033v02")
        donor = default_donor(plan)
        self.assertEqual(
            donor, TOP / "boards/goke/gk6323v100c/firmware/ddr-auxcode-48k.bin"
        )
        assert donor is not None
        self.assertEqual(donor.stat().st_size, plan.soc["aux_bytes"])
        self.assertEqual(sha(donor), plan.soc["aux_sha256"])
        self.assertEqual(
            variant_products(plan, "uboot"),
            ("u-boot.bin", "bootloader.img"),
        )
