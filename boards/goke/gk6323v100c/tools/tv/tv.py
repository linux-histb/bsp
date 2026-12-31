#!/usr/bin/python3
# SPDX-License-Identifier: GPL-2.0-only
"""Remote control for a GK6323 live TV session on the active HDMI mode."""

from __future__ import annotations

import grp
import json
import os
import pwd
import select
import signal
import struct
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from osd import Overlay
    from player import Player

BASE = Path(__file__).resolve().parent
LABELS = BASE / "labels.json"
TRANSLATIONS = json.loads(LABELS.read_text()) if LABELS.exists() else {}
EVENT = struct.Struct("@llHHi")
DIGITS = {**{k: k - 1 for k in range(2, 11)}, 11: 0, **{512 + k: k for k in range(10)}}
UP, PAGE_UP, LEFT, RIGHT, DOWN, PAGE_DOWN = 103, 104, 105, 106, 108, 109
MUTE, QUIETER, LOUDER = 113, 114, 115
NEXT, PREVIOUS = 402, 403
CONFIRM = (28, 352, 139, 102)
BACK = (158, 14, 174)
INFO = (358, 141, 164)
REPEAT = (UP, DOWN, LEFT, RIGHT, QUIETER, LOUDER)


def label(text: str) -> str:
    """Use a local translation when the installation provides one."""
    return TRANSLATIONS.get(text, text)


class Television:
    """Keep navigation independent of the decoder and actual IR event source."""

    def __init__(
        self, screen: Overlay, channels: dict[int, dict], factory: type[Player]
    ) -> None:
        """Group local channel numbers into central and regional services."""
        self.screen = screen
        self.channels = channels
        self.factory = factory
        self.order = sorted(channels)
        self.groups = [
            {k: channels[k]["name"] for k in self.order if (k < 20) == central}
            for central in (True, False)
        ]
        self.playing = 0
        self.prev = 0
        self.player: Player | None = None
        self.group: int | None = None
        self.sel = 0
        self.volume = 22
        self.mute = False
        self.digits = ""
        self.expires = 0.0
        self.banner = False

    def show(self) -> None:
        """Draw the active guide page without changing the playing service."""
        if self.group is not None:
            self.screen.menu(
                self.groups[self.group], self.sel, self.group, self.playing
            )
            self.expires = time.monotonic() + 15

    def info(self, hint: str, duration: int = 3) -> None:
        """Show one short notification over the video."""
        self.screen.toast(self.playing, self.channels[self.playing]["name"], hint)
        self.expires = time.monotonic() + duration
        self.group = None

    def details(self) -> None:
        """Distinguish negotiated source dimensions from the display timing."""
        self.banner = False
        if not self.player:
            return
        method = label("HW") if self.player.hardware else label("SW")
        self.info(
            f"{label('Source')} {self.player.description()}   ·   {method}   ·   "
            f"HDMI {self.screen.h}p{self.screen.refresh}",
            4,
        )

    def tune(self, key: int, *, software: bool = False) -> None:
        """Release the old pipeline before acquiring VDH and HDMI audio again."""
        self.digits = ""
        self.group = None
        if key not in self.channels:
            self.info(label("No such channel"))
            return
        if self.playing == key and self.player and not software:
            self.details()
            return
        if self.playing != key:
            self.prev, self.playing = self.playing, key
        self.info(
            label("Switching to software")
            if software
            else label("Up/down to change   OK for guide   0-9 to tune"),
            4,
        )
        if self.player:
            self.player.close()
            self.player = None
        entry = self.channels[key]
        hw = os.getenv("TV_HW", "h264,h265").split(",")
        self.player = self.factory(
            self.screen,
            entry,
            0 if self.mute else self.volume,
            not software and entry["codec"] in hw,
        )
        self.banner = True

    def choose(self) -> None:
        """Confirm digits, open the guide or select its highlighted channel."""
        if self.digits:
            self.tune(int(self.digits))
        elif self.group is None:
            self.group = int(self.playing >= 20)
            self.sel = list(self.groups[self.group]).index(self.playing)
            self.show()
        else:
            self.tune(list(self.groups[self.group])[self.sel])

    def key(self, code: int) -> None:
        """Handle a Linux EV_KEY action. Power remains under system control."""
        self.banner = False
        if code in DIGITS:
            self.digits += str(DIGITS[code])
            if len(self.digits) >= 2 or int(self.digits) > max(self.order) // 10:
                self.choose()
            else:
                self.screen.toast(
                    self.digits, label("Tune"), label("Type another digit or press OK")
                )
                self.expires = time.monotonic() + 1.35
                self.group = None
        elif code in CONFIRM:
            self.choose()
        elif code in INFO:
            self.digits = ""
            self.details()
        elif code in BACK:
            if self.group is not None or self.digits:
                self.group = None
                self.digits = ""
                self.screen.hide()
                self.expires = 0
            elif self.prev:
                self.tune(self.prev)
        elif code in (UP, DOWN, NEXT, PREVIOUS, PAGE_UP, PAGE_DOWN):
            delta = 1 if code in (UP, NEXT, PAGE_UP) else -1
            if self.group is not None:
                step = 10 if code in (PAGE_UP, PAGE_DOWN) else 1
                self.sel = (self.sel - delta * step) % len(self.groups[self.group])
                self.show()
            else:
                index = self.order.index(self.playing)
                self.tune(self.order[(index + delta) % len(self.order)])
        elif code in (LEFT, RIGHT) and self.group is not None:
            if self.groups[self.group ^ 1]:
                self.group ^= 1
                self.sel = 0
                self.show()
        elif code in (LEFT, RIGHT, MUTE, QUIETER, LOUDER):
            self.digits = ""
            if code == MUTE:
                self.mute = not self.mute
            else:
                self.mute = False
                delta = 4 if code in (RIGHT, LOUDER) else -4
                self.volume = min(100, max(0, self.volume + delta))
            if self.player:
                self.player.adjust(0 if self.mute else self.volume)
            self.info(
                label("Muted") if self.mute else f"{label('Volume')}   {self.volume}", 2
            )

    def tick(self) -> None:
        """Advance overlay timers and handle an unavailable stream."""
        if self.banner and self.player and self.player.rendered > 1:
            self.details()
        if self.expires and time.monotonic() > self.expires:
            self.expires = 0
            if self.digits:
                self.choose()
            else:
                self.group = None
                self.screen.hide()
        if self.player and not self.player.healthy():
            print("no video", self.playing, flush=True)
            if self.player.hardware:
                self.tune(self.playing, software=True)
            else:
                self.player.close()
                self.player = None
                self.info(label("Unable to play  ·  Press OK for guide"), 15)


