#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check the actual Git index, never the unstaged replacement for a blob."""

import argparse
import hashlib
import os
import posixpath
import re
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX = 512 * 1024
MAC = re.compile(rb"(?i)(?<![0-9a-f])(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}(?![0-9a-f])")
DTS_MAC = re.compile(
    rb"(?im)(?:^[+-]|(?<![\w.-]))(?:local-)?mac-address\s*=\s*"
    rb"\[\s*((?:[0-9a-f]{2}\s*){6})\]"
)
DTS_SERIAL = re.compile(rb'(?im)(?:^[+-]|(?<![\w.-]))serial-number\s*=\s*"([^"\r\n]+)"')
PRIVATE = re.compile(rb"(?i)-{5}BEGIN [^\r\n]*?PRIVATE KEY-{5}")
PUB = re.compile(
    rb"(?:ssh-(?:ed25519|rsa)|ecdsa-sha2-nistp\d+|"
    rb"sk-(?:ssh|ecdsa)-[\w.+-]+@openssh\.com)\s+[A-Za-z0-9+/]{34,}"
)
SERIAL = re.compile(
    rb"(?im)(?:^[+-]|(?<![\w.-]))(?:androidboot\.serialno|serial(?:no|#)?|sn)"
    rb'[ \t]*=[ \t]*["\x27]?([a-z0-9_-]{4,32})(?=$|[\s"\x27`,;:|)\]}<>]|\.(?:\s|$))'
)
# USB diagnostics carry longer strings than board profiles.
# Require their context so a descriptor's numeric string index stays harmless.
USB_SERIAL = re.compile(
    rb"(?im)(?:^[+-]|(?<![\w.-]))(?:S:[ \t]*SerialNumber[ \t]*=|"
    rb"usb[ \t]+\d+-\d+(?:\.\d+)*:[ \t]+SerialNumber:|"
    rb"Serial[ \t]+Number:(?![ \t]*None(?![\w.-])))"
    rb"[ \t]*([a-z0-9_.-]{1,100})(?![\w.-])"
)
UDEV_SERIAL = re.compile(
    rb"(?im)(?:^[+-]|(?<![\w.-]))ID_SERIAL(?:_SHORT)?[ \t]*=[ \t]*"
    rb'["\x27`]?([\w.+:-]+)'
)
MMC_SERIAL = re.compile(rb"(?i)\bmmc-[^/\s]{1,255}_0x([0-9a-f]{6,})(?!\w)")
PROPERTY_SERIAL = re.compile(
    rb"(?im)(?:^[+-]?[ \t]*SerialNumber|(?:^[+-]|(?<![\w.-]))ro\.(?:boot\.)?serialno)"
    rb"[ \t]*=[ \t]*([a-z0-9_-]{4,32})(?![\w-])"
)
ANDROID_SERIAL = re.compile(
    rb"(?i)\[ro\.(?:boot\.)?serialno\]:[ \t]*\[([a-z0-9_-]{4,32})\]"
)
# A prose label such as "Serial: console" is not a device identifier.
DIAG_SERIAL = re.compile(
    rb"(?m)^[+-]?[ \t]*(?i:Serial):[ \t]*"
    rb"((?=[a-zA-Z0-9_-]*[0-9])[a-zA-Z0-9_-]{4,32}|[A-Z]{4,32})[ \t]*$"
)
DENY = re.compile(
    r"(?i)(?:^|/)(?:local-only|devices|\.env|\.git)(?:/|$)|(?:^|/)authorized_keys2?$|"
    r"\.(?:img|uimage|bin|ko|tar[^/]*|zip|xz|7z|gz|bz2|deb|bundle|zst|"
    r"pem|key|pub|exe|dll|jpe?g|png|local\.conf)$"
)
BOARD_TOML = re.compile(r"boards/([a-z0-9-]+)/([a-z0-9-]+)/board\.toml")
SOC_TOML = re.compile(r"boards/([a-z0-9-]+)/([a-z0-9-]+)/soc\.toml")
FIRMWARE_PATH = re.compile(
    r"boards/([a-z0-9-]+)/([a-z0-9-]+)/firmware/([A-Za-z0-9][A-Za-z0-9._-]*\.bin)"
)
FIRMWARE_REL = re.compile(r"firmware/[A-Za-z0-9][A-Za-z0-9._-]*\.bin")
FIRMWARE_DST = re.compile(
    r"usr/lib/firmware/(?:[A-Za-z0-9][A-Za-z0-9._-]*/)*"
    r"[A-Za-z0-9][A-Za-z0-9._-]*\.bin"
)


