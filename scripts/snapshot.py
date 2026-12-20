#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Record actual inputs without writing filesystem paths or file contents."""

import json
import os
import sys
from pathlib import Path

from board_plan import TOP, Plan, current, source_root
from sources import checkout_name, component, git, sha, verify_tree


def state(root: Path) -> dict[str, str | bool]:
    """Read commit, tree and tracked or untracked edits for a checkout."""
    return {
        "head": git(root, "rev-parse", "HEAD"),
        "tree": git(root, "rev-parse", "HEAD^{tree}"),
        "dirty": bool(git(root, "status", "--porcelain")),
    }


def inputs(plan: Plan, root: Path = TOP) -> dict[str, str]:
    """Hash the board, SoC, fragments, overlays, policy and patch files."""
    directory = root / plan.directory
    soc = root / "boards" / plan.board["soc_vendor"] / plan.board["soc"] / "soc.toml"
    files = [soc, root / "boot" / plan.soc["trampoline"], *directory.rglob("*")]
    return {str(path.relative_to(root)): sha(path) for path in files if path.is_file()}


def snapshot(dest: Path) -> None:
    """Enforce immutable release inputs or label local development changes."""
    plan = current()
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
    content = {
        "build_mode": mode,
        "board": plan.board["board"],
        "bsp": states["bsp"]["head"],
        "sources": plan.sources,
        "inputs": inputs(plan),
        "source_state": states,
        "lock_sha256": sha(TOP / "sources.lock"),
    }
    dest.write_text(json.dumps(content, indent=2, sort_keys=True) + "\n")
    print(f"Recorded {mode} inputs for {plan.board['board']}")


if __name__ == "__main__":
    snapshot(Path(sys.argv[1]))
