#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Inspect or drive a Linux HDMI CEC adapter without external packages."""

import argparse
import errno
import fcntl
import os
import struct
import sys

# Linux UAPI linux/cec.h, asm-generic ioctl layout (arm64 and x86-64).
CAPS = struct.Struct("=32s32sIII")
OSD_NAME_SIZE = 15
LOG = struct.Struct(f"=4sHBBII{OSD_NAME_SIZE}s4s4s4s48sx")
MSG = struct.Struct("=QQIIII16s7Bx")
MODE = struct.Struct("=I")
PHYS = struct.Struct("=H")
ALLOW_RC = 2
PLAYBACK = 3
UNREGISTERED = 15
INVALID_PA = 0xFFFF
TX_FLAGS = (
    "OK",
    "ARB_LOST",
    "NACK",
    "LOW_DRIVE",
    "ERROR",
    "MAX_RETRIES",
    "ABORTED",
    "TIMEOUT",
)


def request(direction: int, number: int, layout: struct.Struct) -> int:
    """Encode an ioctl using the size of its exact wire structure."""
    return direction << 30 | layout.size << 16 | ord("a") << 8 | number


CEC_ADAP_G_CAPS = request(3, 0, CAPS)
CEC_ADAP_G_PHYS_ADDR = request(2, 1, PHYS)
CEC_ADAP_G_LOG_ADDRS = request(2, 3, LOG)
CEC_ADAP_S_LOG_ADDRS = request(3, 4, LOG)
CEC_TRANSMIT = request(3, 5, MSG)
CEC_RECEIVE = request(3, 6, MSG)
CEC_G_MODE = request(2, 8, MODE)
CEC_S_MODE = request(1, 9, MODE)


def call(fd: int, command: int, data: bytes = b"") -> bytes:
    """Pass an initialized, mutable buffer and return the kernel response."""
    size = command >> 16 & 0x3FFF
    if data and len(data) != size:
        raise ValueError("ioctl size mismatch")
    buf = bytearray(data or bytes(size))
    fcntl.ioctl(fd, command, buf, True)
    return bytes(buf)


def playback() -> bytes:
    """Ask Linux to claim one CEC 1.4 playback address and forward keys."""
    return LOG.pack(
        bytes(4),
        0,
        5,
        1,
        0xFFFFFFFF,
        ALLOW_RC,
        b"HiSTB",
        b"\x04",
        bytes([PLAYBACK]),
        b"\x10",
        bytes(48),
    )


def status(fd: int) -> None:
    """Report current addressing and capabilities without transmitting."""
    driver, name, slots, caps, version = CAPS.unpack(call(fd, CEC_ADAP_G_CAPS))
    (pa,) = PHYS.unpack(call(fd, CEC_ADAP_G_PHYS_ADDR))
    (mode,) = MODE.unpack(call(fd, CEC_G_MODE))
    _, mask, _, count, _, flags, *_ = LOG.unpack(call(fd, CEC_ADAP_G_LOG_ADDRS))
    physical = "invalid" if pa == INVALID_PA else ".".join(f"{pa:04x}")
    print(
        "driver",
        driver.rstrip(b"\0").decode(errors="replace"),
        "adapter",
        name.rstrip(b"\0").decode(errors="replace"),
    )
    print(f"version={version:#x} caps={caps:#x} slots={slots} mode={mode:#x}")
    print(f"physical={physical} requested={count} mask={mask:#06x}")
    print(
        f"RC={bool(caps & 16)} pass-through={bool(flags & ALLOW_RC)} "
        f"needs-HPD={bool(caps & 64)} connector-info={bool(caps & 256)}"
    )


