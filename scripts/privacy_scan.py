#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check the actual Git index, never the unstaged replacement for a blob."""

import argparse
import os
import posixpath
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX = 512 * 1024
MAC = re.compile(rb"(?i)(?<![0-9a-f])(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}(?![0-9a-f])")
PRIVATE = re.compile(rb"(?i)-{5}BEGIN [^\r\n]*?PRIVATE KEY-{5}")
PUB = re.compile(rb"(?:ssh-(?:ed25519|rsa)|ecdsa-sha2-nistp\d+)\s+[A-Za-z0-9+/]{34,}")
SERIAL = re.compile(
    rb'(?im)^\s*[+ -]?(?:serial(?:no)?|sn)\s*=\s*["\x27]?'
    rb'([a-z0-9_-]{5,32})\s*["\x27]?\s*$'
)
DENY = re.compile(
    r"(?i)(?:^|/)(?:local-only|devices|\.env|\.git)(?:/|$)|\.(?:img|uimage|"
    r"bin|ko|tar[^/]*|zip|xz|7z|gz|bz2|deb|bundle|zst|pem|key|pub|exe|dll|"
    r"jpe?g|png|local\.conf)$"
)


def blacklist(folder: Path) -> set[bytes]:
    """Read device identifiers for local comparisons without logging them."""
    bad = set()
    for path in folder.glob("*.conf"):
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, separator, value = line.partition("=")
            if not separator:
                continue
            value = value.strip().strip('"').strip("'").lower()
            if key.strip().upper() == "SERIAL" and len(value) >= 4:
                bad.add(value.encode())
            if key.strip().upper() == "MAC":
                raw = re.sub("[:-]", "", value)
                if len(raw) == 12:
                    for separator in ("", ":", "-"):
                        bad.add(
                            separator.join(
                                raw[i : i + 2] for i in range(0, 12, 2)
                            ).encode()
                        )
    return bad


def scan(path: str, data: bytes, mode: str, deny: set[bytes]) -> str | None:
    """Return the first rejection reason without disclosing matching data."""
    if mode == "160000":
        return "gitlink"
    if mode not in ("100644", "100755", "120000"):
        return "unsupported mode"
    if (
        DENY.search(path)
        or "\\" in path
        or path.startswith("/")
        or ".." in path.split("/")
    ):
        return "blocked path"
    if len(data) > MAX:
        return "over 512 KiB"
    if b"\0" in data or b"\r" in data:
        return "binary or non-LF"
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError:
        return "non UTF-8"
    if path != "README.zh-CN.md" and re.search(
        r"[\u3000-\u303f\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
        r"\U00020000-\U000323af]",
        path + content,
    ):
        return "CJK text outside README.zh-CN.md"
    if mode == "120000":
        link = posixpath.normpath(posixpath.join(posixpath.dirname(path), content))
        if (
            link.startswith(("/", "../"))
            or link == ".."
            or "\\" in content
            or ":" in content
        ):
            return "escaping link"
        # There are no repository symlinks in this BSP. Reject chains too.
        return "symlinks disabled"
    both = path.encode() + b"\n" + data
    low = both.lower()
    if any(x in low for x in deny):
        return "private device value"
    if PRIVATE.search(both) or PUB.search(both):
        return "key material"
    if any(match[0] != b"02:00:00:00:00:01" for match in MAC.finditer(both)):
        return "MAC address"
    if any(match[1] != b"EXAMPLE_ONLY" for match in SERIAL.finditer(both)):
        return "device serial"
    # Git object IDs may contain long decimal runs. Exclude only complete
    # hash fields in the lock, after comparing all private values above.
    if path == "sources.lock":
        both = re.sub(
            rb'(?m)^\s*"(?:commit|tree|base)": "[0-9a-f]{40}",?$',
            b"",
            both,
        )
    policy_match = re.fullmatch(
        r"boards/[a-z0-9-]+/([a-z0-9-]+)/flash-policy\.toml", path
    )
    if policy_match:
        board_key = re.escape(policy_match[1].encode())
        both = re.sub(
            rb"(?m)^" + board_key + rb' = "[0-9a-f]{64}"$',
            b"",
            both,
            count=1,
        )
    if re.search(rb"(?<!\d)\d{15,20}(?!\d)", both):
        return "numeric serial"
    return None


