#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Record actual inputs without writing filesystem paths or file contents."""

import json
import os
import sys
from pathlib import Path

from board_plan import TOP, Plan, current, source_root
from image_contract import versions
from sources import checkout_name, component, git, sha, verify_tree
from uboot_provenance import VARIANTS, eligible


def state(root: Path) -> dict[str, str | bool]:
    """Read commit, tree and tracked or untracked edits for a checkout."""
    return {
        "head": git(root, "rev-parse", "HEAD"),
        "tree": git(root, "rev-parse", "HEAD^{tree}"),
        "dirty": bool(git(root, "status", "--porcelain")),
    }


def inputs(plan: Plan, root: Path = TOP) -> dict[str, str]:
    """Hash the board, SoC, firmware, fragments, overlays, policy and patch files."""
    directory = root / plan.directory
    chip_dir = root / "boards" / plan.board["soc_vendor"] / plan.board["soc"]
    soc = chip_dir / "soc.toml"
    files = [soc, root / "boot" / plan.soc["trampoline"], *directory.rglob("*")]
    if plan.soc["aux_firmware"]:
        files.append(chip_dir / plan.soc["aux_firmware"])
    for entry in plan.soc["soc_firmware"]:
        files.append(chip_dir / entry.split()[0])
    return {str(path.relative_to(root)): sha(path) for path in files if path.is_file()}


def source_snapshot(plan: Plan) -> dict[str, object]:
    """Enforce immutable release inputs or label local development changes."""
    mode = os.environ.get("BUILD_MODE", "release")
    if mode not in {"release", "dev"}:
        raise ValueError("Unknown build mode")
    states = {"bsp": state(TOP)}
    if mode == "release" and states["bsp"]["dirty"]:
        raise ValueError("Release requires a clean BSP checkout")
    for name, spec in plan.sources.items():
        path = source_root() / checkout_name(plan, name)
        if mode == "release":
            verify_tree(path, spec)
        states[name] = state(path)
        if name in plan.board["source_patches"]:
            patched = component(plan, name)
            if git(patched, "diff", "--name-only") or git(patched, "ls-files", "-o"):
                raise ValueError("Patch tree changed")
            states[name]["patched_tree"] = git(patched, "write-tree")
    return {
        "build_mode": mode,
        "board": plan.board["board"],
        "bsp": states["bsp"]["head"],
        "sources": plan.sources,
        "inputs": inputs(plan),
        "source_state": states,
        "lock_sha256": sha(TOP / "sources.lock"),
    }


def compile_versions(plan: Plan) -> dict[str, str]:
    """Identify the actual compilers and the selected source-only 8051 assembler."""
    tools = versions()
    firmware = component(plan, "trusted-firmware-a")
    assembler = firmware / "plat/hisilicon" / plan.soc["platform"] / "assemble.py"
    if assembler.is_file():
        tools["8051_assembler_sha256"] = sha(assembler)
    return tools


def compiled_outputs(work: Path, plan: Plan) -> dict[str, str]:
    """Hash the exact board products consumed by packaging, including rescue modules."""
    obj = work / "obj"
    boot = obj / "arch" / plan.soc["arch"] / "boot"
    modules = work / "stage/usr/lib/modules" / plan.board["release"]
    files = {
        "arm64_image": boot / "Image",
        "arm64_dtb": boot / "dts" / plan.soc["dt_vendor"] / plan.board["dtb"],
        "arm64_bl31": work / "tfa-out" / plan.soc["platform"] / "release/bl31.bin",
        "kernel.config": obj / ".config",
        "Module.symvers": obj / "Module.symvers",
        "modules.tar.zst": obj / "modules.tar.zst",
        "gen_init_cpio": obj / "usr/gen_init_cpio",
        "modules.dep": modules / "modules.dep",
    }
    for path in sorted(modules.rglob("*.ko")):
        files[str(path.relative_to(work))] = path
    outputs = {key: sha(path) for key, path in files.items()}
    for variant in VARIANTS:
        outputs.update(eligible(work, plan, variant))
    return outputs


def complete_build(
    work: Path, plan: Plan, before: dict[str, object], tools: dict[str, str]
) -> None:
    """Publish a completion record only after the second source check passes."""
    if before != source_snapshot(plan):
        raise ValueError("Sources changed during build")
    record = {
        **before,
        "compile_versions": tools,
        "compiled_sha256": compiled_outputs(work, plan),
    }
    pending = work / "after.json"
    pending.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    pending.replace(work / "pinned.json")


def verified_build(work: Path, plan: Plan) -> dict[str, object]:
    """Recheck source and compiled inputs before reusing any build product."""
    record = json.loads((work / "pinned.json").read_bytes())
    if not record.get("compile_versions") or not record.get("compiled_sha256"):
        raise ValueError("Missing build provenance, run a clean build")
    sources = {
        k: v
        for k, v in record.items()
        if k not in {"compile_versions", "compiled_sha256"}
    }
    if sources != source_snapshot(plan):
        raise ValueError("Changed sources require a cold build")
    if record["compiled_sha256"] != compiled_outputs(work, plan):
        raise ValueError("Changed compiled artifacts require a cold build")
    return record


if __name__ == "__main__":
    content = source_snapshot(current())
    Path(sys.argv[1]).write_text(json.dumps(content, indent=2, sort_keys=True) + "\n")
    print(f"Recorded {content['build_mode']} inputs for {content['board']}")
