# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the hisiv100 CEC register paths and the packaged board contracts."""

import errno
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import cec_verify_tool as tool
from media_contract import check_cec_config, check_cec_modules
from peripheral_contract import check_cec_node
from sources import host_source

DRIVER = host_source("linux", "drivers/gpu/drm/bridge/hisilicon/histb-hdmi-mv310-drv.c")
DRIVER_DIR = DRIVER.parent
DRIVER_FILES = (
    DRIVER_DIR / "histb-hdmi-mv310.h",
    DRIVER_DIR / "histb-hdmi-mv310-cec.c",
    DRIVER_DIR / "histb-hdmi-mv310-drv.c",
    DRIVER_DIR / "histb-hdmi-mv310-phy.c",
)

TREE = """/dts-v1/;
/ {
    soc {
        syscon@f8000000 { phandle = <1>; reg = <0 0xf8000000 0 0x1000>; };
        syscon@f8a22000 { phandle = <2>; };
        hdmi@f8ce0000 {
            reg = <0 0xf8ce0000 0 0x10000>,
                  <0 0xf8d30000 0 0x1000>,
                  <0 0xf8cf0000 0 0x8000>,
                  <0 0xf8cf8000 0 0x4000>,
                  <0 0xf8cfc000 0 0x400>;
            reg-names = "core", "phy", "pram", "dram", "mcu-cpu";
            interrupts = <0 88 4 0 147 4>;
            interrupt-names = "aon", "cec";
            hisilicon,sysctrl = <1>;
            clocks = <2 5 2 6 2 7 2 8 2 9 2 10 2 11>;
            clock-names = "ssc", "ssc-bypass", "osc", "os", "as", "tmds", "pixel";
            resets = <2 0x10c 6 2 0x10c 7 2 0x10c 9 2 0x110 4 2 0x110 5>;
            reset-names = "bus", "core", "ssc", "phy", "tmds";
        };
    };
};
"""


def driver_source() -> str:
    """Concatenate the MV310 HDMI header, CEC sub-module, and bridge core."""
    return "\n".join(path.read_text() for path in DRIVER_FILES)


def bridge_include() -> str:
    """Compile the production functions against a deterministic register bus."""
    src = driver_source()
    defs = re.findall(
        r"^#define (?:MV310_(?:CEC_|AON_|HPD\b)|GK6323_SYS_MUX).*", src, re.M
    )
    functions = [
        "mv310_update",
        "mv310_cec_flush",
        "mv310_cec_configure",
        "mv310_cec_enable",
        "mv310_cec_log_addr",
        "mv310_cec_prepare_suspend",
        "mv310_cec_reconcile_wake",
        "mv310_cec_transmit",
        "mv310_cec_tx_result",
        "mv310_cec_timeout",
        "mv310_cec_receive",
        "mv310_irq",
    ]
    for name in functions:
        match = re.search(
            rf"^(?:static\s+(?:inline\s+)?)?[^\n;]*\b{name}\([^;]*?\n\{{.*?^}}",
            src,
            re.M | re.S,
        )
        if not match:
            raise ValueError(f"Missing driver function {name}")
        defs.append(match[0])
    return "\n".join(defs)


