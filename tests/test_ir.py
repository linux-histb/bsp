# SPDX-License-Identifier: GPL-2.0-only
"""Verify factory NEC profiles and board-specific handset additions."""

import re
import sys
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from board_plan import TOP, current
from sources import host_source


class FactoryIR(unittest.TestCase):
    """Enforce exact scan code and Linux key code parity."""

    def test_profiles(self) -> None:
        """Preserve each factory binding and any separately verified board keys."""
        plan = current()
        paths = sorted((TOP / plan.directory / "ir").glob("*.toml"))
        self.assertGreater(len(paths), 0)
        expected = {}
        sizes = []
        for path in paths:
            [proto] = tomllib.loads(path.read_text())["protocols"]
            self.assertEqual(proto["protocol"], "nec")
            sizes.append(len(proto["scancodes"]))
            for scan, key in proto["scancodes"].items():
                code = int(scan, 0)
                self.assertNotIn(code, expected, path.name)
                expected[code] = key
        self.assertEqual(
            list(expected.values()).count("KEY_POWER"),
            len(plan.board["pmoc_wake_keys"]),
        )
        if plan.board["board"] == "cm311-5-mv033v02":
            self.assertEqual(sizes, [31, 44, 55, 34, 48, 41, 31])
            self.assertEqual(len(expected), 284)
            # The physical handset adds this key to the seven vendor profiles.
            self.assertNotIn(0x22FF, expected)
            expected[0x22FF] = "KEY_VOICECOMMAND"
        if not plan.board["rc_map"]:
            return
        linux = host_source("linux")
        if not linux.is_dir():
            self.skipTest("run make prepare for the Linux comparison")
        text = (
            linux / "drivers/media/rc/keymaps" / (plan.board["rc_map"] + ".c")
        ).read_text()
        rows = re.findall(r"\{\s*(0x[0-9a-fA-F]+),\s*(KEY_\w+)\s*\}", text)
        actual = {int(scan, 16): key for scan, key in rows}
        self.assertEqual(len(rows), len(expected))
        self.assertEqual(actual, expected)
