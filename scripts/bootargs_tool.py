#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Offline U-Boot environment encoder and limited simple-CLI model."""

import argparse
import hashlib
import struct
import zlib
from pathlib import Path

from board_plan import MIB, Plan, current


def parts(plan: Plan) -> str:
    """Linux accepts exact byte counts and optional absolute offsets."""
    if plan.layout["partition_source"] == "native":
        return ""
    result = []
    end = 0
    for part in plan.layout["partitions"]:
        start, count = part["start_lba"], part["num_sectors"]
        size = (
            "-"
            if not count
            else str(count * 512)
            if count % 2048
            else f"{count // 2048}M"
        )
        offset = "" if start == end else f"@{start * 512}"
        result.append(f"{size}{offset}({part['name']})")
        end = start + count
    return "blkdevparts=mmcblk0:" + ",".join(result)


def bootargs(plan: Plan, rescue: bool = False) -> str:
    """Derive the chosen node without retaining a global board."""
    table = parts(plan)
    if rescue and plan.diagnostic:
        table = table.replace(")", ")ro")
    board = plan.board
    tokens = [board["ram_args"], table] if rescue else [table, board["root_args"]]
    result = " ".join(filter(None, [board["console"], *tokens]))
    if len(result.encode("ascii")) >= 2048:
        raise ValueError("Kernel command line too long")
    return result


def check(ok: object, msg: object) -> None:
    """Reject inconsistent input before it reaches the output directory."""
    if not ok:
        raise ValueError(msg)


def command(usb: bool, plan: Plan | None = None) -> str:
    """Derive U-Boot sector offsets from the board layout."""
    plan = plan or current()
    address = plan.layout["load"]
    boot = plan.layout["inner_load"]
    start = plan.partition("kernel")["start_lba"]
    size = plan.kernel_limit // 512
    if not usb:
        return f"mmc read 0 0x{address:X} {start:#x} {size:#x}; bootm 0x{boot:X}"
    header = boot - address
    clear = f"mw.l {address:#x} 0 0x10; mw.l {address + 2 * MIB:#x} 0 1"
    if header:
        clear += f"; mw.l {boot:#x} 0 0x10; mw.l {boot + 2 * MIB:#x} 0 1"
    file = plan.layout["usb_file"]
    buffer, chunk = plan.soc["usb_buffer"], plan.soc["usb_chunk"]
    cmds = ["usb start", f"mw.l {buffer:#x} 0 0x10"]
    if header:
        cmds.append(f"mw.l {buffer + header:#x} 0 0x10")
    cmds.append(clear)
    for pos in range(0, plan.usb_limit, chunk):
        offset = hex(pos) if pos else "0"
        cmds.extend(
            [
                f"fatload usb 0:1 {buffer:#x} {file} {chunk:#x} {offset}",
                f"cp.l {buffer:#x} {address + pos:#x} {chunk // 4:#x}",
            ]
        )
    cmds.extend(
        [
            f"bootm {boot:#x}",
            clear,
            f"mmc read 0 {address:#x} {start:#x} {size:#x}",
            f"bootm {boot:#x}",
        ]
    )
    result = "; ".join(cmds)
    check(len(result.encode("ascii")) < 1024, "U-Boot command too long")
    return result


def decode(data: bytes, plan: Plan | None = None) -> dict[str, str]:
    """Check both environment copies and parse unique ASCII keys."""
    plan = plan or current()
    layout = plan.layout
    check(layout["env_format"] != "none", "No U-Boot environment")
    size, copy_offset = layout["env_bytes"], layout["env_copy"]
    check(len(data) == plan.partition("env")["num_sectors"] * 512, "length")
    for offset in range(0, len(data), copy_offset):
        check(
            data[offset : offset + copy_offset] == data[:copy_offset], "unequal copies"
        )
        block = data[offset : offset + size]
        check(
            not any(data[offset + size : offset + copy_offset]),
            "nonzero reserved space",
        )
        check(zlib.crc32(block[4:]) == int.from_bytes(block[:4], "little"), "CRC32")
    raw, sep, pad = data[4:size].partition(b"\0\0")
    check(sep and not any(pad), "terminator")
    fields = {}
    for pair in raw.decode("ascii").split("\0"):
        key, separator, value = pair.partition("=")
        check(key and separator and key not in fields, "invalid or duplicate key")
        fields[key] = value
    return fields


