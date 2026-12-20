#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Prepare a new task directory on the host. Never open a block device."""

import argparse
import re
import shutil
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

from board_plan import MIB, Plan, current
from bootargs_tool import bootargs, check
from image_contract import unwrap
from sources import sha


def check_daily(payload: bytes, plan: Plan | None = None) -> str:
    """Check the uImage name and read the packaged board tree with fdtget."""
    plan = plan or current()
    check(64 < len(payload) <= plan.kernel_limit, "kernel size")
    payload = unwrap(plan, payload, padded=True)
    field = payload[32:64]
    name = field.rstrip(b"\0").decode("ascii")
    suffix = plan.board["release"].partition("-")[2]
    check(
        len(name) < 32
        and re.fullmatch(r"Linux-[0-9][A-Za-z0-9._+-]*-" + re.escape(suffix), name),
        "daily image name",
    )
    size = struct.unpack_from(">I", payload, 12)[0]
    decoder = zlib.decompressobj(31)
    try:
        raw = decoder.decompress(payload[64 : 64 + size], plan.soc["max_raw"] + 1)
    except zlib.error as exc:
        raise ValueError("invalid gzip") from exc
    check(
        decoder.eof and not decoder.unused_data and len(raw) <= plan.soc["max_raw"],
        "gzip size or trailing data",
    )
    with tempfile.TemporaryDirectory() as tmp:
        dtb = Path(tmp) / "board.dtb"
        for match in re.finditer(b"\xd0\x0d\xfe\xed", raw):
            start = match.start()
            length = int.from_bytes(raw[start + 4 : start + 8], "big")
            if not 40 <= length <= plan.soc["dtb_limit"] or start + length > len(raw):
                continue
            dtb.write_bytes(raw[start : start + length])
            root = subprocess.run(
                ["fdtget", "-t", "s", dtb, "/", "compatible"], capture_output=True
            )
            if root.returncode:
                continue
            check(
                root.stdout.decode().split() == plan.board["compatible"],
                "board compatible",
            )
            props = subprocess.check_output(["fdtget", "-p", dtb, "/chosen"])
            initrd = plan.board["allow_daily_initrd"]
            names = {k for k in props.split() if k.startswith(b"linux,initrd-")}
            check(
                names
                == ({b"linux,initrd-start", b"linux,initrd-end"} if initrd else set()),
                "initramfs",
            )
            if initrd:
                start, end = [
                    subprocess.check_output(
                        ["fdtget", "-t", "u", dtb, "/chosen", "linux,initrd-" + k]
                    ).split()
                    for k in ("start", "end")
                ]
                check(
                    start == [b"0", str(plan.soc["initrd"]).encode()]
                    and len(end) == 2
                    and end[0] == b"0"
                    and plan.soc["initrd"] < int(end[1]) < plan.soc["entry"],
                    "initramfs window",
                )
            tag = subprocess.check_output(
                ["fdtget", "-t", "s", "-d", "", dtb, "/chosen", "histb,board"]
            )
            check(tag.decode().strip() == plan.board["board"], "board ID")
            args = subprocess.check_output(
                ["fdtget", "-t", "s", dtb, "/chosen", "bootargs"]
            )
            check(
                args.decode().strip() == bootargs(plan),
                "daily bootargs",
            )
            return name[6:]
    raise ValueError("missing board DTB")


def check_rootfs(source: Path, plan: Plan | None = None) -> None:
    """Match the ext4 volume geometry checked by the RAM guard."""
    plan = plan or current()
    check(source.is_file() and not source.is_symlink(), "ordinary image only")
    length = source.stat().st_size
    check(
        4 * MIB <= length <= plan.root_limit and not length % 4096,
        "rootfs size (max 1 GiB staging)",
    )
    with source.open("rb") as stream:
        stream.seek(1024)
        sb = stream.read(1024)
    check(
        len(sb) == 1024
        and sb[56:58] == bytes.fromhex("53ef")
        and sb[120:136].split(bytes(1))[0] == plan.layout["root_label"].encode(),
        "rootfs label",
    )
    blocks = struct.unpack_from("<I", sb, 4)[0]
    shift = struct.unpack_from("<I", sb, 24)[0]
    high = struct.unpack_from("<I", sb, 336)[0]
    check(
        not high and shift <= 2 and blocks << (10 + shift) == length,
        "ext4 length mismatch",
    )


