#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Shared constraints for the ARM32 trampoline and its AArch64 payloads."""

import gzip
import hashlib
import itertools
import re
import struct
import subprocess
import zlib
from pathlib import Path

from board_plan import TOP, Plan


def digest(data: bytes) -> str:
    """Hash a single component without recording its path or contents."""
    return hashlib.sha256(data).hexdigest()


def compress(raw: bytes) -> bytes:
    """Fix gzip level, timestamp and Unix OS byte across Python versions."""
    stream = gzip.compress(raw, compresslevel=9, mtime=0)
    return stream[:9] + b"\x03" + stream[10:]


def validate_memory(
    plan: Plan, blobs: dict[str, bytes], raw_size: int, rescue: bool
) -> None:
    """Check final live RAM spans separately from U-Boot's transient input buffer."""
    soc = plan.soc
    expected = {"arm64_image", "arm64_dtb", "arm64_bl31"}
    if rescue or plan.board["allow_daily_initrd"]:
        expected.add("rescue_ramfs")
    if set(blobs) != expected:
        raise ValueError("Incorrect component set")
    image = blobs["arm64_image"]
    dtb = blobs["arm64_dtb"]
    if image[56:60] != b"ARM\x64" or dtb[:4] != b"\xd0\x0d\xfe\xed":
        raise ValueError("Invalid Image or device tree magic")
    size = struct.unpack_from("<Q", image, 16)[0]
    if (
        size < len(image)
        or len(dtb) > soc["dtb_limit"]
        or struct.unpack_from(">I", dtb, 4)[0] != len(dtb)
    ):
        raise ValueError("Image or DTB size")
    if not 0 < len(blobs["arm64_bl31"]) <= soc["bl31_window"]:
        raise ValueError("BL31 window")
    if not 0 < raw_size < soc["max_raw"]:
        raise ValueError("Decompression limit")
    lengths = {
        "dtb": len(dtb),
        "image": size,
        "bl31": soc["bl31_window"],
        "entry": raw_size,
    }
    if rescue or plan.board["allow_daily_initrd"]:
        lengths["initrd"] = len(blobs["rescue_ramfs"])
    spans = []
    for key, length in lengths.items():
        start = soc[key]
        if length <= 0 or start + length > soc["reserved"]:
            raise ValueError(f"Out of bounds: {key}")
        spans.append((start, start + length, key))
    for (start, end, key), (other, limit, name) in itertools.combinations(spans, 2):
        if start < limit and other < end:
            raise ValueError(f"Overlapping memory regions: {key}, {name}")


def component_hashes(
    data: bytes, raw: bytes, blobs: dict[str, bytes], first: int
) -> dict[str, str]:
    """Expose every boundary needed to localize binary differences."""
    return {
        **{name: digest(body) for name, body in blobs.items()},
        "trampoline": digest(raw[:first]),
        "raw": digest(raw),
        "gzip": digest(data[64:]),
        "header": digest(data[:64]),
        "uimage": digest(data),
    }


def versions() -> dict[str, str]:
    """Keep numeric version strings only, excluding host paths and identities."""
    result = {"zlib": zlib.ZLIB_RUNTIME_VERSION}
    for tool in (
        "clang",
        "ld.lld",
        "llvm-objcopy",
        "gcc",
        "g++",
        "aarch64-linux-gnu-gcc",
        "aarch64-linux-gnu-ld",
        "dtc",
        "python3",
        "make",
        "tar",
        "zstd",
        "depmod",
    ):
        output = subprocess.check_output([tool, "--version"], text=True)
        pattern = r"version (\d+)" if tool == "depmod" else r"(?<!\d)\d+(?:\.\d+)+"
        match = re.search(pattern, output)
        if not match:
            raise ValueError(f"No version reported by {tool}")
        result[tool] = match[1] if tool == "depmod" else match[0]
    return result


