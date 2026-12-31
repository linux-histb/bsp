# SPDX-License-Identifier: GPL-2.0-only
"""Replay the GK6323 V0 tone mapper against retail HDR-to-SDR curve digests."""

import ctypes
import hashlib
import itertools
import random
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sources import host_source

VDP = host_source("linux", "drivers/gpu/drm/hisilicon/histb")
MAPPER = VDP / "histb-vdp-tonemap.c"
MOCK = """
#include <stdint.h>
#include <stdbool.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint16_t __le16;
typedef uint32_t u32;
typedef uint64_t u64;
#define ARRAY_SIZE(t) (sizeof(t) / sizeof(*(t)))
#define min(a,b) ((a) < (b) ? (a) : (b))
#define max(a,b) ((a) > (b) ? (a) : (b))
#define max_t(t,a,b) max((t)(a), (t)(b))
#define clamp(x,l,h) min(max(x,l),h)
#define BIT(n) (1UL << (n))
#define fls(x) ((x) ? 32 - __builtin_clz(x) : 0)
#define div_u64(a,b) ((u64)(a) / (u32)(b))
#define le16_to_cpu(v) (v)
#define DIV_ROUND_UP_ULL(n,d) (((n) + (d) - 1) / (d))
#define HISTB_VDP_GK6323_LUT_SIZE 64U
"""
WRAPPER = """
bool update(u32 *cdf, const __le16 *previous, u32 *curve)
{
    u32 knots[HISTB_VDP_GK6323_LUT_SIZE];

    gk6323_segment_knots(&gk6323_vhdr_gmm_seg, knots);
    return histb_vdp_gk6323_tonemap(cdf, knots, gk6323_vhdr_tmap_pq2sdr,
                                   previous, curve);
}
"""


def histogram(rng: random.Random) -> list[int]:
    """Recreate one 1080p ACC distribution, from solid fields to broad ramps."""
    bins = [0] * 64
    count = rng.choice([1, 2, 4, 10, 18, 90, 320, 800, 1800])
    start = rng.randrange(47)
    end = rng.randrange(max(16, start + 1), 65)
    for _ in range(count):
        bins[rng.randrange(start, end)] += 1036800 // count
    return list(itertools.accumulate(bins))


@unittest.skipUnless(MAPPER.is_file(), "run make prepare for Linux sources")
class VdpTonemap(unittest.TestCase):
    """Use the production segment positions, static curve and fixed-point math."""

    @classmethod
    def setUpClass(cls) -> None:
        """Compile the mapper with a small shim for the DRM coefficients."""
        hdr = (VDP / "histb-vdp-hdr.c").read_text()
        mapper = MAPPER.read_text()
        source = MOCK + mapper[mapper.index("#define TM_SAMPLES") :]
        for marker in (
            "struct gk6323_lut_segments {",
            "static const struct gk6323_lut_segments gk6323_vhdr_gmm_seg",
            "static const u32 gk6323_vhdr_tmap_pq2sdr",
            "static void gk6323_segment_knots(",
        ):
            start = hdr.index(marker)
            source += (
                hdr[start : hdr.index("\n}\n" if "(" in marker else "\n};", start) + 3]
                + "\n"
            )
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "vdp.so"
            subprocess.run(
                [
                    "cc",
                    "-O2",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-shared",
                    "-fPIC",
                    "-x",
                    "c",
                    "-",
                    "-o",
                    lib,
                ],
                input=source + WRAPPER,
                text=True,
                check=True,
            )
            cls.update = ctypes.CDLL(str(lib)).update
            cls.update.restype = ctypes.c_bool
            cls.update.argtypes = [ctypes.c_void_p] * 3

    def test_vectors(self) -> None:
        """Compare four 1024-frame runs with the retail Q8 output in LE order."""
        rng = random.Random(2026)
        digest = hashlib.sha256()
        for _ in range(4):
            previous = (ctypes.c_uint16 * 64)()
            for _ in range(1024):
                curve = (ctypes.c_uint32 * 64)()
                self.update((ctypes.c_uint32 * 64)(*histogram(rng)), previous, curve)
                digest.update(struct.pack("<64H", *curve))
                previous[:] = curve[:]
        self.assertEqual(
            digest.hexdigest(),
            "41c97cf37454d0ec3e5f1aa69bdd820b824f27714b02836f34e8c46e4348bd25",
        )

    def test_invalid_histogram(self) -> None:
        """Ignore empty and torn snapshots without writing a new coefficient bank."""
        for counts in ([0] * 64, [0, 20, 10] + [30] * 61, [200] + [100] * 63):
            dst = (ctypes.c_uint32 * 64)()
            old = (ctypes.c_uint16 * 64)()
            self.assertFalse(self.update((ctypes.c_uint32 * 64)(*counts), old, dst))
            self.assertFalse(any(dst))


if __name__ == "__main__":
    unittest.main()
