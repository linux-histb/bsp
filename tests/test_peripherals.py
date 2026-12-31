# SPDX-License-Identifier: GPL-2.0-only
"""Peripheral module contract tests."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from peripheral_contract import check_peripheral_modules, storage_tier


class Peripherals(unittest.TestCase):
    """Keep driver aliases separate from board enablement."""

    def setUp(self) -> None:
        """Construct a synthetic archive with both OF aliases."""
        self.modules = {
            f"kernel/{name}.ko": b""
            for name in (
                "histb-rng",
                "i2c-hix5hd2",
                "ledtrig-activity",
                "leds-gpio",
                "ir-nec-decoder",
                "ir-hix5hd2",
            )
        }
        self.modules["modules.alias"] = (
            b"alias of:N*T*Cgoke,gk6323v100c-rng histb_rng\n"
            b"alias of:N*T*Cgoke,gk6323v100c-i2c i2c_hix5hd2\n"
        )

    def test_modules(self) -> None:
        """Reject each missing module in turn."""
        check_peripheral_modules(self.modules)
        for name in self.modules:
            if name == "modules.alias":
                continue
            with self.subTest(name=name), self.assertRaises(ValueError):
                check_peripheral_modules(
                    {k: v for k, v in self.modules.items() if k != name}
                )

    def test_alias(self) -> None:
        """Reject a driver with an unrelated alias."""
        self.modules["modules.alias"] = self.modules["modules.alias"].replace(
            b"-rng ", b"-bad "
        )
        with self.assertRaises(ValueError):
            check_peripheral_modules(self.modules)

    def test_wired_storage(self) -> None:
        """Accept only the wired HS400 rate, bus width and capability combination."""
        props = "no-sd no-sdio non-removable cap-mmc-highspeed mmc-hs400-1_8v"
        file = Path("synthetic.dtb")
        with patch("peripheral_contract.subprocess.check_output") as read:
            read.side_effect = [props, "100000000", "8"]
            self.assertEqual(storage_tier(file), "hs400")
            for rate, width, flags in (
                ("50000000", "8", props),
                ("100000000", "4", props),
                ("200000000", "8", props.replace("hs400", "hs200")),
                ("100000000", "8", props + " mmc-hs400-enhanced-strobe"),
                ("100000000", "8", props.replace("no-sdio", "")),
            ):
                read.side_effect = [flags, rate, width]
                with self.assertRaises(ValueError):
                    storage_tier(file)
