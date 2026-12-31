# Live TV on the GK6323 display pipeline

This optional player exercises the installed V4L2 request decoder, KMS video
plane, ARGB overlay, HDMI PCM and IR receiver together. It leaves the base
root filesystem image and the boot policy unchanged. Start it manually with
`./watch 13` and stop it with Ctrl-C or SIGTERM.

## Runtime

Use the GK6323 HDMI output with an active progressive 16:9 mode. The player
acquires DRM master, identifies V0 and G0 from the active DRM state and opens
the HiSTB IR receiver. When launched as root it drops to the Debian nobody
account with video and audio access before starting GStreamer. The IR file
descriptor is read-only. The power key stays with the operating system.

Use Debian 13 arm64 with Python 3, libdrm, Cairo, FreeType, Noto Sans CJK Bold
and GStreamer. Provide the base, good, bad, libav and ALSA plugin packages,
including v4l2codecs, KMS, MPEG-TS demux, video parsers, audio parsers,
decodebin, audio conversion and volume. Link the font collection to
`ui.ttc` beside the scripts. The Simplified Chinese face is at index 2.
With a private runtime the launcher uses `lib/`, `plugins/` and
`bin/gst-plugin-scanner` under its own directory. System libraries and
plugins are used when the private runtime is absent.

Each local channel number maps to a JSON object in `channels.json` beside
the scripts. The fields are `name` for the display name, `codec` for
`h264` or `h265`, and `uri` for an authorised clear MPEG-TS service with
MPEG audio or AAC. Supply the channel list at installation. Keep service
addresses outside the shared tree. Use numbers
1 to 19 for central services and 20 to 99 for regional services.
The optional local file `labels.json` maps the English UI strings to
translated labels. The channel names always come from the local list.

Supported inputs include HLS media playlists with TS segments and IPv4
multicast. Set the URI to `udp://GROUP:PORT` for raw transport packets
or `rtp://GROUP:PORT` for MP2T with RTP payload type 33 at 90 kHz.
Install the GStreamer good plugins for UDP, RTP and RTP manager.
GStreamer joins the selected group via the routed interface and leaves
it on channel change. The RTP path buffers 150 ms for packet reordering.
Buffer allocation stays local to the UDP source so that a downstream
format change cannot block reception behind an out-of-order packet.
Raw UDP has no equivalent sequence field. Provide the operator's authorised
network attachment and service addresses separately. The player does
not configure the router, VLAN or subscriber account.

The player uses GStreamer tsdemux for program selection. Applications
can also use the kernel DVB demux directly via `dvr0` and `demux0` as
described in the [hardware reference](../../reference/media-vdec-vpss-dmx-crypto.md).

The hardware path passes NV12 directly from the stateless decoder to KMS.
The decoder pad gives the visible resolution. The 1080-line picture can
occupy a 1088-line buffer. V0 crops the padding before two-stage UHD
scaling. The HDMI refresh rate is independent of the input frame rate.
The player uses the streams' PTS values and the ALSA clock. On the measured
feed, two-second PCR spacing caused the demuxer to repeatedly restart its
time mapping. The HLS feeder writes chunks of up to 64 KiB.

Use `TV_HW=h264` to select hardware decoding only for AVC or an empty
`TV_HW` for software comparison. A pipeline error or stalled video permits
one software fallback. The log reports the selected decoder, rendered and
dropped frame counts, and the negotiated input format.

## Decoder and display plugins on Debian 13

In GStreamer 1.26.2, a conformance window trimming only the right or bottom
can force an expensive CPU crop. Use a release containing
[the upstream fix](https://github.com/GStreamer/gstreamer/commit/9e4243441b018b272ab8de06b6fb01866cd4fdeb).
To reproduce the tested backport, place the [upstream 1.26.2 source
archive](https://gstreamer.freedesktop.org/src/gst-plugins-bad/gst-plugins-bad-1.26.2.tar.xz)
and the [upstream patch](https://github.com/GStreamer/gstreamer/commit/9e4243441b018b272ab8de06b6fb01866cd4fdeb.patch)
in a local input directory under their original names.

Run `bash build-plugins.sh SDK_USR RUNTIME_LIB INPUT OUTPUT`. SDK_USR contains
the extracted arm64 Debian headers for GLib, GIO, GStreamer core, base,
bad, libdrm, gudev and orc. RUNTIME_LIB contains the corresponding arm64
shared objects. INPUT and OUTPUT are existing directories. The script
verifies both inputs and builds the V4L2 and KMS plugins. Install the
two shared objects in the player's private plugin directory. Both retain
their upstream LGPL terms. The local version suffix is 1.26.2.1.

The [KMS patch](kms-source.patch) keeps the framebuffer crop in source
pixels. With a 64:45 pixel aspect ratio, a 720×576 stream has a 16:9
display ratio. GStreamer uses that ratio for placement. Its source window
must still be 720×576. A 1920×1080 stream in a 1088-row DMA buffer also
needs its negotiated source extent. The fix covers redraw of the retained
buffer as well as first presentation.

## Remote control

| Action | During playback | With the guide open |
| --- | --- | --- |
| OK | Open the guide | Tune to the selection |
| Up and down | Next and previous channel | Move the highlight |
| Left and right | Adjust volume | Change group |
| Back | Return to the previous channel | Close the guide |
| Number keys | Enter a one- or two-digit number | Tune directly |
| Info or play/pause | Show input format and HDMI timing | Show the same banner |

The original keys for volume and mute work throughout. The UI renders into
two alternating ARGB buffers. Closing the banner or guide disables G0 and
leaves the video plane active.
