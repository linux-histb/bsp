#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Publish one reproducible, self-contained archive from a verified release."""

import hashlib
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from board_plan import TOP, Plan, current, output_root
from bootargs_tool import check
from layout_header import shell_layout
from snapshot import verified_build
from sources import checksum_lines, sha
from uboot_provenance import eligible, variant_products

sys.path.insert(0, str(TOP / "tests"))
from artifacts import main as verify_dist


def bootloader(work: Path, plan: Plan, compiled: dict[str, str]) -> dict:
    """Require the complete default variant, even if a donor build exists."""
    folder = work / "uboot"
    bound = {k: v for k, v in compiled.items() if k.startswith("uboot/")}
    check(bound and eligible(work, plan, "uboot") == bound, "unbound default U-Boot")
    check(
        {path.name for path in folder.iterdir()} == {Path(k).name for k in bound},
        "unexpected U-Boot files",
    )
    return json.loads((folder / "provenance.json").read_bytes())


def archive(path: Path, board: str, files: dict[str, Path]) -> None:
    """Build fresh tar headers, independent of host ownership, mode and time."""
    with tarfile.open(path, "w") as tar:
        root = tarfile.TarInfo(board)
        root.type = tarfile.DIRTYPE
        root.mode = 0o755
        tar.addfile(root)
        for name, source in sorted(files.items()):
            entry = tarfile.TarInfo(f"{board}/{name}")
            entry.size = source.stat().st_size
            with source.open("rb") as stream:
                tar.addfile(entry, stream)


def storage(plan: Plan) -> dict:
    """Describe sector geometry and the protected per-device identity."""
    layout = plan.layout
    return {
        "sector_size": layout["sector_size"],
        "min_sectors": layout["min_sectors"],
        "disk_sectors": layout["disk_sectors"],
        "partition_source": layout["partition_source"],
        "partitions": layout["partitions"],
        "protected_ranges": layout["protected_ranges"],
        "identity": {
            "partition": layout["identity_partition"],
            "format": layout["identity_format"],
            "offset": layout["identity_offset"],
        },
        "root_partition": layout["root_partition"],
        "root_label": layout["root_label"],
    }


def image_window(plan: Plan, role: str, path: Path) -> dict:
    """Bind only known partition images to their exact write windows."""
    layout = plan.layout
    if role == "kernel":
        image = path.read_bytes()
        check(len(image) <= plan.kernel_limit, "kernel exceeds its write window")
        return {
            "partition": layout["kernel_partition"],
            "window_bytes": plan.kernel_limit,
            "padded_sha256": hashlib.sha256(
                image.ljust(plan.kernel_limit, b"\0")
            ).hexdigest(),
        }
    if role == "bootargs":
        part = plan.partition("env")
    elif role == "bootloader" and layout["kind"] == "emmc-5part":
        part = layout["partitions"][0]
    else:
        return {}
    return {
        "partition": part["index"],
        "window_bytes": part["num_sectors"] * layout["sector_size"],
    }


def bundle(work: Path, plan: Plan) -> Path:
    """Bind public files to the release pin and publish the checksum last."""
    pins = verified_build(work, plan)
    check(pins["build_mode"] == "release", "release build required")
    dist = work / "dist"
    verify_dist(dist, plan)
    board = plan.board["board"]
    provenance = json.loads((dist / "provenance.json").read_bytes())
    roles = {
        plan.layout["daily_file"]: "kernel",
        "modules.tar.zst": "modules",
        "kernel.config": "kernel-config",
        "Module.symvers": "module-symbols",
        "rescue.img": "rescue",
    }
    if plan.layout["env_format"] != "none":
        roles["bootargs.img"] = "bootargs"
    files = {name: dist / name for name in roles}
    if plan.board["uboot_defconfig"]:
        provenance["uboot"] = bootloader(work, plan, pins["compiled_sha256"])
        for name in variant_products(plan, "uboot"):
            roles[name] = "bootloader" if name == "bootloader.img" else "u-boot"
            files[name] = work / "uboot" / name
    hashes = {name: sha(path) for name, path in files.items()}
    manifest = {
        "format": 1,
        "bsp": pins["bsp"],
        "compatible": plan.board["compatible"],
        "soc": plan.soc["chip"],
        "policy": plan.policy_digest,
        "sources": {
            name: {"commit": spec["commit"], "tree": spec["tree"]}
            for name, spec in pins["sources"].items()
        },
        "soc_firmware": plan.soc["soc_firmware"],
        "allow_daily_initrd": plan.board["allow_daily_initrd"],
        "histb_layout_sha256": hashlib.sha256(shell_layout(plan).encode()).hexdigest(),
        "storage": storage(plan),
        "sources_lock_sha256": pins["lock_sha256"],
        "board": board,
        "kernel": plan.board["release"],
        "layout": plan.layout["kind"],
        "usb_file": plan.layout["usb_file"],
        "flash_enabled": plan.flash_enabled,
        "hardware_tested": False,
        "files": [
            {
                "role": roles[name],
                "name": name,
                "size": path.stat().st_size,
                "sha256": hashes[name],
                **image_window(plan, roles[name], path),
            }
            for name, path in sorted(files.items())
        ],
    }
    out = work / "bundles"
    out.mkdir(exist_ok=True)
    target = out / f"{board}-{pins['bsp'][:12]}.tar.zst"
    sidecar = out / (target.name + ".sha256")
    with tempfile.TemporaryDirectory(dir=out) as scratch:
        stage = Path(scratch)
        for name, data in (
            ("manifest.json", manifest),
            ("provenance.json", provenance),
        ):
            files[name] = stage / name
            files[name].write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")
            hashes[name] = sha(files[name])
        files["SHA256SUMS"] = stage / "SHA256SUMS"
        files["SHA256SUMS"].write_bytes(checksum_lines(hashes))
        raw = stage / "release.tar"
        archive(raw, board, files)
        packed = stage / target.name
        subprocess.run(
            ["zstd", "-T1", "-19", "--no-progress", raw, "-o", packed], check=True
        )
        digest = sha(packed)
        pending = stage / sidecar.name
        pending.write_bytes(checksum_lines({target.name: digest}))
        check(
            not (target.is_symlink() or sidecar.is_symlink()), "unexpected bundle link"
        )
        if target.exists():
            check(
                sha(target) == digest, f"different bundle already exists: {target.name}"
            )
        else:
            packed.replace(target)
        pending.replace(sidecar)
    return target


if __name__ == "__main__":
    selected = current()
    print(bundle(output_root(selected.board["board"]), selected))
