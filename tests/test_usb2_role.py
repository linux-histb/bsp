# SPDX-License-Identifier: GPL-2.0-only
"""Host C unit tests for GK6323 USB2 PHY power and automatic role state machines."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sources import host_source

TESTS_DIR = Path(__file__).resolve().parent
HEADER = host_source("linux", "drivers/phy/hisilicon/gk6323-usb2-role-sm.h")


class TestUsb2RoleStateMachine(unittest.TestCase):
    """Compile and execute usb2_role_mock.c against gk6323-usb2-role-sm.h."""

    @unittest.skipUnless(HEADER.is_file(), "run make prepare for Linux sources")
    def test_usb2_role_state_machine(self) -> None:
        """Verify role-mode pause/resume, dwell, power states and wake masks."""
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "usb2_role_mock"
            subprocess.run(
                [
                    "cc",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-O2",
                    "-I",
                    HEADER.parent,
                    str(TESTS_DIR / "usb2_role_mock.c"),
                    "-o",
                    str(binary),
                ],
                check=True,
            )
            res = subprocess.run(
                [str(binary)],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertIn(
                "ALL 4 USB2 ROLE/POWER/WAKE TEST GROUPS PASSED",
                res.stdout,
            )
