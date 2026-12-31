# SPDX-License-Identifier: GPL-2.0-only
"""Validate the selected SoC wiring and the board's enabled peripherals."""

import subprocess
from pathlib import Path

from board_plan import Plan, current


def read(dtb: Path, node: str, key: str, kind: str = "x") -> str:
    """Read one typed property."""
    return subprocess.check_output(
        ["fdtget", "-t", kind, dtb, node, key], text=True
    ).strip()


def expect(dtb: Path, node: str, key: str, value: str, kind: str = "x") -> None:
    """Require the complete property, including cell order."""
    if read(dtb, node, key, kind) != value:
        raise ValueError(f"Unexpected {node} {key}")


def properties(dtb: Path, plan: Plan, rows: list[str]) -> None:
    """Expand only named phandles declared by this SoC."""
    handles = dict(item.split() for item in plan.soc["handles"])
    for row in rows:
        node, kind, key, *tokens = row.split()
        expected = " ".join(
            read(dtb, handles[v[1:]], "phandle") if v.startswith("&") else v
            for v in tokens
        )
        expect(dtb, node, key, expected, kind)


def check_peripheral_modules(files: dict[str, bytes], plan: Plan | None = None) -> None:
    """Verify enabled drivers and their OF aliases without loading code."""
    plan = plan or current()
    board, soc = plan.board, plan.soc
    aliases = files["modules.alias"].decode().splitlines()
    required = list(soc["peripheral_modules"])
    if board["led_lines"]:
        required += soc["led_modules"]
    for row in soc["peripheral_drivers"]:
        device, module, compatible = row.split()
        if device == "rng" and not board["has_trng"]:
            continue
        name = module.replace("-", "_")
        if f"alias of:N*T*C{compatible} {name}" not in aliases:
            raise ValueError(f"Missing {device} alias")
        required.append(module)
    for module in required:
        if not any(path.endswith(f"/{module}.ko") for path in files):
            raise ValueError(f"Missing {module}")


def check_peripheral_nodes(dtb: Path, plan: Plan) -> None:
    """Reject unintended probing, changed timing, GPIO or LED assignments."""
    board, soc = plan.board, plan.soc

    def controller(node: str, irq: str, active: bool) -> None:
        expect(dtb, node, "status", "okay" if active else "disabled", "s")
        expect(dtb, node, "interrupts", f"0 {int(irq):x} 4")
        expect(dtb, node, "reg", f"0 {node.split('@')[1]} 0 1000")

    properties(dtb, plan, soc["peripheral_properties"])
    if board["emmc_mode"] != "highspeed":
        properties(dtb, plan, soc["emmc_hs_properties"])
    for row in soc["controllers"]:
        node, irq = row.split()
        controller(node, irq, node in board["required_nodes"])
    if soc["rng_node"]:
        expect(
            dtb,
            soc["rng_node"],
            "status",
            "okay" if board["has_trng"] else "disabled",
            "s",
        )
    if soc["ir_node"]:
        expect(
            dtb, soc["ir_node"], "linux,rc-map-name", board["rc_map"] or "rc-empty", "s"
        )
    storage_tier(dtb, plan)
    lines: dict[str, list[str]] = {}
    for line in board["gpio_line_names"]:
        bank, bit, name = line.split(":")
        lines.setdefault(bank, [""] * 8)[int(bit)] = name
    banks = {}
    for row in soc["gpio_banks"]:
        bank, node, irq = row.split()
        banks[bank] = node
        controller(node, irq, bank in lines)
        expect(dtb, node, "clock-names", "apb_pclk", "s")
        if bank in lines:
            raw = bytes(
                int(v, 16) for v in read(dtb, node, "gpio-line-names", "bx").split()
            )
            if raw != ("\0".join(lines[bank]) + "\0").encode():
                raise ValueError(f"Wrong GPIO line names on bank {bank}")
    for index, line in enumerate(board["led_lines"]):
        bank, bit, state = line.split(":")
        led = f"/leds/led-{index}"
        expect(dtb, led, "gpios", f"{read(dtb, banks[bank], 'phandle')} {bit} 0")
        expect(dtb, led, "default-state", state, "s")


def storage_tier(dtb: Path, plan: Plan | None = None) -> str:
    """Require an exact match between eMMC clock, bus width and advertised timing."""
    plan = plan or current()
    board = plan.board
    mode = board["emmc_mode"]
    node = plan.soc["emmc_node"]
    props = set(subprocess.check_output(["fdtget", "-p", dtb, node], text=True).split())
    rate = read(dtb, node, "max-frequency", "u")
    width = read(dtb, node, "bus-width", "u")
    modes = {p for p in props if p.startswith(("mmc-hs", "mmc-ddr"))}
    if (
        rate != str(board["emmc_hz"])
        or width != str(board["emmc_bus_width"])
        or "cap-mmc-highspeed" not in props
        or modes != (set() if mode == "highspeed" else {f"mmc-{mode}-1_8v"})
        or not {"non-removable", "no-sd", "no-sdio"} <= props
    ):
        raise ValueError("Unexpected eMMC timing")
    return mode


def check_cec_node(dtb: Path, plan: Plan | None = None) -> None:
    """Check the selected HDMI controller and shared clock resources."""
    plan = plan or current()
    properties(dtb, plan, plan.soc["cec_properties"])
    pins = subprocess.check_output(
        ["fdtget", "-p", dtb, plan.soc["cec_node"]], text=True
    )
    if any(key.startswith("pinctrl-") for key in pins.split()):
        raise ValueError("Unexpected HDMI IOShare override")