def encode(usb: bool = False, plan: Plan | None = None) -> bytes:
    """Round-trip both CRC-protected copies."""
    plan = plan or current()
    check(plan.layout["env_format"] != "none", "No U-Boot environment")
    values = [
        f"bootdelay={plan.board['bootdelay']}",
        f"baudrate={plan.board['baudrate']}",
        "verify=" + ("y" if usb else "n"),
        "stdin=serial",
        "stdout=serial",
        "stderr=serial",
        "bootargs=" + bootargs(plan),
        "bootcmd=" + command(usb, plan),
    ]
    if usb:
        values.insert(2, f"usb_pgood_delay={plan.soc['usb_pgood_delay']}")
    body = (
        ("\0".join(values) + "\0\0")
        .encode("ascii")
        .ljust(plan.layout["env_bytes"] - 4, b"\0")
    )
    blob = (struct.pack("<I", zlib.crc32(body)) + body).ljust(
        plan.layout["env_copy"], b"\0"
    ) * (2 if plan.layout["env_format"] == "uboot-redundant" else 1)
    check(decode(blob, plan)["bootcmd"] == command(usb, plan), "round trip")

    return blob


def simulate(data: bytes, media: str, plan: Plan | None = None) -> str:
    """Only normal command returns; never model a USB hang as a successful fallback."""
    plan = plan or current()
    fields = decode(data, plan)
    address, boot = plan.layout["load"], plan.layout["inner_load"]
    buffer, chunk = plan.soc["usb_buffer"], plan.soc["usb_chunk"]
    need_buffer = {buffer, buffer + boot - address}
    need_load = {address, boot}
    cleared_buffer: set[int] = set()
    cleared_load: set[int] = set()
    image = None
    staged = None
    copied = 0
    uses_usb = "fatload " in fields["bootcmd"]
    if uses_usb:
        check(
            fields.get("usb_pgood_delay") == str(plan.soc["usb_pgood_delay"]),
            "USB delay",
        )
    for cmd in fields["bootcmd"].split("; "):
        op, *args = cmd.split()
        if op == "mw.l":
            dest = int(args[0], 16)
            if dest in need_buffer:
                cleared_buffer.add(dest)
                if cleared_buffer == need_buffer:
                    staged = None
            if dest in need_load:
                cleared_load.add(dest)
                if cleared_load == need_load:
                    image, copied = None, 0
        elif op == "usb" and media == "hang":
            return "blocked"
        elif op == "fatload":
            check(cleared_buffer == need_buffer, "USB buffer not cleared")
            if media in {"rescue", "bad-header", "bad-crc"}:
                if args[:4] == ["usb", "0:1", hex(buffer), plan.layout["usb_file"]]:
                    staged = (int(args[5], 16), int(args[4], 16))
        elif op == "cp.l":
            src, dest, words = (int(word, 16) for word in args)
            if (
                src == buffer
                and dest == address + copied
                and words * 4 == chunk
                and staged == (copied, chunk)
                and (copied > 0 or cleared_load == need_load)
            ):
                cleared_load.clear()
                copied += chunk
                if copied == plan.usb_limit:
                    image = media
        elif op == "mmc" and args[:2] == ["read", "0"] and int(args[2], 16) == address:
            if uses_usb:
                check(cleared_load == need_load, "load window not cleared")
            image = "emmc"
        elif op == "bootm" and int(args[0], 16) == boot and image:
            if image == "bad-header":
                continue
            if image == "bad-crc":
                if fields["verify"] == "y":
                    continue
                return "unchecked"
            return image
    return "failed"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    for_usb = (("bootargs-emmc.img", False), ("bootargs-usb-rescue.img", True))
    out = parser.parse_args().output
    out.mkdir(parents=True, exist_ok=True)
    for name, usb in for_usb:
        data = encode(usb)
        check(
            not (out / name).is_symlink()
            and (not (out / name).exists() or (out / name).is_file()),
            "regular files only",
        )
        (out / name).write_bytes(data)
        print(name, hashlib.sha256(data).hexdigest())
