# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the guide and remote without a display, network or channel list."""

import importlib.util
import os
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "boards/goke/gk6323v100c/tools/tv/tv.py"
spec = importlib.util.spec_from_file_location("live_tv", SOURCE)
assert spec and spec.loader
tv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tv)


class RemoteControl(unittest.TestCase):
    """Use the actual Linux remote key codes and a mock media pipeline."""

    def setUp(self) -> None:
        """Supply an in-memory program guide."""
        self.overlay = Mock(h=2160, refresh=60)
        self.factory = Mock(side_effect=self.new_player)
        data = {
            i: {"name": str(i), "codec": "h265" if i == 1 else "h264"}
            for i in (1, 5, 10, 13, 18, 20, 21, 52)
        }
        self.receiver = tv.Television(self.overlay, data, self.factory)
        self.receiver.tune(13)

    @staticmethod
    def new_player(screen: Mock, channel: dict, level: int, hardware: bool) -> Mock:
        """Return a player with independent counters and playback status."""
        player = Mock(hardware=hardware, rendered=0)
        player.healthy.return_value = True
        player.description.return_value = "1920×1080  25 fps"
        return player

    def test_menu(self) -> None:
        """Group changes only take effect after confirmation."""
        ctl = self.receiver
        for code in (28, tv.RIGHT, tv.DOWN):
            ctl.key(code)
        self.assertEqual(ctl.playing, 13)
        self.assertEqual(self.factory.call_count, 1)
        old = ctl.player
        ctl.key(352)
        old.close.assert_called_once()
        self.assertEqual(ctl.playing, 21)
        ctl.key(158)
        self.assertEqual(ctl.playing, 13)
        ctl.key(28)
        ctl.key(14)
        self.assertIsNone(ctl.group)

    def test_numbers_and_wrap(self) -> None:
        """Check timeout, confirmation, two-digit input, gaps and both key sets."""
        ctl = self.receiver
        with patch.object(tv.time, "monotonic", side_effect=[0, 2, 2]):
            ctl.key(2)
            ctl.tick()
        self.assertEqual(ctl.playing, 1)
        ctl.key(tv.DOWN)
        self.assertEqual(ctl.playing, 52)
        ctl.key(tv.NEXT)
        self.assertEqual(ctl.playing, 1)
        ctl.key(2)
        ctl.key(9)
        self.assertEqual(ctl.playing, 18)
        ctl.key(514)
        ctl.key(512)
        self.assertEqual(ctl.playing, 20)
        ctl.key(6)
        ctl.key(28)
        self.assertEqual(ctl.playing, 5)
        ctl.key(10)
        self.assertEqual(ctl.playing, 5)

    @patch.dict(os.environ, TV_HW="h264,h265")
    def test_fallback_and_audio(self) -> None:
        """Recover once, clamp gain and keep power outside the player."""
        ctl = self.receiver
        ctl.tune(1)
        ctl.player.rendered = 2
        ctl.tick()
        self.assertIn("1920×1080", self.overlay.toast.call_args.args[2])
        self.assertIn("2160p60", self.overlay.toast.call_args.args[2])
        ctl.key(tv.MUTE)
        ctl.player.adjust.assert_called_once_with(0)
        ctl.player.healthy.return_value = False
        ctl.tick()
        self.assertFalse(ctl.player.hardware)
        self.assertEqual(self.factory.call_args.args[2], 0)
        ctl.key(116)
        self.assertEqual(ctl.playing, 1)
        for _ in range(26):
            ctl.key(tv.LOUDER)
        self.assertEqual(ctl.volume, 100)
        ctl.player.healthy.return_value = False
        ctl.tick()
        self.assertIsNone(ctl.player)
        ctl.key(tv.UP)
        self.assertEqual(ctl.playing, 5)


class TransportTest(unittest.TestCase):
    """Check source selection without opening a socket or loading GStreamer."""

    @classmethod
    def setUpClass(cls) -> None:
        """Stub the native library loader used at import time."""
        spec = importlib.util.spec_from_file_location(
            "player", SOURCE.with_name("player.py")
        )
        assert spec and spec.loader
        cls.player = importlib.util.module_from_spec(spec)
        with patch("ctypes.CDLL"):
            spec.loader.exec_module(cls.player)

    def test_multicast(self) -> None:
        """Select depayloading and reordering only for RTP."""
        source = self.player.multicast_source
        self.assertIsNone(source("https://example.org/index.m3u8"))
        udp = source("udp://@239.255.10.1:5000")
        self.assertEqual(udp, "udpsrc address=239.255.10.1 port=5000")
        rtp = source("rtp://239.255.10.1:5000")
        self.assertTrue(rtp.startswith(udp))
        self.assertIn("encoding-name=MP2T,clock-rate=90000,payload=33", rtp)
        self.assertIn("identity drop-allocation=true ! rtpjitterbuffer", rtp)
        self.assertLess(rtp.index("rtpjitterbuffer"), rtp.index("rtpmp2tdepay"))

    def test_group_and_port(self) -> None:
        """Reject unicast, incomplete groups and invalid service ports."""
        for value in ("127.0.0.1:5000", "239.1.1.1", "239.1.1.1:65536"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.player.multicast_source("udp://" + value)