def check_modules(plan: Plan, files: dict[str, bytes]) -> int:
    """Require a unique ABI, complete dependency index and exact modalias rows."""
    release = plan.board["release"]
    modules = {path: body for path, body in files.items() if path.endswith(".ko")}
    if not modules:
        raise ValueError("No kernel modules")
    magic = set()
    for path, body in modules.items():
        if body[:6] != b"\x7fELF\x02\x01" or body[18:20] != b"\xb7\0":
            raise ValueError(f"Wrong ELF machine: {path}")
        vm = body.partition(b"vermagic=")[2].partition(b"\0")[0]
        if not vm.startswith((release + " ").encode()) or b"/home/" in body:
            raise ValueError(f"ABI or path leak: {path}")
        magic.add(vm)
    if len(magic) != 1:
        raise ValueError("Mixed module ABIs")
    deps = {}
    for line in files["modules.dep"].decode().splitlines():
        name, sep, requires = line.partition(":")
        if not sep or name in deps or not set(requires.split()) <= modules.keys():
            raise ValueError(f"Invalid or missing dependency: {name}")
        deps[name] = requires.split()
    if deps.keys() != modules.keys():
        raise ValueError("Incomplete depmod index")
    names = {path.split("/")[-1][:-3].replace("-", "_") for path in modules}
    banned = {name.replace("-", "_") for name in plan.board["forbidden_modules"]}
    if names & banned:
        raise ValueError(f"Forbidden modules: {sorted(names & banned)}")
    for name in plan.board["required_modules"] + plan.board["rescue_modules"]:
        if name.replace("-", "_") not in names:
            raise ValueError(f"Missing module: {name}")
    aliases = set(files["modules.alias"].decode().splitlines())
    for alias in plan.board["modaliases"]:
        if "alias " + alias not in aliases or alias.split()[-1] not in names:
            raise ValueError(f"Missing modalias: {alias}")
    return len(modules)


def check_performance(plan: Plan, config: str, root: Path = TOP) -> None:
    """Check the selected board's release-only configuration requirements."""
    path = root / plan.directory / "fragments" / plan.board["release_config"]
    required = {
        line
        for line in path.read_text().splitlines()
        if line.startswith(("CONFIG_", "# CONFIG_"))
    }
    missing = required - set(config.splitlines())
    if missing:
        raise ValueError(f"Release profile mismatch: {sorted(missing)}")


ANDROID_PAGE = 16384


def wrap(plan: Plan, image: bytes) -> bytes:
    """Prepend a boot image v1 header with an embedded standalone uImage."""
    if plan.layout["outer_container"] == "uimage":
        return image
    header = bytearray(ANDROID_PAGE)
    struct.pack_into(
        "<8sII", header, 0, b"ANDROID!", len(image), plan.layout["inner_load"]
    )
    struct.pack_into("<II", header, 36, ANDROID_PAGE, 1)
    struct.pack_into("<I", header, 1644, 1648)
    # Android v1 id covers the kernel and each component length, including empty fields.
    header[576:596] = hashlib.sha1(
        image + struct.pack("<4I", len(image), 0, 0, 0), usedforsecurity=False
    ).digest()
    return bytes(header) + image + bytes(-len(image) % ANDROID_PAGE)


def unwrap(plan: Plan, data: bytes, *, padded: bool = False) -> bytes:
    """Reject wrong formats, address drift and noncanonical wrapper padding."""
    if plan.layout["outer_container"] == "uimage":
        if not data.startswith(bytes.fromhex("27051956")):
            raise ValueError("bundle format")
        return data
    if len(data) < ANDROID_PAGE + 64 or data[:8] != b"ANDROID!":
        raise ValueError("Android header")
    size = struct.unpack_from("<I", data, 8)[0]
    if not 64 < size <= len(data) - ANDROID_PAGE:
        raise ValueError("Android kernel length")
    image = data[ANDROID_PAGE : ANDROID_PAGE + size]
    canonical = wrap(plan, image)
    if not data.startswith(canonical) or (
        len(data) != len(canonical) and (not padded or any(data[len(canonical) :]))
    ):
        raise ValueError("Android header or padding")
    return image
