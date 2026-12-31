# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the selected kernel's PL011 modem and flow-control logic offline."""

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sources import host_source


def function(source: str, name: str) -> str:
    """Extract a definition up to its unindented closing brace."""
    start = source.index(f" {name}(")
    start = source.rindex("\n", 0, start)
    return source[start : source.index("\n}", start) + 2]


class Pl011Flow(unittest.TestCase):
    """Cover CTS override and unchanged full-duplex RTS/CTS."""

    def test_flow(self) -> None:
        """Drive real modem functions with simulated flag and control registers."""
        linux = host_source("linux")
        if not linux.is_dir():
            self.skipTest("run make prepare for Linux sources")
        source = (linux / "drivers/tty/serial/amba-pl011.c").read_text()
        core = (linux / "include/linux/serial_core.h").read_text()
        amba = (linux / "include/linux/amba/serial.h").read_text()
        tty = (linux / "include/uapi/asm-generic/termios.h").read_text()
        lines = re.findall(
            r"^#define (?:UART01[x1]_(?:CR|FR)_|UPSTAT_|TIOCM_).*",
            core + amba + tty,
            re.M,
        )
        lines.append(function(core, "uart_softcts_mode"))
        for name in (
            "read_modem_flags",
            "modem_status",
            "maybe_set_bit",
            "get_mctrl",
            "assign_bit",
            "set_mctrl",
            "flow_control",
        ):
            lines.append(function(source, f"pl011_{name}"))
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "pl011"
            (Path(tmp) / "flow.h").write_text("\n".join(lines) + "\n")
            mock = Path(__file__).with_name("pl011_mock.c")
            subprocess.run(
                ["cc", "-Wall", "-Wextra", "-Werror", "-I", tmp, mock, "-o", exe],
                check=True,
            )
            subprocess.run([exe], check=True)
