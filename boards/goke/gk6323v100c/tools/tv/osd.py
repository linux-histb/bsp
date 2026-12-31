# SPDX-License-Identifier: GPL-2.0-only
"""Display the channel guide on the independent ARGB graphics plane."""

import ctypes as c
import mmap
import os
import re
from collections.abc import Callable
from pathlib import Path

Color = tuple[float, float, float, float]
P, U, Int, D = c.c_void_p, c.c_uint, c.c_int, c.c_double
DRM = c.CDLL("libdrm.so.2", use_errno=True)
C = c.CDLL("libcairo.so.2")
FT = c.CDLL("libfreetype.so.6")
WIDTH, HEIGHT = 1280, 720
BASE = Path(__file__).resolve().parent


def _prototype(fn: c._CFuncPtr, result: type | None, *args: type) -> None:
    fn.restype = result
    fn.argtypes = args


def _check(result: int) -> None:
    if result:
        code = c.get_errno()
        raise OSError(code, os.strerror(code))


_prototype(C.cairo_image_surface_create_for_data, P, P, Int, Int, Int, Int)
_prototype(C.cairo_create, P, P)
_prototype(C.cairo_ft_font_face_create_for_ft_face, P, P, Int)
_prototype(C.cairo_set_font_face, None, P, P)
_prototype(C.cairo_set_font_size, None, P, D)
_prototype(C.cairo_surface_flush, None, P)
_prototype(C.cairo_set_source_rgba, None, P, D, D, D, D)
_prototype(C.cairo_rectangle, None, P, D, D, D, D)
_prototype(C.cairo_fill, None, P)
_prototype(C.cairo_move_to, None, P, D, D)
_prototype(C.cairo_show_text, None, P, c.c_char_p)
_prototype(C.cairo_set_operator, None, P, Int)
_prototype(C.cairo_paint, None, P)
_prototype(C.cairo_status, Int, P)
_prototype(C.cairo_surface_status, Int, P)

white = (0.98, 0.99, 1, 1)
mint = (0.30, 0.94, 0.77, 1)
muted = (0.68, 0.75, 0.82, 1)
dark = (0.04, 0.08, 0.12, 0.96)
ink = (0.02, 0.13, 0.16, 1)