def configure(fd: int) -> None:
    """Keep an existing compatible setup and never replace someone else's."""
    caps = CAPS.unpack(call(fd, CEC_ADAP_G_CAPS))[3]
    if caps & 0x16 != 0x16:
        raise ValueError("adapter lacks CEC transmit, addressing or RC support")
    log = LOG.unpack(call(fd, CEC_ADAP_G_LOG_ADDRS))
    if not log[3]:
        log = LOG.unpack(call(fd, CEC_ADAP_S_LOG_ADDRS, playback()))
    elif log[8][0] != PLAYBACK or not log[5] & ALLOW_RC:
        raise ValueError("adapter already configured differently, check status")
    status(fd)
    if not log[1]:
        if PHYS.unpack(call(fd, CEC_ADAP_G_PHYS_ADDR))[0] == INVALID_PA:
            print("Waiting for valid EDID. The kernel will claim the address.")
        else:
            raise ValueError("no playback address claimed")


def transmit(fd: int, action: str, frame: str) -> None:
    """Send a frame and distinguish bus failure from successful ioctl return."""
    log = LOG.unpack(call(fd, CEC_ADAP_G_LOG_ADDRS))
    if not log[3]:
        raise ValueError("run configure first")
    src = log[0][0] if log[1] else UNREGISTERED
    if action == "send":
        data = bytes.fromhex(frame.replace(":", " "))
    elif action == "active":
        (pa,) = PHYS.unpack(call(fd, CEC_ADAP_G_PHYS_ADDR))
        if pa == INVALID_PA or src == UNREGISTERED:
            raise ValueError("active source needs valid physical and logical addresses")
        data = bytes([src << 4 | 15, 0x82]) + pa.to_bytes(2, "big")
    else:
        data = (
            bytes([src << 4])
            + {"wake": b"\x04", "standby": b"\x36", "poll": b""}[action]
        )
    if not 1 <= len(data) <= 16:
        raise ValueError("supply a header and at most 15 more bytes")
    buf = MSG.pack(0, 0, len(data), 0, 0, 0, data, 0, 0, 0, 0, 0, 0, 0)
    result = MSG.unpack(call(fd, CEC_TRANSMIT, buf))
    flags = result[9]
    print("TX", data.hex(":"), *(s for i, s in enumerate(TX_FLAGS) if flags & 1 << i))
    if not flags & 1:
        raise ValueError(f"transmit failed ({flags:#x})")


def receive(fd: int, timeout: int) -> None:
    """Wait for one received frame in non-exclusive follower mode."""
    old = call(fd, CEC_G_MODE)
    call(fd, CEC_S_MODE, MODE.pack(0x11))
    try:
        buf = MSG.pack(0, 0, 0, timeout, 0, 0, b"", 0, 0, 0, 0, 0, 0, 0)
        msg = MSG.unpack(call(fd, CEC_RECEIVE, buf))
        if not msg[8] & 1 or not 1 <= msg[2] <= 16:
            raise ValueError(f"invalid receive status {msg[8]:#x}")
        print("RX", msg[6][: msg[2]].hex(":"))
    finally:
        call(fd, CEC_S_MODE, old)


def main() -> int:
    """Run one explicit action, defaulting to inspection only."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="/dev/cec0")
    parser.add_argument("--timeout", type=int, default=10000, help="RX wait in ms")
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=(
            "status",
            "configure",
            "clear",
            "receive",
            "poll",
            "wake",
            "standby",
            "active",
            "send",
        ),
    )
    parser.add_argument("frame", nargs="?", help="send only, e.g. 40:8f")
    args = parser.parse_args()
    if (args.action == "send") != (args.frame is not None):
        parser.error("only send takes a required frame")
    if not 1 <= args.timeout <= 600000:
        parser.error("use a timeout of 1 to 600000 ms")
    try:
        fd = os.open(args.device, os.O_RDWR | os.O_CLOEXEC)
        try:
            if args.action == "status":
                status(fd)
            elif args.action == "configure":
                configure(fd)
            elif args.action == "clear":
                call(fd, CEC_ADAP_S_LOG_ADDRS, bytes(LOG.size))
                status(fd)
            elif args.action == "receive":
                receive(fd, args.timeout)
            else:
                transmit(fd, args.action, args.frame or "")
        finally:
            os.close(fd)
    except (OSError, ValueError) as exc:
        if isinstance(exc, OSError) and exc.errno == errno.ETIMEDOUT:
            print("CEC timeout", file=sys.stderr)
        else:
            print(f"CEC error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
