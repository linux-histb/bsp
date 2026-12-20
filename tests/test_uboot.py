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
from board_plan import LOCK, current, resolve
from sources import prepare


class Bootloader(unittest.TestCase):
    """Keep U-Boot independent of daily kernel and rescue inputs."""

    def test_independent(self) -> None:
        """Build the bootloader separately from kernel and rescue inputs."""
        self.assertIn("u-boot", current().sources)
        self.assertEqual(
            set(LOCK["sources"]), {"linux", "trusted-firmware-a", "u-boot"}
        )

    def test_bad_pin(self) -> None:
        """Reject a changed tag syntax, non-object ID or unexpected branch."""
        for key, value in (("base", "abc"), ("tag", "--tags"), ("branch", "other")):
            lock = copy.deepcopy(LOCK)
            lock["sources"]["u-boot"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                resolve(LOCK["default_board"], lock=lock)

    def test_missing_mirror(self) -> None:
        """Do not use a network fallback if the requested mirror is absent."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with (
                patch.dict(os.environ, HISTB_MIRROR=tmp),
                self.assertRaises(FileNotFoundError),
            ):
                prepare(resolve(LOCK["default_board"]), root=root, uboot=True)
            self.assertEqual([p.name for p in root.iterdir()], [".sources.lock"])
