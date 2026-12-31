# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the production SRM walker with synthetic receiver lists."""

import ctypes
import errno
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sources import host_source

HEADER = host_source("linux", "drivers/gpu/drm/bridge/hisilicon/histb-hdmi-hdcp.h")
DRM = host_source("linux", "include/drm/display/drm_hdcp.h")


def generation(*ids: bytes, first: bool = False) -> bytes:
    """Encode one HDCP 2.x VRL with a placeholder signature."""
    size = 3 if first else 2
    count = (
        (len(ids) << 22).to_bytes(4, "big") if first else len(ids).to_bytes(2, "big")
    )
    payload = count + b"".join(ids) + bytes(384)
    return (size + len(payload)).to_bytes(size, "big") + payload


@unittest.skipUnless(HEADER.exists(), "run make prepare for Linux sources")
class Revocation(unittest.TestCase):
    """Check every generation, including records following an early match."""

    @classmethod
    def setUpClass(cls) -> None:
        """Compile the driver helpers with the kernel header layout."""
        drm = DRM.read_text()
        code = HEADER.read_text()
        start = code.index("static inline bool histb_hdcp_revoked(")
        end = (
            code.index("\n}", code.index("static inline int histb_hdcp_validate_srm("))
            + 2
        )
        source = """
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
typedef uint8_t u8;
typedef uint16_t __be16;
#define __packed __attribute__((packed))
#define GENMASK(h, l) ((~0U << (l)) & (~0U >> (31 - (h))))
#define get_unaligned_be16(p) ((p)[0] * 256U + (p)[1])
#define get_unaligned_be24(p) (get_unaligned_be16(p) * 256U + (p)[2])
#define get_unaligned_be32(p) (get_unaligned_be24(p) * 256U + (p)[3])
"""
        source += (
            next(
                line
                for line in drm.splitlines()
                if line.startswith("#define DRM_HDCP_KSV_LEN")
            )
            + "\n"
        )
        source += drm[
            drm.index("#define DRM_HDCP_SRM_GEN1_MAX_BYTES") : drm.index(
                "/* Content Type classification"
            )
        ]
        source += (
            code[start:end]
            + """
int check(const u8 *srm, size_t size, const u8 *ids, unsigned int count)
{
    return count ? histb_hdcp_check_revocation(srm, size, ids, count) :
                   histb_hdcp_validate_srm(srm, size);
}
"""
        )
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "srm.so"
            subprocess.run(
                [
                    "cc",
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
                input=source,
                text=True,
                check=True,
            )
            cls.check = ctypes.CDLL(str(lib)).check
            cls.check.argtypes = [
                ctypes.c_char_p,
                ctypes.c_size_t,
                ctypes.c_char_p,
                ctypes.c_uint,
            ]

    def test_generations(self) -> None:
        """Reject sink and downstream IDs from any generation."""
        one = generation(b"first", first=True)
        two = generation(b"other", b"later")
        three = generation(*([b"dummy"] * 256), b"final")
        for n, blocks in enumerate((one, one + two, one + two + three), 1):
            srm = bytes([0x91, 0, 0, 1, n]) + blocks
            self.assertEqual(self.check(srm, len(srm), None, 0), 0)
            self.assertEqual(self.check(srm, len(srm), b"clean", 1), 0)
            for ident in (b"first", b"later", b"final")[:n]:
                self.assertEqual(
                    self.check(srm, len(srm), b"clean" + ident, 2), -errno.EKEYREJECTED
                )

    def test_malformed(self) -> None:
        """Reject reserved bits, broken lengths, count mismatches and trailing data."""
        first = bytes([0x91, 0, 0, 1, 2]) + generation(b"first", first=True)
        second = generation(b"later")
        srm = first + second
        for length in range(len(srm)):
            self.assertEqual(self.check(srm, length, b"first", 1), -errno.EINVAL)
        for index in (1, 4, 5, 10, len(first), len(first) + 2, len(first) + 3):
            bad = bytearray(srm)
            bad[index] ^= 2 if index == 4 else 0x80
            self.assertEqual(
                self.check(bytes(bad), len(bad), b"first", 1), -errno.EINVAL
            )
        self.assertEqual(
            self.check(srm + bytes(1), len(srm) + 1, None, 0), -errno.EINVAL
        )

    def test_legacy(self) -> None:
        """Preserve HDCP 1.4 empty and multiple-list handling."""
        for vrl in (b"", b"\x01first\x01later"):
            srm = bytes([0x80, 0, 0, 1, 1, 0, 0, 43 + len(vrl)]) + vrl + bytes(40)
            self.assertEqual(
                self.check(srm, len(srm), b"later", 1),
                -errno.EKEYREJECTED if vrl else 0,
            )
