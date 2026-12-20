# SPDX-License-Identifier: GPL-2.0-only
"""Check the UART config gate and the headless OBEX sender offline."""

import hashlib
import io
import socket
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from rootfs import prepare_bluetooth as bt
from rootfs.opp import histb_push as opp


class Bluetooth(unittest.TestCase):
    """Test synthetic inputs without firmware, radio addresses or hardware."""

    def test_uart_config(self) -> None:
        """Only the hardware flow bit may change."""
        raw = struct.pack("<IHHBI", 0x8723AB55, 19, 12, 16, 0x04928002)
        raw += bytes(8) + bytes([0x5F, 0, 0, 0])
        expected = raw[:21] + b"\x5b" + raw[22:]
        self.assertEqual(bt.configure(raw), expected)
        for wrong in (raw[:-1], raw[1:] + b"\0", raw + b"\0"):
            with self.assertRaises(ValueError):
                bt.configure(wrong)

    def test_unexpected_config(self) -> None:
        """Unknown vendor inputs must remain untouched."""
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp) / "usr/lib/firmware/rtl_bt"
            fw.mkdir(parents=True)
            (fw / "rtl8761b_fw.bin").write_bytes(b"fixture")
            cfg = fw / "rtl8761b_config.bin"
            cfg.write_bytes(b"unknown")
            with patch.object(bt, "FIRMWARE", hashlib.sha256(b"fixture").hexdigest()):
                with self.assertRaisesRegex(ValueError, "20250410"):
                    bt.prepare(Path(tmp))
            self.assertEqual(cfg.read_bytes(), b"unknown")

    def test_push(self) -> None:
        """Obey the peer MTU and echo the connection ID on each request."""
        cid = b"\xcb\x00\x00\x00\x01"
        with tempfile.TemporaryFile() as f:
            f.write(b"x" * 245)
            f.seek(0)
            with patch.object(opp, "exchange") as call:
                call.side_effect = [b"\x10\0\0\xff" + cid, b"", b"", b"", b""]
                with patch("sys.stdout", new=io.StringIO()):
                    opp.send(Mock(), f, "sample.txt")
                calls = call.call_args_list
                self.assertEqual([c.args[1] for c in calls], [128, 2, 2, 130, 129])
                for call_args in calls[1:]:
                    data = call_args.args[2]
                    self.assertTrue(data.startswith(cid))
                    self.assertLessEqual(len(data) + 3, 255)

    def test_refused(self) -> None:
        """A rejection or a truncated reply cannot be a successful transfer."""
        local, remote = socket.socketpair()
        with local, remote:
            remote.sendall(opp.packet(0xC3, b""))
            with self.assertRaises(ValueError):
                opp.exchange(local, 2, b"", 0x90)
            remote.shutdown(socket.SHUT_WR)
            with self.assertRaises(OSError):
                opp.exchange(local, 2, b"", 0x90)

    def test_no_trust(self) -> None:
        """Stop before SDP on an untrusted or absent destination."""
        with patch.object(opp, "query", return_value=""):
            with self.assertRaises(ValueError):
                opp.select_peer(None)
