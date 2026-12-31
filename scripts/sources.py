#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Fetch only pinned source trees and verified Debian rescue packages."""

import argparse
import fcntl
import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from board_plan import LOCK, TOP, Plan, current, output_root, source_root

PACKAGES = LOCK["debian"]["packages"]
DEBS = {"debs/" + Path(pkg["filename"]).name: pkg["sha256"] for pkg in PACKAGES}


def sha(path: Path) -> str:
    """Stream a file through SHA-256."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checksum_lines(hashes: dict[str, str]) -> bytes:
    """Use the same basename-only checksum format for all public outputs."""
    return "".join(f"{hashes[name]}  {name}\n" for name in sorted(hashes)).encode()


def validate(vault: Path, names: dict[str, str]) -> None:
    """Reject missing, replaced or damaged packages."""
    for rel, expected in names.items():
        path = vault / rel
        if path.is_symlink() or not path.is_file() or sha(path) != expected:
            raise ValueError(f"Bad package: {rel}")


def packages(vault: Path, tools_only: bool = False) -> None:
    """Fetch by exact pool path, with a timestamped Debian snapshot fallback."""
    if not DEBS or len(PACKAGES) != len(DEBS):
        raise ValueError("Expected unique ARM64 packages")
    stamp = LOCK["debian"]["snapshot"]
    origins = (
        "https://deb.debian.org/debian",
        f"https://snapshot.debian.org/archive/debian/{stamp}",
    )
    (vault / "debs").mkdir(parents=True, exist_ok=True)
    selected = {}
    for pkg in PACKAGES:
        name = pkg["filename"]
        if tools_only and not Path(name).name.startswith("busybox-static_"):
            continue
        selected["debs/" + Path(name).name] = pkg["sha256"]
        if (
            not name.startswith("pool/main/")
            or ".." in name
            or not name.endswith("_arm64.deb")
        ):
            raise ValueError(name)
        dest = vault / "debs" / Path(name).name
        if dest.exists() or dest.is_symlink():
            validate(vault, {"debs/" + dest.name: pkg["sha256"]})
            continue
        if os.getenv("OFFLINE") == "1":
            raise FileNotFoundError(f"Offline cache miss: {dest.name}")
        for origin in origins:
            try:
                with tempfile.TemporaryDirectory(dir=dest.parent) as scratch:
                    part = Path(scratch) / "package"
                    with (
                        urlopen(f"{origin}/{name}", timeout=45) as response,
                        part.open("xb") as out,
                    ):
                        shutil.copyfileobj(response, out)
                    if sha(part) != pkg["sha256"]:
                        raise ValueError(f"SHA-256 mismatch: {dest.name}")
                    part.replace(dest)
                break
            except (URLError, TimeoutError) as exc:
                print(f"{dest.name}: {exc}")
        else:
            raise RuntimeError(f"Unavailable: {dest.name}")
    if not selected:
        raise ValueError("Missing check tools")
    validate(vault, selected)
    print(f"Verified {len(selected)} ARM64 packages")


def git(path: Path, *args: str) -> str:
    """Run Git in one checkout, failing on any error."""
    return subprocess.check_output(
        ["git", "--no-optional-locks", "-C", path, *args], text=True
    ).strip()


def verify_tree(path: Path, spec: dict[str, str], *, allow_edits: bool = False) -> None:
    """Check both the Git identity and the actual working tree."""
    if path.is_symlink() or not (path / ".git").is_dir():
        raise ValueError(f"Expected an independent checkout at {path}")
    if git(path, "rev-parse", "HEAD") != spec["commit"]:
        raise ValueError(f"Unpinned revision: {path}")
    if git(path, "rev-parse", "HEAD^{tree}") != spec["tree"]:
        raise ValueError(f"Tree mismatch: {path}")
    if not allow_edits and git(path, "status", "--porcelain", "--ignored"):
        raise ValueError(f"Dirty checkout: {path}. Keep local work before updating.")


def checkout_name(plan: Plan, name: str) -> str:
    """Never move a shared HEAD to satisfy an alternate board pin."""
    pin = plan.sources[name]
    if name in plan.board["source_overrides"]:
        return name + "-" + pin["commit"]
    return name


def component(plan: Plan, name: str) -> Path:
    """Return the verified source or the private patched copy."""
    if name in plan.board["source_patches"]:
        return output_root(plan.board["board"]) / "patched" / name
    return source_root() / checkout_name(plan, name)


def host_source(name: str, relative: str = "") -> Path:
    """Resolve a host test input from the board's selected component."""
    path = component(current(), name) / relative
    if not path.exists() and (
        os.getenv("HISTB_POST_BUILD") == "1" or os.getenv("CI") == "true"
    ):
        raise FileNotFoundError(
            f"Missing {name} test source {relative!r}. Run make prepare."
        )
    return path