def private_profiles() -> set[Path]:
    """Find local profiles for both the pre-commit hook and history scans."""
    vault = Path(os.getenv("HISTB_VAULT") or Path.home() / ".local/share/histb")
    folders = {vault / "private"}
    if folder := os.getenv("HISTB_PRIVATE"):
        folders.add(Path(folder))
    profiles = {path for folder in folders for path in folder.glob("*.conf")}
    if device := os.getenv("HISTB_DEVICE"):
        profiles.add(Path(device))
    return profiles


def blacklist(folder: Path | None = None) -> set[bytes]:
    """Read device identifiers for local comparisons without logging them."""
    bad = set()
    for path in folder.glob("*.conf") if folder else private_profiles():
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
                    for separator in ("", ":", "-", " "):
                        bad.add(
                            separator.join(
                                raw[i : i + 2] for i in range(0, 12, 2)
                            ).encode()
                        )
    return bad


def declared_firmware(vendor: str, soc: str, raw: bytes) -> dict[str, str]:
    """Extract SHA-256-pinned SoC firmware paths from a serialized soc.toml."""
    if len(raw) > MAX or b"\0" in raw or b"\r" in raw:
        return {}
    try:
        table = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}
    if table.get("chip") != soc:
        return {}
    allowed: dict[str, str] = {}
    aux = table.get("aux_firmware", "")
    if aux:
        digest = table.get("aux_sha256", "")
        size = table.get("aux_bytes")
        if (
            not isinstance(aux, str)
            or not FIRMWARE_REL.fullmatch(aux)
            or not isinstance(digest, str)
            or not re.fullmatch("[0-9a-f]{64}", digest)
            or type(size) is not int
            or not 0 < size <= MAX
        ):
            return {}
        allowed[f"boards/{vendor}/{soc}/{aux}"] = digest
    items = table.get("soc_firmware", [])
    if not isinstance(items, list):
        return {}
    for item in items:
        if not isinstance(item, str) or len(item.split()) != 3:
            return {}
        src_rel, dst_rel, digest = item.split()
        if (
            not FIRMWARE_REL.fullmatch(src_rel)
            or not FIRMWARE_DST.fullmatch(dst_rel)
            or not re.fullmatch("[0-9a-f]{64}", digest)
        ):
            return {}
        key = f"boards/{vendor}/{soc}/{src_rel}"
        if key in allowed and allowed[key] != digest:
            return {}
        allowed[key] = digest
    return allowed


def scan_identifiers(path: str, data: bytes, deny: set[bytes]) -> str | None:
    """Check paths and bytes for device identifiers, keys and MAC addresses."""
    both = path.encode() + b"\n" + data
    low = both.lower()
    if any(x in low for x in deny):
        return "private device value"
    if PRIVATE.search(both) or PUB.search(both):
        return "key material"
    if any(match[0] != b"02:00:00:00:00:01" for match in MAC.finditer(both)):
        return "MAC address"
    for match in DTS_MAC.finditer(low):
        raw = b"".join(match[1].split())
        if raw in deny:
            return "private device value"
        if raw not in {b"020000000001", b"000000000000"}:
            return "MAC address"
    for pattern in (
        SERIAL,
        DTS_SERIAL,
        USB_SERIAL,
        UDEV_SERIAL,
        MMC_SERIAL,
        PROPERTY_SERIAL,
        ANDROID_SERIAL,
        DIAG_SERIAL,
    ):
        # The fallback in histb-hwconfig reports a missing serial as 'unknown'.
        if any(
            m[1] not in {b"EXAMPLE_ONLY", b"unknown"} for m in pattern.finditer(both)
        ):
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
    if SOC_TOML.fullmatch(path):
        both = re.sub(
            rb'(?m)^aux_sha256 = "[0-9a-f]{64}"$',
            b"",
            both,
            count=1,
        )
        both = re.sub(
            rb'(?m)(^\s*"firmware/[A-Za-z0-9][A-Za-z0-9._-]*\.bin '
            rb"usr/lib/firmware/(?:[A-Za-z0-9][A-Za-z0-9._-]*/)*"
            rb'[A-Za-z0-9][A-Za-z0-9._-]*\.bin )[0-9a-f]{64}(")',
            rb"\1\2",
            both,
        )
    if re.fullmatch(r"boards/[a-z0-9-]+/[a-z0-9-]+/reference/SHA256SUMS\.txt", path):
        # Exempt only the digest of a valid entry. Filenames may contain serials.
        both = re.sub(
            rb"(?m)^[0-9a-f]{64}(?=  [A-Za-z0-9._/-]+$)",
            b"",
            both,
        )
    if re.search(rb"(?<!\d)\d{15,20}(?!\d)", both):
        return "numeric serial"
    return None


