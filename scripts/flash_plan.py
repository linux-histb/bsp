#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Prepare a new task directory on the host. Never open a block device."""

import argparse
import os
import re
import shutil
import stat
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

from board_plan import MIB, Plan, current
from bootargs_tool import bootargs, check
from hwconfig_tool import private_output
from image_contract import unwrap
from layout_header import shell_layout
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


def inspect_ext4(image: Path, query: str) -> bytes:
    """Read ext4 without mounting it. A missing path can still return status zero."""
    return subprocess.check_output(
        ["debugfs", "-R", query, image],
        stderr=subprocess.PIPE,
        env={**os.environ, "LC_ALL": "C"},
    )


def init_entry(root: Path, name: Path) -> tuple[int, str]:
    """Read one path component without following the final link."""
    if root.is_dir():
        path = root / name
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError as exc:
            raise ValueError("missing /sbin/init or link target") from exc
        return mode, os.readlink(path) if stat.S_ISLNK(mode) else ""

    check(not re.search(r'["\r\n]', str(name)), "invalid /sbin/init path")
    info = inspect_ext4(root, f'stat "/{name}"')
    meta = re.search(rb"Type: (\w+)\s+Mode:\s+([0-7]+)", info)
    check(meta, "missing /sbin/init or link target")
    if meta[1] == b"symlink":
        fast = re.search(rb'(?m)^Fast link dest: "(.*)"$', info)
        target = fast[1] if fast else inspect_ext4(root, f'cat "/{name}"')
        return stat.S_IFLNK, os.fsdecode(target)
    kind = {b"directory": stat.S_IFDIR, b"regular": stat.S_IFREG}.get(meta[1], 0)
    return kind | int(meta[2], 8), ""


def check_init(root: Path) -> None:
    """Resolve /sbin/init inside a staged tree or image, never the host root."""
    parent = Path()
    pending = ["sbin", "init"]
    links = 0
    while pending:
        part = pending.pop(0)
        if part in ("", "."):
            continue
        if part == "..":
            parent = parent.parent
            continue
        entry = parent / part
        mode, target = init_entry(root, entry)
        if stat.S_ISLNK(mode):
            links += 1
            check(target and links <= 40, "invalid /sbin/init symlink chain")
            if target.startswith("/"):
                parent = Path()
            pending[:0] = target.split("/")
        elif pending:
            check(stat.S_ISDIR(mode), "invalid /sbin/init directory")
            parent = entry
        elif stat.S_ISREG(mode) and mode & 0o111:
            return
    raise ValueError("/sbin/init must be an executable regular file")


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
    check_init(source)


def module_releases(rootfs: Path) -> list[str]:
    """List releases with a nonempty index that can fit the uImage name."""
    directory = "/lib/modules"
    rows = inspect_ext4(rootfs, "ls -p " + directory)
    if not rows:
        directory = "/usr/lib/modules"
        rows = inspect_ext4(rootfs, "ls -p " + directory)
    releases = []
    for row in rows.splitlines():
        # debugfs ls -p prints /inode/mode/uid/gid/name/size/.
        fields = row.split(b"/")
        if len(fields) < 7 or not fields[2].startswith(b"04"):
            continue
        if not re.fullmatch(rb"[0-9][A-Za-z0-9._+-]{0,24}", fields[5]):
            continue
        release = fields[5].decode()
        info = inspect_ext4(rootfs, f"stat {directory}/{release}/modules.dep")
        if b"Type: regular" in info and re.search(rb"\bSize:\s*[1-9]\d*\b", info):
            releases.append(release)
    return sorted(releases)


def root_metadata(rootfs: Path, release: str | None, plan: Plan) -> bytes:
    """Check the paired kernel now or bind module releases for the RAM guard."""
    releases = module_releases(rootfs)
    if release is None:
        check(releases, "rootfs lacks a nonempty modules.dep")
        metadata = f"ROOTFS_KRELS={','.join(releases)}\n".encode()
        check(len(metadata) < 4096, "too many module releases")
        return metadata
    check(release in releases, f"rootfs lacks nonempty modules.dep for {release}")
    if plan.board["allow_daily_initrd"]:
        check(
            inspect_ext4(rootfs, "cat /etc/histb-layout")
            == shell_layout(plan).encode(),
            "rootfs /etc/histb-layout differs from the daily initramfs layout",
        )
    return b""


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
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    try:
        folder.chmod(0o700)
        stage_job(folder, task, images, signal, plan)
    except BaseException:
        shutil.rmtree(folder)
        raise


def stage_job(
    folder: Path, task: str, images: dict[str, Path], signal: str, plan: Plan
) -> None:
    """Check the private staged bytes and publish the trigger last."""

    def write(name: str, data: bytes) -> None:
        with private_output(folder / name) as out:
            out.write(data)

    sums = ""
    metadata = b""
    release = None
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
            release = check_daily(image, plan)
            write(destination.name, image.ljust(limit, b"\0"))
        else:
            check(
                4 * MIB <= length <= plan.root_limit and not length % 4096,
                "rootfs size",
            )
            with source.open("rb") as src, private_output(destination) as out:
                shutil.copyfileobj(src, out)
            check_rootfs(destination, plan)
            metadata = root_metadata(destination, release, plan)
        sizes[tag] = destination.stat().st_size
        sums += f"{sha(destination)}  {tag}.img\n"
    if metadata:
        write("job.env", metadata)
        sums += f"{sha(folder / 'job.env')}  job.env\n"
    write("SHA256SUMS", sums.encode())
    manifest = (
        f"board={plan.board['board']}\nlayout={plan.layout['kind']}\n"
        f"policy={plan.policy_digest}\ntask_id={task}\n"
        f"targets={','.join(t for t in sizes if sizes[t])}\n"
        f"kernel_bytes={sizes['kernel']}\nrootfs_bytes={sizes['rootfs']}\n"
        f"sums_sha256={sha(folder / 'SHA256SUMS')}\n"
    )
    write("FLASH_MANIFEST", manifest.encode())
    token = f"task_id={task}\nmanifest_sha256={sha(folder / 'FLASH_MANIFEST')}\n"
    write(signal, token.encode())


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
