# SPDX-License-Identifier: GPL-2.0-only
"""Host unit tests for histb-vb2-isolated.h shared VB2 DMA-buf isolation helpers."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sources import host_source

TOP = Path(__file__).resolve().parents[1]
MOCK = TOP / "tests/vb2_isolated_mock.c"
HEADER = host_source("linux", "drivers/media/platform/hisilicon/histb-vb2-isolated.h")
MEDIA_DIR = HEADER.parent


class Vb2IsolatedContractTest(unittest.TestCase):
    """Exercise shared histb-vb2-isolated.h init, cleanup, num_users, and quarantine."""

    @unittest.skipUnless(HEADER.is_file(), "run make prepare for Linux sources")
    def test_vb2_isolated_helpers(self) -> None:
        """Compile and run the host C harness against histb-vb2-isolated.h."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            inc = tmp_path / "inc"
            (inc / "linux").mkdir(parents=True)
            (inc / "media").mkdir(parents=True)
            for hdr in (
                "linux/bug.h",
                "linux/device.h",
                "linux/dma-buf.h",
                "linux/err.h",
                "linux/fcntl.h",
                "linux/file.h",
                "linux/list.h",
                "linux/scatterlist.h",
                "linux/slab.h",
                "media/v4l2-dev.h",
                "media/v4l2-fh.h",
                "media/v4l2-mem2mem.h",
                "media/videobuf2-dma-contig.h",
                "media/videobuf2-v4l2.h",
            ):
                (inc / hdr).write_text("/* host mock stub */\n")
            exe = tmp_path / "vb2_isolated_mock"
            subprocess.run(
                [
                    "cc",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-I",
                    str(inc),
                    "-I",
                    str(MEDIA_DIR),
                    str(MOCK),
                    "-o",
                    str(exe),
                ],
                check=True,
            )
            res = subprocess.run([str(exe)], check=True, capture_output=True, text=True)
            self.assertIn("ALL 5 VB2 ISOLATED TEST GROUPS PASSED", res.stdout)


if __name__ == "__main__":
    unittest.main()