def patches(plan: Plan, name: str) -> list[Path]:
    """Resolve the ordered patch queue for one component."""
    return [
        TOP / plan.directory / "patches" / file
        for file in plan.board["source_patches"].get(name, [])
    ]


def prepare(
    plan: Plan, dev: bool = False, root: Path | None = None, *, uboot: bool = False
) -> None:
    """Install missing sources atomically without resetting an existing checkout."""
    if root is None:
        if source_root().parent.is_symlink():
            raise ValueError("Unexpected source parent link")
        root = source_root()
    if root.is_symlink():
        raise ValueError("Unexpected source link")
    root.mkdir(exist_ok=True, parents=True)
    if uboot and "u-boot" not in plan.sources:
        raise ValueError("Board uses the stock bootloader")
    path = root / ".sources.lock"
    with os.fdopen(
        os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "r+"
    ) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        install(plan, root, dev=dev, uboot=uboot)


def install(plan: Plan, root: Path, *, dev: bool, uboot: bool) -> None:
    """Publish only complete checkouts under the exclusive source lock."""
    mirror = os.getenv("HISTB_MIRROR")
    selected = {"u-boot": plan.sources["u-boot"]} if uboot else plan.sources
    for name, spec in selected.items():
        url = spec["url"]
        dest = root / checkout_name(plan, name)
        if not dest.exists():
            with tempfile.TemporaryDirectory(dir=os.getenv("TMPDIR", root)) as scratch:
                checkout = Path(scratch) / "repo"
                if name == "u-boot":
                    # Keep the annotated release tag for setlocalversion.
                    if mirror:
                        bare = Path(mirror).resolve() / "u-boot.git"
                        if not bare.is_dir():
                            raise FileNotFoundError(bare)
                        url = bare.as_uri()
                    elif os.getenv("OFFLINE") == "1":
                        raise FileNotFoundError("Offline U-Boot checkout missing")
                    git(root, "init", "-q", str(checkout))
                    tag = "refs/tags/" + spec["tag"]
                    git(
                        checkout,
                        "fetch",
                        "--no-tags",
                        "--depth=32",
                        url,
                        spec["commit"],
                        f"{tag}:{tag}",
                    )
                elif mirror:
                    bare = Path(mirror).resolve() / (name + ".git")
                    if not bare.is_dir():
                        raise FileNotFoundError(bare)
                    git(
                        root,
                        "clone",
                        "-q",
                        "--no-checkout",
                        "--shared",
                        str(bare),
                        str(checkout),
                    )
                    git(checkout, "remote", "remove", "origin")
                elif os.getenv("OFFLINE") == "1":
                    raise FileNotFoundError(f"Offline checkout missing: {name}")
                else:
                    git(root, "init", "-q", str(checkout))
                    git(checkout, "remote", "add", "origin", url)
                    git(
                        checkout,
                        "fetch",
                        "--no-tags",
                        "--depth=1",
                        "origin",
                        spec["commit"],
                    )
                git(checkout, "checkout", "-q", "--detach", spec["commit"])
                verify_tree(checkout, spec)
                checkout.rename(dest)
        verify_tree(dest, spec, allow_edits=dev)
        queue = patches(plan, name)
        if queue:
            private = component(plan, name)
            private.parent.mkdir(exist_ok=True)
            if private.parent.is_symlink() or private.is_symlink():
                raise ValueError("Unexpected patch link")
            with tempfile.TemporaryDirectory(dir=private.parent) as tmp:
                git(root, "clone", "--shared", "-nq", str(dest), tmp)
                git(Path(tmp), "checkout", "-q", "--detach", spec["commit"])
                for patch in queue:
                    git(Path(tmp), "apply", "--index", str(patch))
                if private.exists():
                    shutil.rmtree(private)
                Path(tmp).rename(private)
        if name == "u-boot":
            tag = "refs/tags/" + spec["tag"]
            if git(dest, "rev-parse", tag + "^{commit}") != spec["base"]:
                raise ValueError("Unexpected U-Boot release tag")
            git(dest, "merge-base", "--is-ancestor", spec["base"], "HEAD")
        print(f"{name} {spec['branch']} {spec['commit']} tree verified")


def main() -> None:
    """Resolve sources for this board and verify the shared package cache."""
    parser = argparse.ArgumentParser()
    parser.add_argument("vault", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dev", action="store_true")
    mode.add_argument("--uboot", action="store_true")
    mode.add_argument("--tools-only", action="store_true")
    args = parser.parse_args()
    if args.tools_only:
        packages(args.vault, True)
        return
    prepare(current(), args.dev, uboot=args.uboot)
    if not args.uboot:
        packages(args.vault)


if __name__ == "__main__":
    main()
