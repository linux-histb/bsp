#!/usr/bin/python3 -I
# SPDX-License-Identifier: GPL-2.0-only
"""Push one regular file to a bonded, trusted Bluetooth peer."""

import argparse
import os
import re
import socket
import stat
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import BinaryIO


def query(*args: str) -> str:
    """Read local BlueZ state without exposing discovery results."""
    return subprocess.check_output(
        args,
        env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"},
        stdin=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=15,
    ).decode(errors="replace")


def select_peer(address: str | None) -> str:
    """Never guess the intended destination among several trusted peers."""
    paired = query("bluetoothctl", "devices", "Paired")
    matches = []
    for mac in re.findall(r"^Device ((?:[0-9A-F]{2}:){5}[0-9A-F]{2}) ", paired, re.M):
        if address and address.upper() != mac:
            continue
        path = "/org/bluez/hci0/dev_" + mac.replace(":", "_")
        if all(
            query(
                "busctl", "get-property", "org.bluez", path, "org.bluez.Device1", prop
            ).strip()
            == "b true"
            for prop in ("Paired", "Bonded", "Trusted")
        ):
            matches.append(mac)
    if len(matches) != 1:
        raise ValueError("Specify one paired and trusted device with --to ADDRESS")
    return matches[0]


def packet(opcode: int, body: bytes) -> bytes:
    """Encode an OBEX packet or a variable-length header."""
    return struct.pack(">BH", opcode, len(body) + 3) + body


def exchange(sock: socket.socket, code: int, data: bytes, expect: int = 0xA0) -> bytes:
    """Wait for the corresponding OBEX reply."""
    sock.sendall(packet(code, data))

    def read_exact(count: int) -> bytes:
        buf = bytearray()
        while len(buf) < count:
            part = sock.recv(count - len(buf))
            if not part:
                raise OSError("OBEX peer closed the connection")
            buf.extend(part)
        return bytes(buf)

    status, length = struct.unpack(">BH", read_exact(3))
    if status != expect or not 3 <= length <= 8192:
        raise ValueError(f"Unexpected OBEX response {status:#x}, size {length}")
    return read_exact(length - 3)


def send(sock: socket.socket, file: BinaryIO, name: str) -> None:
    """Stream a bounded file, requiring a success response on final PUT."""
    info = os.fstat(file.fileno())
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 0xFFFFFFFF:
        raise ValueError("Choose a nonempty regular file smaller than 4 GiB")
    reply = exchange(sock, 0x80, b"\x10\x00\x20\x00")
    if len(reply) < 4:
        raise ValueError("Truncated CONNECT reply")
    mtu = min(8192, int.from_bytes(reply[2:4], "big"))
    cid = reply[4:9] if reply[4:5] == b"\xcb" else b""
    headers = packet(1, (name + "\0").encode("utf-16-be"))
    headers += struct.pack(">BI", 0xC3, info.st_size)
    if mtu < 255 or 3 + len(cid) + len(headers) > mtu:
        raise ValueError("Peer MTU too small for filename")
    start = time.monotonic()
    exchange(sock, 2, cid + headers, 0x90)
    left = info.st_size
    while left:
        chunk = file.read(min(left, mtu - 6 - len(cid)))
        if not chunk:
            raise OSError("File changed during transfer")
        left -= len(chunk)
        body = cid + packet(0x48 if left else 0x49, chunk)
        exchange(sock, 2 if left else 0x82, body, 0x90 if left else 0xA0)
    elapsed = time.monotonic() - start
    rate = info.st_size / 1024 / elapsed
    print(f"Sent {info.st_size} bytes in {elapsed:.4f} s ({rate:.2f} KiB/s)")
    exchange(sock, 0x81, cid)


def main() -> None:
    """Resolve OPP by SDP and require Bluetooth medium security or stronger."""
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("file", type=Path)
    cli.add_argument("--to", metavar="ADDRESS")
    args = cli.parse_args()
    address = select_peer(args.to)
    record = query("sdptool", "search", "--bdaddr", address, "OPUSH")
    ports = re.findall(r"^\s*Channel:\s*(\d+)\s*$", record, re.M)
    if len(ports) != 1 or not 1 <= int(ports[0]) <= 30:
        raise ValueError("Open Receive files on the peer and retry")
    with (
        args.file.open("rb") as f,
        socket.socket(
            socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM
        ) as sock,
    ):
        sock.settimeout(30)
        # Linux SOL_BLUETOOTH, BT_SECURITY, BT_SECURITY_MEDIUM.
        sock.setsockopt(274, 4, bytes([2, 0]))
        sock.connect((address, int(ports[0])))
        if sock.getsockopt(274, 4, 2)[0] < 2:
            raise OSError("Bluetooth authentication required")
        send(sock, f, args.file.name)


if __name__ == "__main__":
    try:
        main()
    except subprocess.SubprocessError:
        sys.exit("Check the paired device and its Object Push service")
    except (OSError, ValueError) as error:
        sys.exit(str(error))