def git(root: Path, *args: str) -> bytes:
    """Run a read-only query in the selected repository."""
    return subprocess.check_output(["git", "-C", root, *args])


def staged(root: Path) -> Iterator[tuple[str, bytes, str]]:
    """Yield changed paths and their exact staged content and Git mode."""
    changed = set(
        git(
            root,
            "diff",
            "--cached",
            "--no-renames",
            "--name-only",
            "--diff-filter=ACMRT",
            "-z",
        ).split(b"\0")
    )
    for item in git(root, "ls-files", "--stage", "-z").split(b"\0"):
        if not item:
            continue
        meta, name = item.split(b"\t", 1)
        mode, oid, stage = meta.decode().split()
        if stage != "0":
            raise RuntimeError("unmerged index")
        if name not in changed:
            continue
        yield os.fsdecode(name), blob(root, mode, oid), mode


def blob(root: Path, mode: str, oid: str) -> bytes:
    """Bound memory use before reading a staged object."""
    if mode == "160000":
        return b""
    if int(git(root, "cat-file", "-s", oid)) > MAX:
        return b"X" * (MAX + 1)
    return git(root, "cat-file", "blob", oid)


def entries(root: Path, revision: str) -> dict[str, tuple[str, str]]:
    """Index every tracked path by mode and object ID."""
    out = {}
    for item in git(root, "ls-tree", "-rz", revision).split(b"\0"):
        if item:
            meta, name = item.split(b"\t", 1)
            mode, kind, oid = meta.decode().split()
            out[os.fsdecode(name)] = (mode, oid)
    return out


def history(root: Path, name: str, deny: set[bytes], all_refs: bool = False) -> int:
    """Check the full history of this control repository."""
    tips = {git(root, "rev-parse", "HEAD").decode().strip()}
    if all_refs:
        tips.update(
            git(
                root,
                "for-each-ref",
                "--format=%(objectname)",
                "refs/heads",
                "refs/remotes",
            )
            .decode()
            .split()
        )
    # Inspect every committed blob and all commit messages, including merges.
    revisions = git(root, "rev-list", *sorted(tips)).decode().split()
    bad = 0
    checked = set()
    links = set()
    for revision in sorted(tips):
        tip = entries(root, revision)
        for path, (mode, oid) in tip.items():
            if mode in ("160000", "120000"):
                links.add((path, mode, oid))
            checked.add((path, mode, oid))
    for revision in revisions:
        message = git(root, "log", "-1", "--format=%an <%ae>%n%cn <%ce>%n%B", revision)
        if scan("commit-message", message, "100644", deny):
            print("blocked commit metadata", name, revision[:12], file=sys.stderr)
            bad += 1
        raw = git(
            root,
            "diff-tree",
            "--no-commit-id",
            "-m",
            "--root",
            "-r",
            "--no-renames",
            "--no-abbrev",
            "--raw",
            "--diff-filter=ACMRT",
            "-z",
            revision,
        ).split(b"\0")
        for meta, path in zip(raw[:-1:2], raw[1::2], strict=True):
            _, mode, _, oid, _ = meta.decode().split()
            obj = (os.fsdecode(path), mode, oid)
            checked.add(obj)
    for path, mode, oid in sorted(checked):
        reason = scan(path, blob(root, mode, oid), mode, deny)
        if reason:
            print("blocked", name, oid[:12], reason, file=sys.stderr)
            bad += 1
    print(
        f"{name}: tips={len(tips)} delta_commits={len(revisions)} "
        f"checked_blobs={len(checked)} "
        f"links={len(links)} rejected={bad}"
    )
    return bad


def main() -> int:
    """Scan either an index or the BSP history."""
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--workspace", action="store_true")
    group.add_argument("--index", action="store_true")
    parser.add_argument("--name", default="unknown")
    parser.add_argument("--all-refs", action="store_true")
    options = parser.parse_args()
    private = Path(
        os.environ.get("HISTB_PRIVATE", Path.home() / ".local/share/histb/private")
    )
    deny = blacklist(private)
    bad = 0
    if options.index:
        for path, data, mode in staged(Path.cwd()):
            reason = scan(path, data, mode, deny)
            if reason:
                print("blocked staged blob:", options.name, reason, file=sys.stderr)
                bad += 1
    else:
        bad += history(ROOT, "bsp", deny, all_refs=options.all_refs)
    return int(bad > 0)


if __name__ == "__main__":
    sys.exit(main())
