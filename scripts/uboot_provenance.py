# SPDX-License-Identifier: GPL-2.0-only
"""Bind independently built U-Boot variants to their source and DDR recipe."""

import argparse
import json
from pathlib import Path

from board_plan import Plan, current
from image_contract import digest
from sources import checksum_lines, patches, sha

VARIANTS = {
    "uboot": ("u-boot.bin", "bootloader.img"),
    "uboot-local": ("u-boot.bin", "bootloader.img"),
}
RECORD = "provenance.json"


def variant_products(plan: Plan, variant: str) -> tuple[str, ...]:
    """Select the outputs owned by a U-Boot variant for this board plan."""
    if variant == "uboot" and not (
        plan.board["uboot_main_reg"] and plan.soc["aux_firmware"]
    ):
        return ("u-boot.bin",)
    return VARIANTS[variant]


def producer(plan: Plan, variant: str) -> dict[str, str]:
    """Identify the verified source pin, ordered patches and register selection."""
    spec = plan.sources["u-boot"]
    recipe = {
        "defconfig": plan.board["uboot_defconfig"],
        "dtb_mode": plan.board["uboot_dtb_mode"],
        "main_reg": plan.board["uboot_main_reg"],
        "reg_slots": plan.board["uboot_reg_slots"],
        "tool": plan.soc["uboot_tool"],
        "patches": [sha(p) for p in patches(plan, "u-boot")],
    }
    inputs = {
        "format": "2",
        "board": plan.board["board"],
        "commit": spec["commit"],
        "tree": spec["tree"],
        "profile_sha256": digest(json.dumps(recipe, sort_keys=True).encode()),
    }
    if "bootloader.img" in variant_products(plan, variant):
        inputs["aux_sha256"] = plan.soc["aux_sha256"]
        if variant == "uboot":
            inputs["aux_firmware"] = plan.soc["aux_firmware"]
    return inputs


def products(directory: Path, variant: str, plan: Plan | None = None) -> dict[str, str]:
    """Hash only the outputs owned by this variant."""
    names = variant_products(plan, variant) if plan is not None else VARIANTS[variant]
    result = {}
    for name in names:
        path = directory / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("Missing U-Boot product")
        result[name] = sha(path)
    return result


def publish(
    directory: Path,
    variant: str,
    inputs: dict[str, str],
    plan: Plan | None = None,
) -> None:
    """Write the companion in the private build directory before publication."""
    hashes = products(directory, variant, plan)
    record = {"inputs": inputs, "sha256": hashes}
    (directory / RECORD).write_text(json.dumps(record, sort_keys=True, indent=2) + "\n")
    (directory / "SHA256SUMS").write_bytes(
        checksum_lines({**hashes, RECORD: sha(directory / RECORD)})
    )


def eligible(work: Path, plan: Plan, variant: str) -> dict[str, str]:
    """Ignore old variants, but fail if a current product changed after its build."""
    directory = work / variant
    record = directory / RECORD
    if "u-boot" not in plan.sources or not record.is_file():
        return {}
    if directory.is_symlink() or record.is_symlink():
        raise ValueError("Unexpected U-Boot link")
    saved = json.loads(record.read_bytes())
    if saved["inputs"] != producer(plan, variant):
        return {}
    hashes = products(directory, variant, plan)
    if saved != {"inputs": saved["inputs"], "sha256": hashes}:
        raise ValueError("Changed compiled artifacts in " + variant)
    hashes[RECORD] = sha(record)
    sums = directory / "SHA256SUMS"
    if (
        sums.is_symlink()
        or not sums.is_file()
        or sums.read_bytes() != checksum_lines(hashes)
    ):
        raise ValueError("Invalid U-Boot distribution checksums")
    hashes[sums.name] = sha(sums)
    return {f"{variant}/{name}": value for name, value in hashes.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("variant", choices=VARIANTS)
    parser.add_argument("--start", action="store_true")
    args = parser.parse_args()
    plan = current()
    if (args.work.parent / "plan.json").read_text() != plan.dump():
        raise ValueError("Board plan changed during U-Boot build")
    inputs = producer(plan, args.variant)
    before = args.work / "inputs.json"
    if args.start:
        before.write_text(json.dumps(inputs))
    elif json.loads(before.read_bytes()) != inputs:
        raise ValueError("U-Boot inputs changed during build")
    else:
        publish(args.work / "artifacts", args.variant, inputs, plan)
