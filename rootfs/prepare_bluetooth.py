#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Derive the HiSTB three-wire config locally from verified Debian inputs."""

import hashlib
import os
import struct
import sys
import tempfile
from pathlib import Path

SOURCE = "6ddeb15f23588053e00cb08d25588bd7cf98d60fa93d9478efcef4ae8064a7ac"
TARGET = "250b4283720229c5f2aac31f57f12dabbd54ad512a22e7eb15c13266aa11d30c"
FIRMWARE = "4c50dac2714bad1a75944d1b770304fa3fbf84cd898942489c7eb2ef497ad53b"


def configure(blob: bytes) -> bytes:
    """Only change TLV 0x000c data[12] bit 2 on this exact UART layout."""
    if len(blob) != 25 or struct.unpack_from("<IHHBI", blob) != (
        0x8723AB55,
        19,
        12,
        16,
        0x04928002,
    ):
        raise ValueError("Unexpected Realtek UART config")
    result = bytearray(blob)
    result[21] &= ~4
    return bytes(result)


def prepare(root: Path) -> None:
    """Check both inputs and replace the config atomically in a staged root."""
    folder = root / "usr/lib/firmware/rtl_bt"
    fw = folder / "rtl8761b_fw.bin"
    cfg = folder / "rtl8761b_config.bin"
    if (
        cfg.is_symlink()
        or fw.is_symlink()
        or not folder.resolve().is_relative_to(root.resolve())
    ):
        raise ValueError("Refusing linked firmware paths")
    if hashlib.sha256(fw.read_bytes()).hexdigest() != FIRMWARE:
        raise ValueError("Unexpected RTL8761B firmware")
    blob = cfg.read_bytes()
    digest = hashlib.sha256(blob).hexdigest()
    if digest == TARGET:
        return
    if digest != SOURCE:
        raise ValueError("Expected the Debian 20250410-2 UART config")
    data = configure(blob)
    if hashlib.sha256(data).hexdigest() != TARGET:
        raise ValueError("Unexpected derived config")
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        path = Path(tmp) / cfg.name
        path.write_bytes(data)
        path.chmod(0o644)
        os.replace(path, cfg)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: prepare_bluetooth.py STAGED_ROOT")
    prepare(Path(sys.argv[1]))
    print(f"{TARGET}  usr/lib/firmware/rtl_bt/rtl8761b_config.bin")
