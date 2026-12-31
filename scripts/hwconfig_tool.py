#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Device-specific input. Only ordinary files, never an actual block device."""

import argparse
import base64
import ipaddress
import os
import re
from pathlib import Path
from typing import BinaryIO

from board_plan import Plan, current
from bootargs_tool import check


def private_output(path: Path) -> BinaryIO:
    """Create a new private file without exposing data under a permissive umask."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    return os.fdopen(fd, "wb")


def profile(path: Path, plan: Plan | None = None) -> dict[str, str]:
    """Validate the external line-based device profile without evaluating it."""
    data = {}
    for line in path.read_text(encoding="utf8").splitlines():
        if not line or line.startswith("#"):
            continue
        key, sep, val = line.partition("=")
        check(sep and key not in data, "bad profile field")
        data[key] = val
    check(
        set(data)
        == {"BOARD", "HOSTNAME", "MAC", "SERIAL", "LAN_IP", "SSH_AUTHORIZED_KEYS"},
        "profile fields",
    )
    check(data["BOARD"] == (plan or current()).board["board"], "board mismatch")
    check(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,62}", data["HOSTNAME"]), "hostname")
    ipaddress.IPv4Address(data["LAN_IP"])
    check(
        re.fullmatch(r"(?:[a-fA-F0-9]{2}:){5}[a-fA-F0-9]{2}", data["MAC"]), "MAC syntax"
    )
    mac = bytes.fromhex(data["MAC"].replace(":", ""))
    check(any(mac) and not mac[0] & 1, "invalid MAC")
    check(re.fullmatch(r"[A-Za-z0-9_-]{4,32}", data["SERIAL"]), "serial syntax")
    return data


def keys(value: str) -> bytes:
    """Accept Ed25519 public keys and discard comments."""
    lines = []
    entries = (
        item for line in value.splitlines() if line.strip() for item in line.split(";")
    )
    for entry in entries:
        fields = entry.split()
        check(
            len(fields) >= 2 and fields[0] == "ssh-ed25519",
            "an Ed25519 public key is required",
        )
        decoded = base64.b64decode(fields[1], validate=True)
        check(
            len(decoded) == 51
            and decoded.startswith(b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"),
            "key encoding",
        )
        lines.append(" ".join(fields[:2]))
    check(lines, "an Ed25519 public key is required")
    return ("\n".join(lines) + "\n").encode()


def authorized_keys(
    plan: Plan, public: str | Path | None, device: str | Path | None
) -> bytes:
    """Read the complete selected rescue identity without creating a key."""
    if public:
        return keys(Path(public).read_text())
    if device:
        return keys(profile(Path(device), plan)["SSH_AUTHORIZED_KEYS"])
    raise ValueError("Missing rescue identity")


def encode(identity: dict[str, str], plan: Plan | None = None) -> bytes:
    """Encode the text and binary identity records at the selected partition offset."""
    mac = identity["MAC"].upper()
    serial = identity["SERIAL"]
    plan = plan or current()
    offset = plan.layout["identity_offset"]
    fmt = plan.layout["identity_format"]
    image = bytearray(plan.partition("identity")["num_sectors"] * 512)
    text = f"{plan.board['identity_header']}\nmac={mac}\nserial={serial}\n".encode()
    if fmt == "histb-v1":
        image[offset : offset + len(text)] = text
    image[offset + 160 : offset + 166] = bytes.fromhex(mac.replace(":", ""))
    image[offset + 168 : offset + 168 + len(serial)] = serial.encode()
    return bytes(image)


def matches(raw: bytes, identity: dict[str, str], plan: Plan | None = None) -> bool:
    """Verify an encoded identity partition image against a device profile."""
    return raw == encode(identity, plan)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("conf", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--compare", type=Path)
    mode.add_argument("--output", type=Path)
    options = parser.parse_args()
    selected = current()
    parsed = profile(options.conf, selected)
    if options.compare:
        check(
            options.compare.is_file()
            and matches(options.compare.read_bytes(), parsed, selected),
            "hwconfig differs",
        )
        print("hwconfig: verified identity match")
    else:
        result = encode(parsed, selected)
        with private_output(options.output) as f:
            f.write(result)