def listen(tv: Television, ir: int) -> None:
    """Only repeat navigation and volume actions while a key is held."""
    last = 0.0
    while True:
        if select.select([ir], [], [], 0.20)[0]:
            for _, _, kind, code, val in EVENT.iter_unpack(
                os.read(ir, EVENT.size * 24)
            ):
                now = time.monotonic()
                repeat = val == 2 and code in REPEAT and now - last >= 0.16
                if kind == 1 and (val == 1 or repeat):
                    last = now
                    tv.key(code)
        tv.tick()


def run() -> None:
    """Open the display and IR device before handling network media."""
    from osd import Overlay
    from player import Player, init

    data = json.loads((BASE / "channels.json").read_text())
    channels = {int(k): v for k, v in data.items()}
    for key, entry in channels.items():
        if not 1 <= key <= 99 or entry["codec"] not in ("h264", "h265"):
            raise ValueError(f"Invalid channel {key}")
    initial = int(sys.argv[1]) if len(sys.argv) > 1 else 13
    if initial not in channels:
        raise SystemExit(f"No channel {initial}")
    device = next(
        p
        for p in Path("/sys/class/input").glob("event*")
        if (p / "device/name").read_text().strip() == "hix5hd2-ir"
    )
    ir = os.open(Path("/dev/input") / device.name, os.O_RDONLY | os.O_NONBLOCK)
    screen = Overlay(label)
    if os.geteuid() == 0:
        account = pwd.getpwnam("nobody")
        os.setgroups([grp.getgrnam(n).gr_gid for n in ("audio", "video")])
        os.setgid(account.pw_gid)
        os.setuid(account.pw_uid)
    init(None, None)
    tv = Television(screen, channels, Player)
    print("ready", len(channels), device.name, flush=True)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        tv.tune(initial)
        listen(tv, ir)
    finally:
        if tv.player:
            tv.player.close()
        screen.hide()
        os.close(ir)
        os.close(screen.fd)


if __name__ == "__main__":
    run()