def scan(
    path: str,
    data: bytes,
    mode: str,
    deny: set[bytes],
    firmware: dict[str, str] | None = None,
) -> str | None:
    """Return the first rejection reason without disclosing matching data."""
    if mode == "160000":
        return "gitlink"
    if mode not in ("100644", "100755", "120000"):
        return "unsupported mode"
    if FIRMWARE_PATH.fullmatch(path):
        if mode == "120000":
            return "symlinks disabled"
        if mode != "100644":
            return "unsupported mode"
        expected = (firmware or {}).get(path)
        if expected is None:
            return "undeclared firmware"
        if len(data) > MAX:
            return "over 512 KiB"
        if reason := scan_identifiers(path, data, deny):
            return reason
        if not data or hashlib.sha256(data).hexdigest() != expected:
            return "firmware digest mismatch"
        return None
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
    return scan_identifiers(path, data, deny)


def git(root: Path, *args: str) -> bytes:
    """Run a read-only query in the selected repository."""
    return subprocess.check_output(["git", "-C", root, *args])


def index_firmware(root: Path) -> dict[str, str]:
    """Read declared SoC firmware digests directly from the Git index."""
    blobs: dict[str, tuple[str, str]] = {}
    for item in git(root, "ls-files", "--stage", "-z").split(b"\0"):
        if not item:
            continue
        meta, raw_name = item.split(b"\t", 1)
        mode, oid, stage = meta.decode().split()
        if stage != "0":
            raise RuntimeError("unmerged index")
        blobs[os.fsdecode(raw_name)] = (mode, oid)
    allowed: dict[str, str] = {}
    for path, (mode, oid) in blobs.items():
        match = SOC_TOML.fullmatch(path)
        if (
            match
            and mode == "100644"
            and f"boards/{match[1]}/{match[2]}/board.toml" not in blobs
        ):
            allowed.update(declared_firmware(match[1], match[2], blob(root, mode, oid)))
    return allowed


def staged(root: Path) -> Iterator[tuple[str, bytes, str]]:
    """Yield changed paths and their exact staged content and Git mode."""
    changed = set(
        git(
            root,
            "diff",
            "--cached",
            "--no-renames",
            "--name-only",
            "--diff-filter=ACMRTD",
            "-z",
        ).split(b"\0")
    )
    touched_socs = {
        (match[1], match[2])
        for raw_name in changed
        if raw_name
        and (
            match := (
                SOC_TOML.fullmatch(decoded := os.fsdecode(raw_name))
                or BOARD_TOML.fullmatch(decoded)
            )
        )
    }
    for item in git(root, "ls-files", "--stage", "-z").split(b"\0"):
        if not item:
            continue
        meta, name = item.split(b"\t", 1)
        mode, oid, stage = meta.decode().split()
        if stage != "0":
            raise RuntimeError("unmerged index")
        decoded = os.fsdecode(name)
        fw_match = FIRMWARE_PATH.fullmatch(decoded)
        if name not in changed and not (
            fw_match and (fw_match[1], fw_match[2]) in touched_socs
        ):
            continue
        yield decoded, blob(root, mode, oid), mode


def blob(root: Path, mode: str, oid: str) -> bytes:
    """Bound memory use before reading a staged object."""
    if mode == "160000":
        return b""
    if int(git(root, "cat-file", "-s", oid)) > MAX:
        return b"X" * (MAX + 1)
    return git(root, "cat-file", "blob", oid)


def entries(root: Path, revision: str, *paths: str) -> dict[str, tuple[str, str]]:
    """Index tracked paths by mode and object ID."""
    args = ["ls-tree", "-rz", revision]
    if paths:
        args.extend(["--", *paths])
    out = {}
    for item in git(root, *args).split(b"\0"):
        if item:
            meta, name = item.split(b"\t", 1)
            mode, _kind, oid = meta.decode().split()
            out[os.fsdecode(name)] = (mode, oid)
    return out


