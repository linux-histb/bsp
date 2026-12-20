# SPDX-License-Identifier: GPL-2.0-only
"""Check the configured media DMA aperture and board driver bindings."""

import subprocess
from pathlib import Path

from board_plan import Plan, current


def check_media_modules(files: dict[str, bytes], plan: Plan | None = None) -> None:
    """Require one copy of every media module and all platform aliases."""
    aliases = set(files["modules.alias"].decode().splitlines())
    soc = (plan or current()).soc
    required = set(soc["media_modules"])
    for row in soc["media_devices"]:
        _, module, _, *compatible = row.split()
        required.add(module)
        match = compatible[-1]
        if f"alias of:N*T*C{match} {module.replace('-', '_')}" not in aliases:
            raise ValueError(f"Missing media alias for {module}")
    for module in sorted(required):
        entries = [v for k, v in files.items() if k.endswith(f"/{module}.ko")]
        if len(entries) != 1 or not entries[0].startswith(b"\x7fELF"):
            raise ValueError(f"Missing, invalid or duplicate media module {module}")


def check_media_nodes(dtb: Path, plan: Plan | None = None) -> None:
    """Keep the complete CMA pool within the DMA aperture."""

    def read(node: str, prop: str, kind: str = "x") -> str:
        return subprocess.check_output(
            ["fdtget", "-t", kind, dtb, node, prop], text=True
        ).strip()

    resolved = plan or current()
    board, soc = resolved.board, resolved.soc
    pool = board["media_pool"]
    if read(pool, "compatible", "s") != "shared-dma-pool":
        raise ValueError("Wrong media memory type")
    if (
        read(pool, "reg") != f"0 {board['cma_base']:x} 0 {board['cma_size']:x}"
        or board["cma_base"] + board["cma_size"] > soc["cma_limit"]
    ):
        raise ValueError("Wrong media CMA range")
    flags = subprocess.check_output(["fdtget", "-p", dtb, pool], text=True).split()
    if not {"reusable", "linux,cma-default"}.issubset(flags) or "no-map" in flags:
        raise ValueError("Media CMA must be reusable and the default DMA pool")
    handle = read(pool, "phandle")
    if not 0 < int(handle, 16) < 0xFFFFFFFF:
        raise ValueError("Invalid media pool handle")
    for row in soc["media_devices"]:
        node, _, binding, *compatible = row.split()
        expected = " ".join(compatible)
        if (
            read(node, "status", "s") != "okay"
            or read(node, "compatible", "s") != expected
            or read(node, "reg").split()[:2] != ["0", node.split("@")[1]]
        ):
            raise ValueError(f"Wrong or disabled media device {node}")
        if binding == "pool" and read(node, "memory-region") != handle:
            raise ValueError(f"Wrong media pool on {node}")


def check_cec_config(config: str, plan: Plan | None = None) -> None:
    """Require modular HDMI, CEC and RC input on current builds."""
    lines = set(config.splitlines())
    for key in (plan or current()).soc["cec_config"]:
        if f"CONFIG_{key}" not in lines:
            raise ValueError(f"Missing CEC requirement {key}")


def check_cec_modules(files: dict[str, bytes], plan: Plan | None = None) -> None:
    """Check depmod paths and the bridge's direct use of the adapter API."""
    deps = {}
    for line in files["modules.dep"].decode().splitlines():
        path, _, needs = line.partition(":")
        deps[path] = set(needs.split())
    bridge, core, rc, evdev = (plan or current()).soc["cec_modules"]
    for module in (bridge, core, rc, evdev):
        if module not in deps or not files.get(module, b"").startswith(b"\x7fELF"):
            raise ValueError(f"Missing CEC module {module}")
    if core not in deps[bridge] or rc not in deps[core]:
        raise ValueError("Incomplete HDMI CEC input dependencies")
    if b"cec_register_adapter\0" not in files[bridge]:
        raise ValueError("HDMI bridge does not register a CEC adapter")
