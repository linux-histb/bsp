#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build a selected ARM64 board with out-of-tree objects and incremental Kbuild."""

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

from board_plan import Plan, current, output_root
from snapshot import compile_versions, complete_build, source_snapshot
from sources import component, patches


def run(*args: str | Path) -> None:
    """Stop immediately if a tool reports an error."""
    subprocess.run(args, check=True)


def compiler_prefix() -> str:
    """Detect ccache unless the developer has explicitly forced a mode."""
    choice = os.environ.get("USE_CCACHE")
    if choice == "0":
        return ""
    if choice not in (None, "1"):
        raise ValueError("USE_CCACHE must be 0, 1 or unset")
    if shutil.which("ccache"):
        return "ccache "
    if choice == "1":
        raise FileNotFoundError("USE_CCACHE=1 requires ccache on PATH")
    return ""


def standby(plan: Plan) -> list[str]:
    """Give the platform its board-specific cold-standby settings."""
    b = plan.board
    keys = ",".join(f"{key:#010x}" for key in b["pmoc_wake_keys"])
    if not keys:
        raise ValueError("HISTB_PMOC_KEYS must not be empty")
    values = [
        f"HISTB_PMOC_IR_PROTOCOL={b['pmoc_ir_protocol']}",
        f"HISTB_PMOC_LED_MODE={int(b['pmoc_led_mode'] == 'gpio')}",
        f"HISTB_PMOC_KEYS={keys}",
    ]
    if b["pmoc_led_mode"] == "gpio":
        power, status = 1 << b["pmoc_led_power"], 1 << b["pmoc_led_status"]
        values.extend(
            [
                f"HISTB_PMOC_LED_BANK={b['pmoc_led_bank']}",
                f"HISTB_PMOC_LED_MASK={power | status:#x}",
                f"HISTB_PMOC_LED_STANDBY={status:#x}",
                f"HISTB_PMOC_LED_WAKE={power:#x}",
            ]
        )
    values.append(f"GK6323_PMOC_HAS_CEC={int(b['has_cec'])}")
    return values


def compile_board(plan: Plan) -> None:
    """Refresh configuration on input changes and compile the selected components."""
    board, soc = plan.board, plan.soc
    work = output_root(board["board"])
    obj = work / "obj"
    stage = work / "stage"
    for path in (obj, stage, work / "tfa-out"):
        if path.is_symlink():
            raise ValueError("Output link refused")
    jobs = os.environ["JOBS"]
    cache = compiler_prefix()
    args = [
        "make",
        "-C",
        str(component(plan, "linux")),
        f"O={obj}",
        f"ARCH={soc['arch']}",
        "LLVM=1",
        "LLVM_IAS=1",
        "CROSS_COMPILE=aarch64-linux-gnu-",
        f"CC={cache}clang",
        "LD=ld.lld",
        f"HOSTCC={cache}gcc",
        f"HOSTCXX={cache}g++",
        "LOCALVERSION=",
        f"-j{jobs}",
    ]
    # Kconfig embeds detected tool versions even without Rust or BTF code.
    # Keep the optional probes identical on minimal and fully equipped hosts.
    if "rustc" not in board["kernel_tools"]:
        args.extend(["RUSTC=/bin/false", "HOSTRUSTC=/bin/false"])
    if "pahole" not in board["kernel_tools"]:
        args.append("PAHOLE=")
    # Invalidate the old pin before the first in-place mutation.
    (work / "pinned.json").unlink(missing_ok=True)
    obj.mkdir(exist_ok=True)
    default = (
        component(plan, "linux") / "arch" / soc["arch"] / "configs" / board["defconfig"]
    )
    key = hashlib.sha256(plan.dump().encode())
    key.update(default.read_bytes())
    stamp = obj / ".histb-config"
    if (
        not (obj / ".config").exists()
        or not stamp.exists()
        or stamp.read_text() != key.hexdigest()
    ):
        run(*args, board["defconfig"])
        run(*args, "olddefconfig")
        # kernelrelease reads auto.conf, which may still name the base defconfig.
        run(*args, "syncconfig")
        stamp.write_text(key.hexdigest())
    release = subprocess.check_output(
        [*args, "-s", "--no-print-directory", "kernelrelease"], text=True
    ).strip()
    if release != board["release"]:
        raise ValueError(f"Unexpected module ABI: {release}")
    run(*args, f"{soc['dt_vendor']}/{board['dtb']}")
    run(*args, "Image", "modules")
    if stage.exists():
        shutil.rmtree(stage)
    (stage / "usr/lib").mkdir(parents=True)
    (stage / "lib").symlink_to("usr/lib")
    run(*args, "modules_install", f"INSTALL_MOD_PATH={stage}", "INSTALL_MOD_STRIP=1")
    modules = stage / "usr/lib/modules" / release
    for name in board["external_modules"]:
        external = work / "modules" / name
        if external.parent.is_symlink() or external.is_symlink():
            raise ValueError("Unexpected module link")
        if external.exists():
            shutil.rmtree(external)
        shutil.copytree(
            component(plan, name),
            external,
            ignore=shutil.ignore_patterns(".git"),
            symlinks=True,
        )
        run(*args, f"M={external}", "modules")
        run(
            *args,
            f"M={external}",
            "modules_install",
            f"INSTALL_MOD_PATH={stage}",
            "INSTALL_MOD_STRIP=1",
        )
    if (modules / "build").is_symlink():
        (modules / "build").unlink()
    run("depmod", "-b", stage, release)
    version = plan.sources["trusted-firmware-a"]["build_string"]
    firmware = work / "tfa-out"
    profile = standby(plan)
    fingerprint = json.dumps(
        [
            profile,
            soc["platform"],
            plan.sources["trusted-firmware-a"],
            [
                hashlib.sha256(p.read_bytes()).hexdigest()
                for p in patches(plan, "trusted-firmware-a")
            ],
        ],
        sort_keys=True,
    )
    saved = firmware / ".histb-profile"
    if firmware.exists() and (not saved.exists() or saved.read_text() != fingerprint):
        shutil.rmtree(firmware)
    saved.unlink(missing_ok=True)
    run(
        "make",
        "-C",
        component(plan, "trusted-firmware-a"),
        f"BUILD_BASE={work}/tfa-out",
        "CROSS_COMPILE=aarch64-linux-gnu-",
        f"PLAT={soc['platform']}",
        f"BUILD_STRING={version}",
        *profile,
        "DEBUG=0",
        "LOG_LEVEL=20",
        f"-j{jobs}",
        "bl31",
    )
    protocol = board["pmoc_ir_protocol"]
    if protocol != "nec":
        pmoc_include = firmware / soc["platform"] / "release" / "pmoc.inc"
        marker = f"/* Standby IR protocol: {protocol} */"
        if not pmoc_include.is_file() or marker not in pmoc_include.read_text():
            raise ValueError("TF-A did not generate the configured standby IR protocol")
    saved.write_text(fingerprint)
    archive = work / "modules.tar"
    run(
        "tar",
        "--sort=name",
        "--numeric-owner",
        "--owner=0",
        "--group=0",
        "--mtime=@0",
        "-C",
        stage,
        "-cf",
        archive,
        "usr/lib/modules",
    )
    run("zstd", "-q", "-f", "-T1", "-8", "-o", obj / "modules.tar.zst", archive)
    archive.unlink()


if __name__ == "__main__":
    plan = current()
    work = output_root(plan.board["board"])
    before = source_snapshot(plan)
    tools = compile_versions(plan)
    compile_board(plan)
    complete_build(work, plan, before, tools)
