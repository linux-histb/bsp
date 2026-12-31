# SPDX-License-Identifier: GPL-2.0-only
"""Test the GK6323 memory port against an asynchronous descriptor reader."""

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sources import host_source

MEDIA = host_source("linux", "drivers/media/platform/hisilicon")


@unittest.skipUnless(MEDIA.is_dir(), "run make prepare for Linux sources")
class ReplayTest(unittest.TestCase):
    """Exercise the production submission code without a tuner or DVB devices."""

    def test_replay(self) -> None:
        """Check ownership at wrap, partial packets and backpressure."""
        header = (MEDIA / "histb-dmx-internal.h").read_text()
        source = (MEDIA / "histb-dmx-ram.c").read_text()
        constants = re.findall(r"^#define HISTB_TS_PACKET_SIZE\s+.*$", header, re.M)
        structs = re.findall(
            r"^struct histb_(?:ts_buffer|dmx_ram) \{.*?^\};", header, re.M | re.S
        )
        types = source[
            source.index("#define IP_BASE") : source.index("int histb_dmx_ram_alloc")
        ]
        submit = source[source.index("static int histb_dmx_ram_push") :]
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "port.h").write_text("\n".join([*constants, *structs, types]))
            (work / "push.h").write_text(submit)
            exe = work / "replay"
            subprocess.run(
                [
                    "cc",
                    "-O2",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-I",
                    tmp,
                    str(Path(__file__).with_name("dmx_mock.c")),
                    "-o",
                    exe,
                ],
                check=True,
            )
            subprocess.run([str(exe)], check=True)
