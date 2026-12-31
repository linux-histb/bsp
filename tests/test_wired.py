# SPDX-License-Identifier: GPL-2.0-only
"""Check the board UART Bluetooth and hardware identity."""

import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import package
from board_plan import TOP, current, verified_boards
from image_contract import check_modules


class WiredBoard(unittest.TestCase):
    """Verify the Ethernet and Bluetooth profile."""

    def setUp(self) -> None:
        """Resolve the production configuration."""
        self.bt = current()
        if self.bt.board["board"] != "cm311-5-mv033v02":
            self.skipTest("CM311 wired peripheral profile only")

    def test_sources_and_devices(self) -> None:
        """Require the standalone kernel configuration and disabled SDIO."""
        self.assertIn(self.bt.board["board"], verified_boards())
        self.assertTrue(self.bt.board["defconfig"].endswith("_defconfig"))
        self.assertEqual(
            set(self.bt.sources), {"linux", "trusted-firmware-a", "u-boot"}
        )
        self.assertTrue(self.bt.flash_enabled)
        self.assertIn("/soc/mmc@f9c40000", self.bt.board["disabled_nodes"])
        self.assertEqual(
            self.bt.board["node_compatibles"],
            [
                "/soc/serial@f8b02000/bluetooth realtek,rtl8761b-bt",
                "/soc/blitter@f8c10000 goke,gk6323v100c-tde",
                "/soc/crypto@f9a00000 goke,gk6323v100c-multicipher",
                "/soc/demux@f9c00000 goke,gk6323v100c-demux",
            ],
        )
        self.assertTrue((TOP / self.bt.directory / "board.toml").is_file())

    def test_identity_and_geometry(self) -> None:
        """Bind the generated guard to this board and its identity partition format."""
        header = subprocess.check_output(
            [sys.executable, TOP / "scripts/layout_header.py"]
        )
        expected_hdr = f'#define IDENTITY_HEADER "{self.bt.board["identity_header"]}"'
        self.assertIn(expected_hdr.encode(), header)
        self.assertIn(self.bt.board["compatible"][0].encode(), header)
        self.assertIn(b"#define FLASH_ENABLED 1", header)

    def test_bt_alias_and_exclusions(self) -> None:
        """Catch an accidental WLAN module or lost Realtek OF alias."""
        board = self.bt.board
        elf = (
            b"\x7fELF\x02\x01"
            + bytes(12)
            + b"\xb7\0vermagic="
            + board["release"].encode()
            + b" SMP\0"
        )
        files = {
            x + ".ko": elf for x in board["required_modules"] + board["rescue_modules"]
        }
        count = len(files)
        deps = "".join(f"{n}:\n" for n in files).encode()
        aliases = "".join(f"alias {row}\n" for row in board["modaliases"]).encode()
        files.update({"modules.dep": deps, "modules.alias": aliases})
        self.assertEqual(check_modules(self.bt, files), count)
        for name in ("mac80211", "cfg80211"):
            with self.assertRaisesRegex(ValueError, "Forbidden"):
                check_modules(
                    self.bt,
                    {
                        **files,
                        name + ".ko": elf,
                        "modules.dep": deps + f"{name}.ko:\n".encode(),
                    },
                )
        with self.assertRaisesRegex(ValueError, "modalias"):
            check_modules(self.bt, {**files, "modules.alias": b""})

    def test_bt_power_polarity(self) -> None:
        """Reject wrong bank, offset and polarity independently of phandle order."""
        root = "/soc/serial@f8b02000/bluetooth"
        self.assertEqual(
            self.bt.board["gpio_links"], [f"{root} enable-gpios /soc/gpio@f8b24000 2 0"]
        )

        compat = dict(row.split() for row in self.bt.board["node_compatibles"])

        def read(*args: object) -> list[str]:
            if args[-1] == "phandle":
                return ["17"]
            if args[-1] == "enable-gpios":
                return cells
            if args[-1] == "compatible":
                return [compat[str(args[-2])]]
            return [
                "disabled" if args[-2] in self.bt.board["disabled_nodes"] else "okay"
            ]

        with (
            patch.object(package, "words", read),
        ):
            cells = ["17", "2", "0"]
            package.check_nodes(Path("fixture.dtb"))
            for cells in (["18", "2", "0"], ["17", "3", "0"], ["17", "2", "1"]):
                with (
                    self.subTest(cells=cells),
                    self.assertRaisesRegex(ValueError, "enable-gpios"),
                ):
                    package.check_nodes(Path("fixture.dtb"))
