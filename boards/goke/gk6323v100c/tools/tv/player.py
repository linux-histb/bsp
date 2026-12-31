# SPDX-License-Identifier: GPL-2.0-only
"""GStreamer transport, video-plane output and HDMI audio for a selected channel."""

from __future__ import annotations

import ctypes as c
import os
import threading
import time
from ipaddress import IPv4Address
from typing import TYPE_CHECKING
from urllib.parse import urljoin, urlsplit
from urllib.request import urlopen

if TYPE_CHECKING:
    from osd import Overlay

P = c.c_void_p
S = c.c_char_p
Int = c.c_int
U = c.c_uint64
GST = c.CDLL("libgstreamer-1.0.so.0")
OBJ = c.CDLL("libgobject-2.0.so.0")
SINK = c.CDLL("libgstbase-1.0.so.0")


def _bind(lib: c.CDLL, name: str, ret: type | None, *args: type) -> c._CFuncPtr:
    func = getattr(lib, name)
    func.restype = ret
    func.argtypes = args
    return func


GST_STATE_NULL, GST_STATE_PLAYING = 1, 4
GST_MESSAGE_EOS, GST_MESSAGE_ERROR = 1, 2

init = _bind(GST, "gst_init", None, P, P)
parse = _bind(GST, "gst_parse_launch", P, S, P)
lookup = _bind(GST, "gst_bin_get_by_name", P, P, S)
set_state = _bind(GST, "gst_element_set_state", Int, P, Int)
get_bus = _bind(GST, "gst_element_get_bus", P, P)
pop_error = _bind(GST, "gst_bus_pop_filtered", P, P, Int)
unref = _bind(GST, "gst_object_unref", None, P)
release = _bind(GST, "gst_message_unref", None, P)
stats = _bind(SINK, "gst_base_sink_get_stats", P, P)
get_uint = _bind(GST, "gst_structure_get_uint64", Int, P, S, P)
free_struct = _bind(GST, "gst_structure_free", None, P)
setprop = _bind(OBJ, "g_object_set", None, P, S)

static_pad = _bind(GST, "gst_element_get_static_pad", P, P, S)
current_caps = _bind(GST, "gst_pad_get_current_caps", P, P)
caps_struct = _bind(GST, "gst_caps_get_structure", P, P, c.c_uint)
unref_caps = _bind(GST, "gst_caps_unref", None, P)
read_int = _bind(GST, "gst_structure_get_int", Int, P, S, P)
read_rate = _bind(GST, "gst_structure_get_fraction", Int, P, S, P, P)


def _manifest(url: str) -> tuple[str, bytes]:
    with urlopen(url, timeout=6) as response:
        return response.geturl(), response.read()


def transport(url: str, pipe: int, cancel: threading.Event) -> None:
    """Follow the live edge and stop feeding as soon as a retune is requested."""
    last = None
    with os.fdopen(pipe, "wb") as stream:
        while not cancel.is_set():
            try:
                base, index = _manifest(url)
                lines = index.decode("utf-8-sig").splitlines()
                if (
                    not lines
                    or lines[0].strip() != "#EXTM3U"
                    or any(s.startswith("#EXT-X-KEY:") for s in lines)
                ):
                    raise ValueError("expected a clear live HLS playlist")
                seq = int(
                    next(
                        s.split(":")[1]
                        for s in lines
                        if s.startswith("#EXT-X-MEDIA-SEQUENCE:")
                    )
                )
                media = [s.strip() for s in lines if s and not s.startswith("#")]
                if last is None or last > seq + len(media):
                    last = seq + len(media) - 3
                for i, item in enumerate(media, seq):
                    if cancel.is_set():
                        return
                    if i <= last:
                        continue
                    with urlopen(urljoin(base, item), timeout=6) as segment:
                        while chunk := segment.read(65536):
                            if cancel.is_set():
                                return
                            stream.write(chunk)
                    stream.flush()
                    last = i
                cancel.wait(2)
            except BrokenPipeError:
                return
            except (OSError, ValueError, StopIteration) as exc:
                print("input", type(exc).__name__, flush=True)
                cancel.wait(1)


def multicast_source(uri: str) -> str | None:
    """Build the MPEG-TS input for an IPv4 group, leaving HLS to the feeder."""
    address = urlsplit(uri)
    if address.scheme not in ("udp", "rtp"):
        return None
    group = IPv4Address(address.hostname or "")
    if not group.is_multicast or not address.port:
        raise ValueError("Expected a multicast group and UDP port")
    source = f"udpsrc address={group} port={address.port}"
    if address.scheme == "rtp":
        # A serialized allocation query can wait behind a missing packet
        # and block udpsrc from reading that packet until its deadline.
        source += (
            " ! application/x-rtp,media=video,encoding-name=MP2T,"
            "clock-rate=90000,payload=33"
            " ! identity drop-allocation=true"
            " ! rtpjitterbuffer latency=150 ! rtpmp2tdepay"
        )
    return source


