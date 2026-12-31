# SPDX-License-Identifier: GPL-2.0-only
"""Compare the VDP P010 shadow copy with an independent NV15 bit stream."""

import ctypes
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sources import host_source

HDR = host_source("linux", "drivers/gpu/drm/hisilicon/histb/histb-vdp-hdr.c")
MOCK = """
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#define IS_ENABLED(opt) opt
#include <string.h>
typedef uint8_t u8;
typedef uint32_t u32;
#define min(a, b) ((a) < (b) ? (a) : (b))
#define DIV_ROUND_UP(a, b) (((a) + (b) - 1) / (b))
static u32 get_unaligned_le16(const u8 *p)
{
    return p[0] | p[1] << 8;
}
static void put_unaligned_le32(u32 v, u8 *p)
{
    for (int i = 0; i < 4; i++)
        p[i] = v >> (8 * i);
}
"""


@unittest.skipUnless(HDR.is_file(), "run make prepare for Linux sources")
class VdpP010(unittest.TestCase):
    """Exercise both planes with row guards and partial final groups."""

    def test_nv15(self) -> None:
        """Check 10-bit codes, ignored low bits and pitch padding at chunk edges."""
        source = HDR.read_text()
        start = source.index("static void histb_vdp_nv15_scalar(")
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "pack.so"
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
                input=MOCK
                + source[start : source.index("void histb_vdp_cv200_hdr_bt2020_csc(")],
                text=True,
                check=True,
            )
            pack = ctypes.CDLL(str(lib)).histb_vdp_cv200_p010_to_nv15
            pack.restype = None
            pack.argtypes = [ctypes.c_void_p, ctypes.c_uint] * 2 + [ctypes.c_uint] * 2
            rng = random.Random(6323)
            for width in (2, 4, 6, 126, 128, 130, 254, 256, 258, 1920, 3840):
                for rows in (4, 2):
                    with self.subTest(width=width, rows=rows):
                        src_pitch = width * 2 + 13
                        packed = (width + 3) // 4 * 5
                        dst_pitch = packed + 17
                        src = bytearray(b"\xa5" * (src_pitch * rows))
                        dst = ctypes.create_string_buffer(b"\xcc" * (dst_pitch * rows))
                        expected = bytearray(dst.raw)
                        for y in range(rows):
                            bits = 0
                            for x in range(width):
                                sample = rng.randrange(1024)
                                if x == 0:
                                    sample = (0, 1, 1023, sample)[y]
                                word = (sample << 6) | rng.randrange(64)
                                i = y * src_pitch + 2 * x
                                src[i : i + 2] = word.to_bytes(2, "little")
                                bits |= sample << (10 * x)
                            j = y * dst_pitch
                            expected[j : j + packed] = bits.to_bytes(packed, "little")
                        pack(dst, dst_pitch, bytes(src), src_pitch, width, rows)
                        self.assertEqual(dst.raw, expected)

    def test_bands(self) -> None:
        """Defer queued bands until flush and check each row before bank handoff."""
        video = HDR.with_name("histb-vdp-video.c").read_text()
        start = video.index("struct histb_vdp_p010_band {")
        stop = video.index("u32 histb_vdp_video_pitch(", start)
        mock = Path(__file__).with_name("vdp_p010_mock.c")
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "bands"
            Path(tmp, "bands.inc").write_text(video[start:stop])
            subprocess.run(
                [
                    "cc",
                    "-O2",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-I",
                    tmp,
                    mock,
                    "-o",
                    binary,
                ],
                check=True,
            )
            subprocess.run([binary], check=True)

    def test_neon(self) -> None:
        """Check the ARM64 block loop, scalar tail and disabled SIMD path."""
        source = HDR.read_text()
        helpers = source[
            source.index("static void histb_vdp_nv15_scalar(") : source.index(
                "void histb_vdp_cv200_hdr_bt2020_csc("
            )
        ]
        harness = (
            MOCK
            + """
#define CONFIG_ARM64 1
#define CONFIG_KERNEL_MODE_NEON 1
static int enabled, depth, starts;
#define may_use_simd() enabled
#define kernel_neon_begin() (starts++, depth++)
#define kernel_neon_end() depth--
"""
            + helpers
            + """
int main(void)
{
    u8 src[4 * 7800], dst[4 * 5000];
    u32 width;

    while (fread(&width, sizeof(width), 1, stdin) == 1) {
        u32 pitch = width * 2 + 13;
        u32 out = DIV_ROUND_UP(width, 4) * 5 + 17;

        if (fread(src, pitch, 4, stdin) != 4)
            return 1;
        for (enabled = 0; enabled <= 1; enabled++) {
            starts = 0;
            memset(dst, 0xcc, sizeof(dst));
            histb_vdp_cv200_p010_to_nv15(dst, out, src, pitch, width, 4);
            if (depth || starts != (enabled && width >= 64))
                return 2;
            fwrite(dst, out, 4, stdout);
        }
    }
    return 0;
}
"""
        )
        rng = random.Random(6323)
        data = bytearray()
        expected = bytearray()
        for width in (2, 62, 64, 66, 126, 128, 130, 1920, 3840):
            data += width.to_bytes(4, "little")
            plane = bytearray()
            for _ in range(4):
                words = [rng.randrange(65536) for _ in range(width)]
                for word in words:
                    data += word.to_bytes(2, "little")
                data += b"\xa5" * 13
                bits = sum((word >> 6) << (10 * x) for x, word in enumerate(words))
                plane += bits.to_bytes((width + 3) // 4 * 5, "little") + b"\xcc" * 17
            expected += plane * 2
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "pack"
            subprocess.run(
                [
                    "aarch64-linux-gnu-gcc",
                    "-static",
                    "-O2",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-mgeneral-regs-only",
                    "-x",
                    "c",
                    "-",
                    "-o",
                    binary,
                ],
                input=harness,
                text=True,
                check=True,
            )
            result = subprocess.check_output(["qemu-aarch64", binary], input=data)
            self.assertEqual(result, expected)