class Overlay:
    """Draw on G0, leaving V0 available for video DMA-BUFs."""

    def __init__(self, label: Callable[[str], str]) -> None:
        """Resolve the active HDMI timing and the independent plane IDs."""
        self.label = label
        state = Path(
            "/sys/kernel/debug/dri/f8cc0000.display-controller/state"
        ).read_text()

        def object_id(kind: str, name: str) -> int:
            return int(
                re.search(r"^" + kind + r"\[(\d+)\]: " + name + r"$", state, re.M)[1]
            )

        card = next(Path("/sys/class/drm").glob("card*-HDMI-A-1"))
        self.fd = os.open("/dev/dri/" + card.name.split("-")[0], os.O_RDWR)
        if not DRM.drmIsMaster(self.fd):
            raise RuntimeError("DRM display busy")
        _check(DRM.drmSetClientCap(self.fd, 2, c.c_uint64(1)))
        self.crtc = object_id("crtc", "crtc-0")
        self.video = object_id("plane", "v0")
        self.primary = object_id("plane", "plane-0")
        self.hdmi = object_id("connector", "HDMI-A-1")
        mode = re.search(r'mode: "(\d+)x(\d+)": (\d+)', state)
        if not mode:
            raise RuntimeError("HDMI needs an active display mode")
        self.w, self.h, self.refresh = map(int, mode.groups())
        self.ft, self.face = P(), P()
        _check(FT.FT_Init_FreeType(c.byref(self.ft)))
        _check(
            FT.FT_New_Face(self.ft, os.fsencode(BASE / "ui.ttc"), 2, c.byref(self.face))
        )
        self.font = C.cairo_ft_font_face_create_for_ft_face(self.face, 0)
        self.pages = [self.allocate(), self.allocate()]
        self.index = 0
        self.visible = True

    def allocate(self) -> tuple[mmap.mmap, int, int, int]:
        """Create one mappable ARGB page with its Cairo drawing context."""
        handle, pitch, size, offset, fb = U(), U(), c.c_uint64(), c.c_uint64(), U()
        _check(
            DRM.drmModeCreateDumbBuffer(
                self.fd,
                WIDTH,
                HEIGHT,
                32,
                0,
                c.byref(handle),
                c.byref(pitch),
                c.byref(size),
            )
        )
        _check(DRM.drmModeMapDumbBuffer(self.fd, handle, c.byref(offset)))
        mem = mmap.mmap(self.fd, size.value, offset=offset.value)
        _check(
            DRM.drmModeAddFB2(
                self.fd,
                WIDTH,
                HEIGHT,
                int.from_bytes(b"AR24", "little"),
                (U * 4)(handle.value),
                (U * 4)(pitch.value),
                (U * 4)(),
                c.byref(fb),
                0,
            )
        )
        ptr = c.addressof(c.c_char.from_buffer(mem))
        surf = C.cairo_image_surface_create_for_data(ptr, 0, WIDTH, HEIGHT, pitch.value)
        _check(C.cairo_surface_status(surf))
        ctx = C.cairo_create(surf)
        C.cairo_set_font_face(ctx, self.font)
        _check(C.cairo_status(ctx))
        return mem, fb.value, surf, ctx

    def begin(self) -> None:
        """Clear the back page before composing a new overlay."""
        self.index ^= 1
        self.mem, self.fb, self.surface, self.c = self.pages[self.index]
        C.cairo_set_operator(self.c, 0)
        C.cairo_paint(self.c)
        C.cairo_set_operator(self.c, 2)

    def draw(self) -> None:
        """Present the completed page with GP0 scaling to the active mode."""
        _check(C.cairo_status(self.c))
        C.cairo_surface_flush(self.surface)
        _check(
            DRM.drmModeSetPlane(
                self.fd,
                self.primary,
                self.crtc,
                self.fb,
                0,
                0,
                0,
                self.w,
                self.h,
                0,
                0,
                WIDTH << 16,
                HEIGHT << 16,
            )
        )
        self.visible = True

    def hide(self) -> None:
        """Release G0 while the full-screen video plane remains active."""
        if self.visible:
            _check(
                DRM.drmModeSetPlane(
                    self.fd, self.primary, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0
                )
            )
            self.visible = False

    def box(self, x: int, y: int, w: int, h: int, color: Color) -> None:
        """Fill one rectangle on the current drawing surface."""
        C.cairo_set_source_rgba(self.c, *color)
        C.cairo_rectangle(self.c, x, y, w, h)
        C.cairo_fill(self.c)

    def text(
        self, x: int, y: int, string: str, size: int, color: Color = white
    ) -> None:
        """Draw one UTF-8 label using the simplified Chinese face."""
        C.cairo_set_source_rgba(self.c, *color)
        C.cairo_set_font_size(self.c, size)
        C.cairo_move_to(self.c, x, y)
        C.cairo_show_text(self.c, str(string).encode())

    def toast(self, number: int | str, name: str, subtitle: str) -> None:
        """Show the current channel, a pending number or the volume."""
        self.begin()
        self.box(54, 565, 558, 100, dark)
        self.box(54, 565, 5, 100, mint)
        self.text(78, 626, str(number).zfill(2), 42, mint)
        self.text(157, 612, name, 26)
        self.text(158, 643, subtitle, 16, muted)
        self.draw()

    def menu(self, items: dict[int, str], sel: int, group: int, playing: int) -> None:
        """Keep the selection near the centre of an eleven-row guide."""
        self.begin()
        self.box(42, 34, 432, 652, dark)
        self.box(42, 34, 432, 5, mint)
        self.text(
            70, 83, self.label("CCTV") if group == 0 else self.label("Regional"), 28
        )
        self.text(359, 80, f"{sel + 1:02d} / {len(items)}", 17, mint)
        start = min(max(0, sel - 5), max(0, len(items) - 11))
        for n, key in enumerate(list(items)[start : start + 11]):
            pos = 109 + n * 46
            active = sel == start + n
            color = ink if active else white
            if active:
                self.box(57, pos, 402, 44, mint)
            self.text(73, pos + 30, str(key).zfill(2), 18, ink if active else muted)
            self.text(123, pos + 30, items[key], 21, color)
            if playing == key:
                self.text(
                    388, pos + 29, self.label("Live"), 16, ink if active else mint
                )
        self.text(
            71, 655, self.label("Group    Up/down    OK to play    Back"), 16, muted
        )
        self.draw()