def make(
    folder: Path,
    task: str,
    images: dict[str, Path],
    signal: str = "FLASH_PLAN",
    *,
    plan: Plan | None = None,
) -> None:
    """Stage a bounded update in a new directory and bind the trigger last."""
    plan = plan or current()
    check(plan.flash_enabled, "Flashing not authorized for this board")
    check(re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", task), "task id")
    check(set(images) in ({"kernel"}, {"rootfs"}, {"kernel", "rootfs"}), "targets")
    check(signal in ("FORCE_FLASH", "FLASH_PLAN"), "signal")
    folder.mkdir(parents=True, exist_ok=False)
    sums = ""
    sizes = {"kernel": 0, "rootfs": 0}
    for tag in sizes:
        if tag not in images:
            continue
        source = images[tag]
        check(source.is_file() and not source.is_symlink(), "ordinary images only")
        destination = folder / (tag + ".img")
        length = source.stat().st_size
        if tag == "kernel":
            limit = plan.kernel_limit
            check(64 < length <= limit, "kernel size")
            image = source.read_bytes()
            payload = unwrap(plan, image, padded=True)
            check(len(payload) > 64, "kernel size")
            (
                magic,
                header_crc,
                _,
                size,
                load,
                entry,
                data_crc,
                osid,
                arch,
                kind,
                comp,
            ) = struct.unpack_from(">7I4B", payload)
            check(
                (magic, load, entry, osid, arch, kind, comp)
                == (0x27051956, plan.soc["entry"], plan.soc["entry"], 17, 2, 1, 1),
                "bundle format",
            )
            check(
                zlib.crc32(payload[:4] + bytes(4) + payload[8:64]) == header_crc
                and size <= len(payload) - 64
                and zlib.crc32(payload[64 : 64 + size]) == data_crc
                and not any(payload[64 + size :]),
                "uImage CRC/tail",
            )
            check_daily(image, plan)
            destination.write_bytes(image.ljust(limit, b"\0"))
        else:
            check_rootfs(source, plan)
            shutil.copyfile(source, destination)
        sizes[tag] = destination.stat().st_size
        sums += f"{sha(destination)}  {tag}.img\n"
    (folder / "SHA256SUMS").write_bytes(sums.encode())
    manifest = (
        f"board={plan.board['board']}\nlayout={plan.layout['kind']}\n"
        f"policy={plan.policy_digest}\ntask_id={task}\n"
        f"targets={','.join(t for t in sizes if sizes[t])}\n"
        f"kernel_bytes={sizes['kernel']}\nrootfs_bytes={sizes['rootfs']}\n"
        f"sums_sha256={sha(folder / 'SHA256SUMS')}\n"
    )
    (folder / "FLASH_MANIFEST").write_bytes(manifest.encode())
    token = f"task_id={task}\nmanifest_sha256={sha(folder / 'FLASH_MANIFEST')}\n"
    (folder / signal).write_bytes(token.encode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_directory", type=Path)
    parser.add_argument("--id", required=True)
    parser.add_argument("--kernel", type=Path)
    parser.add_argument("--rootfs", type=Path)
    parser.add_argument(
        "--force-file",
        action="store_true",
        help="create a ONE-SHOT unattended flash trigger",
    )
    args = parser.parse_args()
    make(
        args.new_directory,
        args.id,
        {
            length: getattr(args, length)
            for length in ("kernel", "rootfs")
            if getattr(args, length)
        },
        "FORCE_FLASH" if args.force_file else "FLASH_PLAN",
    )
