#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Render the same validated geometry for C and early userspace."""

import json
import shlex
from pathlib import Path

from board_plan import Plan, current


def identity_offsets(fmt: str) -> tuple[int, int]:
    """Return (mac_offset, serial_offset) inside the 512-byte identity sector."""
    if fmt not in ("histb-v1", "binary-v1"):
        raise ValueError(f"Unsupported identity format: {fmt!r}")
    return 160, 168


def header(plan: Plan) -> str:
    """Generate sector tables and bounded, partition-relative write limits."""
    layout = plan.layout
    board = plan.board
    mac_off, ser_off = identity_offsets(layout["identity_format"])
    constants = {
        "FLASH_ENABLED": int(plan.flash_enabled),
        "IDENTITY_HEADER": board["identity_header"],
        "IDENTITY_OFFSET": layout["identity_offset"],
        "IDENTITY_MAC_OFFSET": mac_off,
        "IDENTITY_SERIAL_OFFSET": ser_off,
        "IDENTITY_TEXT": int(layout["identity_format"] == "histb-v1"),
        "KERNEL_BYTES": plan.kernel_limit,
        "ROOT_BYTES": plan.root_limit,
        "BOARD": board["board"],
        "LAYOUT": layout["kind"],
        "POLICY_DIGEST": plan.policy_digest,
        "ENTRY": plan.soc["entry"],
        "OUTER_BYTES": layout["inner_load"] - layout["load"],
        "INNER_LOAD": layout["inner_load"],
        "MIN_SECTORS": layout["min_sectors"],
        "DISK_SECTORS": layout["disk_sectors"],
        "ROOT_LABEL": layout["root_label"],
        "BOARD_SUFFIX": "-" + board["release"].partition("-")[2],
        "COMPAT": board["compatible"][0],
        "PART_COUNT": len(layout["partitions"]),
    }
    for role in ("kernel", "root", "identity"):
        constants[role.upper() + "_PART"] = "p" + str(layout[role + "_partition"])
    lines = [f"#define {key} {json.dumps(value)}" for key, value in constants.items()]
    for name, field in (
        ("INDEX", "index"),
        ("START", "start_lba"),
        ("LEN", "num_sectors"),
    ):
        items = ",".join(str(row[field]) for row in layout["partitions"])
        lines.append(f"#define PART_{name} {{{items}}}")
    reserved = [0, *board["reserved_ir_keys"]]
    lines.append("#define RESERVED_KEYS {" + ",".join(map(str, reserved)) + "}")
    return "\n".join(lines) + "\n"


def shell_layout(plan: Plan) -> str:
    """Quote all values before writing the immutable system configuration."""
    layout = plan.layout
    kernel = plan.partition("kernel")
    root = plan.partition("root")
    identity = plan.partition("identity")
    mac_off, ser_off = identity_offsets(layout["identity_format"])
    fields = {
        "HISTB_BOARD": plan.board["board"],
        "POLICY_DIGEST": plan.policy_digest,
        "HISTB_COMPAT": plan.board["compatible"][0],
        "IDENTITY_DEVICE": f"/dev/mmcblk0p{identity['index']}",
        "IDENTITY_OFFSET": layout["identity_offset"],
        "IDENTITY_MAC_OFFSET": mac_off,
        "IDENTITY_SERIAL_OFFSET": ser_off,
        "IDENTITY_FORMAT": layout["identity_format"],
        "IDENTITY_START": identity["start_lba"],
        "KERNEL_DEVICE": f"/dev/mmcblk0p{kernel['index']}",
        "ROOT_DEVICE": f"/dev/mmcblk0p{root['index']}",
        "ROOT_START": root["start_lba"],
        "ROOT_SECTORS": root["num_sectors"],
        "ROOT_LABEL": layout["root_label"],
        "MIN_SECTORS": layout["min_sectors"],
        "DISK_SECTORS": layout["disk_sectors"],
        "MMC_TIMING": {"highspeed": 1, "hs200": 9, "hs400": 10}[
            plan.board["emmc_mode"]
        ],
        "MMC_RATE": plan.board["emmc_hz"],
        "MMC_BUS_WIDTH": plan.board["emmc_bus_width"],
        "MMC_SIGNAL_VOLTAGE": ""
        if plan.board["emmc_mode"] == "highspeed"
        else "1.80 V",
        "ZRAM_SIZE": plan.board["zram_size"],
        "TRNG_DRIVER": Path(plan.soc["rng_module"]).stem
        if plan.board["has_trng"]
        else "",
        "TRNG_CORE": Path(plan.soc["rng_core"]).stem,
        "TRNG_PROVIDER": plan.soc["rng_provider"],
        "POWER_LED": next(iter(plan.board["led_names"]), ""),
        "STATUS_LED": next(iter(plan.board["led_names"][1:]), ""),
    }
    return "".join(
        f"{key}={shlex.quote(str(value))}\n" for key, value in fields.items()
    )


def partition_table(plan: Plan) -> str:
    """Supply the exact partition set to the USB rescue init."""
    return "".join(
        f"mmcblk0p{p['index']} {p['start_lba']} {p['num_sectors']}\n"
        for p in plan.layout["partitions"]
    )


if __name__ == "__main__":
    print(header(current()), end="")