class Cec(unittest.TestCase):
    """Verify negative fixtures, CEC driver I/O and userspace behavior."""

    def test_node(self) -> None:
        """Reject truncated MMIO, incorrect IRQs and conflicting pin routing."""
        with tempfile.TemporaryDirectory() as tmp:
            dtb = Path(tmp) / "cec.dtb"

            def verify(source: str) -> None:
                subprocess.run(
                    ["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", dtb],
                    input=source,
                    text=True,
                    check=True,
                )
                check_cec_node(dtb)

            verify(TREE)
            for before, after in (
                ("0x10000", "0x4800"),
                ("147 4", "146 4"),
                ("88 4", "88 1"),
                ('"aon", "cec"', '"cec", "aon"'),
                ("2 5 2 6", "2 5 2 7"),
                ("0x10c 9", "0x10c 8"),
                ("sysctrl = <1>", "sysctrl = <2>"),
                ("sysctrl = <1>;", "sysctrl = <1>; pinctrl-0 = <2>;"),
            ):
                with self.subTest(before=before), self.assertRaises(ValueError):
                    verify(TREE.replace(before, after))

    def test_config(self) -> None:
        """Require the same modular CEC and key handling on HiSTB."""
        entries = [
            "DRM_HISI_HISTB_HDMI=m",
            "CEC_CORE=m",
            "MEDIA_CEC_RC=y",
            "RC_CORE=m",
            "INPUT_EVDEV=m",
        ]
        config = "".join(f"CONFIG_{entry}\n" for entry in entries)
        check_cec_config(config)
        for entry in entries:
            with self.subTest(key=entry), self.assertRaises(ValueError):
                check_cec_config(config.replace(entry, ""))

    def test_module_graph(self) -> None:
        """Require the CEC and RC dependencies and the bridge registration."""
        bridge = "kernel/drivers/gpu/drm/bridge/hisilicon/histb-hdmi-mv310.ko"
        core = "kernel/drivers/media/cec/core/cec.ko"
        rc = "kernel/drivers/media/rc/rc-core.ko"
        evdev = "kernel/drivers/input/evdev.ko"
        files = {name: b"\x7fELF" for name in (bridge, core, rc, evdev)}
        files[bridge] += b"cec_register_adapter\0"
        deps = f"{bridge}: {core} {rc}\n{core}: {rc}\n{rc}:\n{evdev}:\n".encode()
        files["modules.dep"] = deps
        check_cec_modules(files)
        for key in files:
            with self.subTest(module=key), self.assertRaises(ValueError):
                check_cec_modules(files | {key: b""})
        for dep in [core, rc]:
            with self.subTest(dep=dep), self.assertRaises(ValueError):
                check_cec_modules(
                    files | {"modules.dep": deps.replace(b" " + dep.encode(), b"")}
                )

    @unittest.skipUnless(DRIVER.exists(), "run make prepare for Linux sources")
    def test_registers(self) -> None:
        """Use stock offsets independently of the constants under test."""
        src = driver_source()
        for key, value in {
            "CTRL": 8,
            "RX_STATUS": 12,
            "INITIATOR": 28,
            "DEST": 32,
            "CAPTURE": 36,
            "TX_DATA": 40,
            "RX_DATA": 56,
        }.items():
            match = re.search(rf"#define MV310_CEC_{key}\s+(0x[0-9a-f]+)", src)
            self.assertIsNotNone(match)
            self.assertEqual(int(match[1], 16) + 0xF8CE0000, 0xF8CE4800 + value)
        self.assertRegex(src, r"GK6323_SYS_MUX_MASK\s+GENMASK\(24, 21\)")
        self.assertRegex(src, r"MV310_SYS_GATES\s+\(BIT\(19\)")
        self.assertRegex(src, r"MV310_SYS_RESETS\s+\(BIT\(20\)")
        self.assertNotIn("CEC_CAP_NEEDS_HPD", src)
        self.assertIn("cec_phys_addr_invalidate", src)
        self.assertIn("cec_s_phys_addr_from_edid", src)

    @unittest.skipUnless(DRIVER.exists(), "run make prepare for Linux sources")
    def test_state_machine(self) -> None:
        """Drive polls, long frames, errors, drain, timeout, stale IRQ and HPD."""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "test"
            (exe.parent / "bridge.inc").write_text(bridge_include())
            subprocess.run(
                [
                    "gcc",
                    "-std=gnu11",
                    "-Wall",
                    "-Werror",
                    "-O2",
                    "-I",
                    tmp,
                    Path(__file__).with_name("hdmi_cec_mock.c"),
                    "-o",
                    exe,
                ],
                check=True,
            )
            subprocess.run([exe], check=True, cwd=tmp, timeout=5)

    def test_ioctl_layout(self) -> None:
        """Compare the helper's generic Linux ioctl numbers with the C UAPI."""
        names = (
            "CEC_ADAP_G_CAPS",
            "CEC_ADAP_G_PHYS_ADDR",
            "CEC_ADAP_G_LOG_ADDRS",
            "CEC_ADAP_S_LOG_ADDRS",
            "CEC_TRANSMIT",
            "CEC_RECEIVE",
            "CEC_G_MODE",
            "CEC_S_MODE",
        )
        source = "#include <sys/ioctl.h>\n#include <linux/cec.h>\n#include <stdio.h>\n"
        source += "int main(void) {\n"
        source += "".join(f'printf("%lu\\n", (unsigned long){n});\n' for n in names)
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "abi"
            subprocess.run(
                ["gcc", "-x", "c", "-", "-o", exe],
                input=source + "return 0;}\n",
                text=True,
                check=True,
            )
            cmds = subprocess.check_output([exe], text=True).splitlines()
        self.assertEqual([int(cmd) for cmd in cmds], [getattr(tool, n) for n in names])
        log = tool.LOG.unpack(tool.playback())
        self.assertEqual(
            (log[2], log[3], log[5], log[7][0], log[8][0]), (5, 1, 2, 4, 3)
        )

    def test_tool(self) -> None:
        """Restore mode after an RX timeout and report failed transmissions."""
        old = tool.MODE.pack(1)
        with (
            patch.object(
                tool,
                "call",
                side_effect=[
                    old,
                    bytes(4),
                    OSError(errno.ETIMEDOUT, "timeout"),
                    bytes(4),
                ],
            ) as ioctl,
            self.assertRaises(OSError),
        ):
            tool.receive(1, 500)
        ioctl.assert_called_with(1, tool.CEC_S_MODE, old)
        nack = tool.MSG.pack(0, 0, 1, 0, 0, 0, b"\xf0", 0, 0, 4, 0, 1, 0, 0)
        with (
            patch.object(tool, "call", side_effect=[tool.playback(), nack]) as ioctl,
            self.assertRaisesRegex(ValueError, "transmit failed"),
        ):
            tool.transmit(1, "wake", "")
        self.assertEqual(tool.MSG.unpack(ioctl.call_args.args[2])[6][:2], b"\xf0\x04")


if __name__ == "__main__":
    unittest.main()
