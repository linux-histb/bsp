# SPDX-License-Identifier: GPL-2.0-only
"""Run the Linux FEMAC transmit and reclaim paths against a finite FIFO."""

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sources import host_source

DRIVER = host_source("linux", "drivers/net/ethernet/hisilicon/hisi_femac.c")


@unittest.skipUnless(DRIVER.is_file(), "run make prepare for Linux sources")
class FemacTest(unittest.TestCase):
    """Exercise the software ring independently of FIFO occupancy."""

    def test_tx(self) -> None:
        """Check stop, wake, retry ownership and real DMA drops."""
        source = DRIVER.read_text()
        constants = (
            "HW_TX_FIFO_DEPTH|TXQ_NUM|ADDRQ_STAT|TX_CNT_INUSE_MASK|BIT_TX_READY|"
            "EQ_ADDR|EQFRM_LEN|IRQ_INT_TX_PER_PACKET"
        )
        registers = re.findall(rf"^#define (?:{constants})\s+.*$", source, re.M)
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "queue.h").write_text(
                "\n".join(registers)
                + "\n"
                + source[
                    source.index("struct hisi_femac_queue {") : source.index(
                        "struct hisi_femac_priv {"
                    )
                ]
            )
            functions = []
            for name in ("tx_ready", "xmit_reclaim", "tx_maybe_stop", "net_xmit"):
                start = source.index(f" hisi_femac_{name}(")
                start = source.rindex("\nstatic ", 0, start)
                functions.append(source[start : source.index("\n}", start) + 2])
            (work / "tx.h").write_text("\n".join(functions) + "\n")
            mock = Path(__file__).with_name("femac_mock.c")
            exe = work / "femac"
            subprocess.run(
                ["cc", "-Wall", "-Wextra", "-Werror", "-I", tmp, mock, "-o", exe],
                check=True,
            )
            subprocess.run([exe], check=True)
