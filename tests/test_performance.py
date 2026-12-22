# SPDX-License-Identifier: GPL-2.0-only
"""Check wired kernel requirements and the compressed swap overlay."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from board_plan import TOP, current
from image_contract import check_performance
from layout_header import shell_layout

OVERLAY = TOP / "rootfs/overlay"
TOOL = OVERLAY / "usr/local/sbin/histb-zram"
PROFILE = """\
CONFIG_CRYPTO_ECB=y
CONFIG_CRYPTO_AES_ARM64_CE=y
CONFIG_CRYPTO_AES_ARM64_CE_BLK=y
CONFIG_CRYPTO_AES_ARM64_CE_CCM=y
CONFIG_CRYPTO_GHASH_ARM64_CE=y
CONFIG_CRYPTO_USER_API_AEAD=m
CONFIG_CRYPTO_USER_API_SKCIPHER=m
CONFIG_LTO_NONE=y
CONFIG_NO_HZ_IDLE=y
CONFIG_PREEMPT=y
CONFIG_PREEMPT_DYNAMIC=y
CONFIG_LRU_GEN=y
CONFIG_LRU_GEN_ENABLED=y
CONFIG_ZRAM=m
CONFIG_ZRAM_DEF_COMP_LZ4=y
CONFIG_RC_CORE=m
CONFIG_IR_HIX5HD2=m
CONFIG_IR_NEC_DECODER=m
CONFIG_NVMEM=y
CONFIG_NVMEM_HI3798MV310_OTP=y
# CONFIG_HZ_PERIODIC is not set
# CONFIG_PREEMPT_NONE is not set
# CONFIG_CPU_IDLE is not set
# CONFIG_LTO_CLANG_THIN is not set
# CONFIG_RC_MAP is not set
# CONFIG_ZRAM_WRITEBACK is not set
"""
CM311_IPA_PROFILE = """\
CONFIG_ENERGY_MODEL=y
CONFIG_THERMAL_GOV_POWER_ALLOCATOR=y
CONFIG_THERMAL_DEFAULT_GOV_POWER_ALLOCATOR=y
CONFIG_RTC_CLASS=y
CONFIG_RTC_DRV_GK6323_PMOC=y
# CONFIG_RTC_HCTOSYS is not set
"""


class Performance(unittest.TestCase):
    """Test the board-specific contract without using host block devices."""

    def test_wired_profile(self) -> None:
        """Check each required setting individually."""
        plan = current()
        profile = PROFILE + (
            CM311_IPA_PROFILE if plan.board["board"] == "cm311-5-mv033v02" else ""
        )
        check_performance(plan, profile)
        for line in profile.splitlines():
            with self.subTest(line=line), self.assertRaisesRegex(ValueError, "profile"):
                check_performance(plan, profile.replace(line + "\n", ""))

    def test_overlay(self) -> None:
        """Check executable mode, shell syntax and service wiring."""
        self.assertEqual(TOOL.stat().st_mode & 0o777, 0o755)
        subprocess.run(["sh", "-n", TOOL], check=True)
        unit = (OVERLAY / "etc/systemd/system/histb-zram.service").read_text()
        self.assertIn("RemainAfterExit=yes", unit)
        self.assertIn("Type=oneshot", unit)
        for action in ("start", "stop"):
            self.assertIn(
                f"Exec{action.title()}=/usr/local/sbin/histb-zram {action}", unit
            )
        sysctl = (OVERLAY / "etc/sysctl.d/99-bsp-zram.conf").read_text()
        self.assertIn("vm.page-cluster = 0", sysctl)
        self.assertIn("vm.swappiness = 100", sysctl)

    def test_swap_state(self) -> None:
        """Check the service against a simulated zram device."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = (
                TOOL.read_text()
                .replace("/etc/histb-layout", tmp + "/histb-layout")
                .replace("/proc/meminfo", tmp + "/meminfo")
                .replace("/run/histb-zram", tmp + "/histb-zram")
                .replace("/sys/block/zram0", tmp)
                .replace("/dev/zram0", tmp + "/zram0")
                .replace("[ -b ", "[ -f ")
            )
            (root / "histb-layout").write_text(shell_layout(current()))
            (root / "meminfo").write_text("MemTotal:        2097152 kB\n")
            (root / "zram0").touch()
            (root / "disksize").write_text("0")
            tools = "".join(
                name + '() { echo "' + name + ' $*" >>events; }\n'
                for name in ("modprobe", "zramctl", "mkswap", "swapon", "swapoff")
            )

            def run(action: str) -> int:
                return subprocess.run(
                    ["sh", "-c", tools + script, "test", action], cwd=root
                ).returncode

            self.assertEqual(run("start"), 0)
            self.assertIn("--algorithm lz4 --size 384M", (root / "events").read_text())
            self.assertIn("swapon -p 100 -d", (root / "events").read_text())
            (root / "disksize").write_text("4096")
            self.assertNotEqual(run("start"), 0)
            self.assertEqual(run("stop"), 0)
            self.assertEqual((root / "events").read_text().count("mkswap"), 1)
            self.assertFalse((root / "histb-zram.owner").exists())
            (root / "histb-layout").write_text("ZRAM_SIZE=''\n")
            (root / "disksize").write_text("0")
            self.assertEqual(run("start"), 0)
            self.assertIn("--algorithm lz4 --size 512M", (root / "events").read_text())
