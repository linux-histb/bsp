# SPDX-License-Identifier: GPL-2.0-only
"""Validate the declared donor slice and pass an explicit register map."""

import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path

from board_plan import TOP, Plan, current
from sources import component


def default_donor(plan: Plan, root: Path = TOP) -> Path | None:
    """Resolve the bundled SoC Auxcode slice when a board uses BootROM packing."""
    if not (plan.board["uboot_main_reg"] and plan.soc["aux_firmware"]):
        return None
    return (
        root
        / "boards"
        / plan.board["soc_vendor"]
        / plan.soc["chip"]
        / plan.soc["aux_firmware"]
    )


def package(plan: Plan, donor: Path, payload: Path, dest: Path) -> None:
    """Keep the original donor read-only and use only the selected tool."""
    board, soc = plan.board, plan.soc
    first = next((p for p in plan.layout["partitions"] if p["index"] == 1), None)
    if first is None:
        raise ValueError("Missing bootloader partition 1 in layout")
    length = first["num_sectors"] * 512
    if (
        not board["uboot_main_reg"]
        or donor.is_symlink()
        or not donor.is_file()
        or donor.stat().st_size not in {length, soc["aux_bytes"]}
        or soc["aux_offset"] + soc["aux_bytes"] > length
    ):
        raise ValueError("Missing register profile or incorrect donor size")
    with donor.open("rb") as stream:
        if donor.stat().st_size == length:
            stream.seek(soc["aux_offset"])
        aux = stream.read(soc["aux_bytes"])
    if (
        len(aux) != soc["aux_bytes"]
        or hashlib.sha256(aux).hexdigest() != soc["aux_sha256"]
    ):
        raise ValueError("Donor Auxcode mismatch")
    src = component(plan, "u-boot")
    tool = src / soc["uboot_tool"]
    tool_text = tool.read_text()
    flag = "--main-reg" if "--main-reg" in tool_text else "--reg"
    args = [
        sys.executable,
        tool,
        "--payload",
        payload,
        "--output",
        dest,
        flag,
        tool.parent / board["uboot_main_reg"],
    ]
    if "--aux-sha256" in tool_text:
        args.extend(["--aux-sha256", soc["aux_sha256"]])
    for slot in board["uboot_reg_slots"]:
        index, reg = slot.split("=")
        args.extend(["--slot", f"{index}={tool.parent / reg}"])
    if not board["uboot_reg_slots"]:
        args.append("--no-multireg")
    # Only the verified slice belongs in the build, even for a full donor.
    with tempfile.TemporaryDirectory() as tmp:
        carrier = Path(tmp) / "aux.bin"
        with carrier.open("xb") as stream:
            stream.seek(soc["aux_offset"])
            stream.write(aux)
            stream.truncate(length)
        subprocess.run([*args, "--donor", carrier], check=True)
    if dest.stat().st_size != length:
        raise ValueError("Incorrect boot image length")


if __name__ == "__main__":
    if len(sys.argv) == 4:
        package(current(), *map(Path, sys.argv[1:]))
    elif len(sys.argv) == 3:
        selected = current()
        bundled = default_donor(selected)
        if bundled is not None:
            package(selected, bundled, Path(sys.argv[1]), Path(sys.argv[2]))
    else:
        raise SystemExit("Usage: uboot_donor.py [DONOR] PAYLOAD OUTPUT")
