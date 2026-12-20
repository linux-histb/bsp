# SPDX-License-Identifier: GPL-2.0-only
"""Compare the selected kernel map with all factory NEC profiles."""

import re
import sys
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from board_plan import TOP, current

LINUX = TOP / "src/linux"


class FactoryIR(unittest.TestCase):
    """Enforce exact scan code and Linux key code parity."""

    def test_profiles(self) -> None:
        """Each scan code belongs to exactly one factory profile."""
        paths = sorted((TOP / current().directory / "ir").glob("*.toml"))
        self.assertEqual(len(paths), 7)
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
        self.assertEqual(sizes, [31, 44, 55, 34, 48, 41, 31])
        self.assertEqual(len(expected), 284)
        self.assertEqual(list(expected.values()).count("KEY_POWER"), 8)
        if not LINUX.is_dir():
            self.skipTest("run make prepare for the Linux comparison")
        text = (
            LINUX / "drivers/media/rc/keymaps" / (current().board["rc_map"] + ".c")
        ).read_text()
        rows = re.findall(r"\{\s*(0x[0-9a-fA-F]+),\s*(KEY_\w+)\s*\}", text)
        actual = {int(scan, 16): key for scan, key in rows}
        self.assertEqual(len(rows), 284)
        self.assertEqual(actual, expected)