def history(root: Path, name: str, deny: set[bytes], all_refs: bool = False) -> int:
    """Check the full history of this control repository."""
    tips = {git(root, "rev-parse", "HEAD").decode().strip()}
    bad = 0
    checked: set[tuple[str, str, str, str | None]] = set()
    links = set()
    fw_cache: dict[tuple[str, str, str], dict[str, str]] = {}

    def tree_firmware(
        mapping: dict[str, tuple[str, str]], vendor: str, soc: str
    ) -> dict[str, str]:
        if f"boards/{vendor}/{soc}/board.toml" in mapping:
            return {}
        soc_entry = mapping.get(f"boards/{vendor}/{soc}/soc.toml")
        if not soc_entry or soc_entry[0] != "100644":
            return {}
        key = (vendor, soc, soc_entry[1])
        if key not in fw_cache:
            fw_cache[key] = declared_firmware(
                vendor, soc, blob(root, "100644", soc_entry[1])
            )
        return fw_cache[key]

    if all_refs:
        tags = set()
        refs = git(
            root, "for-each-ref", "--format=%(objectname) %(objecttype) %(refname)"
        )
        for row in refs.splitlines():
            raw_oid, raw_kind, ref = row.split(b" ", 2)
            oid, kind = raw_oid.decode(), raw_kind.decode()
            if scan("ref-name", ref.replace(b"/", b"\n"), "100644", deny):
                print("blocked ref metadata", name, oid[:12], file=sys.stderr)
                bad += 1
            # Follow nested annotations. The object header is a Git ID.
            while kind == "tag" and oid not in tags:
                tags.add(oid)
                if int(git(root, "cat-file", "-s", oid)) > MAX:
                    print("blocked tag metadata", name, oid[:12], file=sys.stderr)
                    bad += 1
                    break
                header, _, metadata = git(root, "cat-file", "tag", oid).partition(b"\n")
                if scan("tag-message", metadata, "100644", deny):
                    print("blocked tag metadata", name, oid[:12], file=sys.stderr)
                    bad += 1
                oid = header.removeprefix(b"object ").decode()
                kind = git(root, "cat-file", "-t", oid).decode().strip()
            if kind == "blob":
                checked.add(("tag-target", "100644", oid, None))
            elif kind in {"commit", "tree"}:
                tips.add(oid)
    # Inspect every committed blob and all commit messages, including merges.
    revisions = git(root, "rev-list", *sorted(tips)).decode().split()
    for revision in sorted(tips):
        tip = entries(root, revision)
        for path, (mode, oid) in tip.items():
            if mode in ("160000", "120000"):
                links.add((path, mode, oid))
            fw_match = FIRMWARE_PATH.fullmatch(path)
            expected = (
                tree_firmware(tip, fw_match[1], fw_match[2]).get(path)
                if fw_match
                else None
            )
            checked.add((path, mode, oid, expected))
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
            "--diff-filter=ACMRTD",
            "-z",
            revision,
        ).split(b"\0")
        touched_socs: set[tuple[str, str]] = set()
        for meta, raw_path in zip(raw[:-1:2], raw[1::2], strict=True):
            _, mode, _, oid, status = meta.decode().split()
            decoded = os.fsdecode(raw_path)
            if match := (
                FIRMWARE_PATH.fullmatch(decoded)
                or SOC_TOML.fullmatch(decoded)
                or BOARD_TOML.fullmatch(decoded)
            ):
                touched_socs.add((match[1], match[2]))
            if status != "D" and not FIRMWARE_PATH.fullmatch(decoded):
                checked.add((decoded, mode, oid, None))
        for vendor, soc in sorted(touched_socs):
            sub = entries(
                root,
                revision,
                f"boards/{vendor}/{soc}/board.toml",
                f"boards/{vendor}/{soc}/soc.toml",
                f"boards/{vendor}/{soc}/firmware",
            )
            fw_map = tree_firmware(sub, vendor, soc)
            for fw_path, (fw_mode, fw_oid) in sub.items():
                if FIRMWARE_PATH.fullmatch(fw_path):
                    checked.add((fw_path, fw_mode, fw_oid, fw_map.get(fw_path)))
    for path, mode, oid, expected in sorted(
        checked, key=lambda item: (item[0], item[1], item[2], item[3] or "")
    ):
        reason = scan(
            path,
            blob(root, mode, oid),
            mode,
            deny,
            {path: expected} if expected else None,
        )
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
    deny = blacklist()
    bad = 0
    if options.index:
        root = Path.cwd()
        firmware = index_firmware(root)
        for path, data, mode in staged(root):
            reason = scan(path, data, mode, deny, firmware)
            if reason:
                print("blocked staged blob:", options.name, reason, file=sys.stderr)
                bad += 1
    else:
        bad += history(ROOT, "bsp", deny, all_refs=options.all_refs)
    return int(bad > 0)


if __name__ == "__main__":
    sys.exit(main())