class Player:
    """One broadcast with one IR-controllable volume and one video plane."""

    def __init__(
        self, screen: Overlay, entry: dict[str, str], level: int, hardware: bool
    ) -> None:
        """Start the selected transport and an audio-clocked GStreamer pipeline."""
        self.hardware = hardware
        self.started = time.monotonic()
        self.reader = writer = None
        self.cancel = threading.Event()
        source = multicast_source(entry["uri"])
        if source is None:
            self.reader, writer = os.pipe()
            source = f"fdsrc fd={self.reader} blocksize=65536"
        codec = entry["codec"]
        decoder = f"v4l2sl{codec}dec" if hardware else f"avdec_{codec} max-threads=4"
        video = (
            "video/x-raw,format=NV12"
            if hardware
            else "videoconvert ! video/x-raw,format=NV12"
        )
        # Some broadcast streams insert PCRs two seconds apart. Their audio
        # and video PTS values are continuous across HLS segments.
        queue = "queue max-size-buffers=0 max-size-time=4000000000 max-size-bytes=0"
        description = f"""
            {source} ! tsdemux name=d ignore-pcr=true latency=750
            d. ! {queue} ! {codec}parse config-interval=-1 ! {decoder} name=decoder !
            {video} ! queue ! kmssink name=tvout fd={screen.fd}
                connector-id={screen.hdmi}
                plane-id={screen.video} can-scale=true sync=true
            d. ! {queue} ! audio/mpeg ! decodebin ! audioconvert ! audioresample !
            audio/x-raw,format=S16LE,rate=48000,channels=2 ! volume name=level !
            alsasink device=hw:0,0 sync=true async=false
        """
        err = P()
        self.pipeline = parse(description.encode(), c.byref(err))
        if not self.pipeline or err:
            if self.reader is not None:
                os.close(self.reader)
                os.close(writer)
            if self.pipeline:
                unref(self.pipeline)
            raise RuntimeError("GStreamer pipeline could not be constructed")
        self.bus = get_bus(self.pipeline)
        self.volume = lookup(self.pipeline, b"level")
        self.sink = lookup(self.pipeline, b"tvout")
        self.adjust(level)
        self.rendered = 0
        self.last_frame = self.started
        self.last_report = 0
        if self.reader is not None:
            self.thread = threading.Thread(
                target=transport, args=(entry["uri"], writer, self.cancel), daemon=True
            )
            self.thread.start()
        self.change = set_state(self.pipeline, GST_STATE_PLAYING)
        print("tune", entry["name"], decoder, flush=True)

    def description(self) -> str:
        """Read the source dimensions and frame rate from the decoder pad."""
        decoder = lookup(self.pipeline, b"decoder")
        pad = static_pad(decoder, b"src")
        caps = current_caps(pad)
        unref(pad)
        unref(decoder)
        if not caps:
            return ""
        obj = caps_struct(caps, 0)
        w, h, n, d = Int(), Int(), Int(), Int()
        read_int(obj, b"width", c.byref(w))
        read_int(obj, b"height", c.byref(h))
        read_rate(obj, b"framerate", c.byref(n), c.byref(d))
        unref_caps(caps)
        fps = f"  {n.value / d.value:g} fps" if d.value and n.value else ""
        return f"{w.value}×{h.value}{fps}" if w.value else ""

    def adjust(self, level: int) -> None:
        """Set the playback gain on the stereo HDMI PCM path."""
        setprop(self.volume, b"volume", c.c_double(level / 100), None)

    def healthy(self) -> bool:
        """Track sink progress and detect an error, EOS or stalled stream."""
        msg = pop_error(self.bus, GST_MESSAGE_EOS | GST_MESSAGE_ERROR)
        if msg:
            release(msg)
            return False
        now = time.monotonic()
        data = stats(self.sink)
        played, dropped = U(), U()
        get_uint(data, b"rendered", c.byref(played))
        get_uint(data, b"dropped", c.byref(dropped))
        free_struct(data)
        if played.value != self.rendered:
            self.last_frame = now
            self.rendered = played.value
        if now - self.last_report >= 10:
            print(
                "stats",
                round(now - self.started, 2),
                self.rendered,
                dropped.value,
                self.description(),
                flush=True,
            )
            self.last_report = now
        return self.change != 0 and now - self.last_frame < 16

    def close(self) -> None:
        """Unblock the feeder and release the device and pipeline references."""
        self.cancel.set()
        set_state(self.pipeline, GST_STATE_NULL)
        if self.reader is not None:
            os.close(self.reader)
        for obj in (self.bus, self.volume, self.sink, self.pipeline):
            unref(obj)
