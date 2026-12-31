# SPDX-License-Identifier: GPL-2.0-only
"""Host tests for the GK6323 VPSS scaler and alternating field pipeline."""

import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sources import host_source

MEDIA = host_source("linux", "drivers/media/platform/hisilicon/histb-vpss.h").parent


def definitions(file: str, *names: str) -> str:
    """Extract complete declarations, retaining their kernel implementations."""
    source = (MEDIA / f"histb-vpss{file}").read_text()
    blocks = []
    for name in names:
        start = source.index(name)
        marker = "\n" if name.startswith("#define") else "\n}"
        end = source.index(marker, start) + len(marker)
        blocks.append(source[start:end] + (";" if source[end] == ";" else ""))
    return "\n".join(blocks) + "\n"


class VpssTest(unittest.TestCase):
    """Exercise GK6323 VPSS node preparation without DMA hardware."""

    @unittest.skipUnless(MEDIA.is_dir(), "run make prepare for Linux sources")
    def test_motion(self) -> None:
        """Check the SD limits, channel widths, strides and three-slot rotation."""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "motion.h").write_text(
                definitions(
                    "-internal.h",
                    "struct histb_vpss_nr {",
                    "#define GK6323_VPSS_SOLO_RCHN",
                    "#define GK6323_VPSS_SOLO_WCHN",
                    "#define GK6323_VPSS_SOLO_EN1",
                )
                + definitions(
                    "-gk6323-pq.c",
                    "void histb_vpss_gk6323_solo_rchn_at(",
                    "void histb_vpss_gk6323_solo_wchn_at(",
                    "void histb_vpss_gk6323_solo_rchn(",
                    "void histb_vpss_gk6323_solo_wchn(",
                    "struct gk6323_mcnr_grid {",
                    "static struct gk6323_mcnr_grid gk6323_mcnr_grid(",
                    "size_t histb_vpss_gk6323_mcnr_size(",
                    "#define GK6323_MCNR_MAX_GAIN",
                    "static u32 gk6323_mcnr_gain(",
                    "static void gk6323_mcnr_configure(",
                )
            )
            exe = work / "motion"
            subprocess.run(
                [
                    "cc",
                    "-O2",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-I",
                    work,
                    Path(__file__).with_name("vpss_motion.c"),
                    "-o",
                    exe,
                ],
                check=True,
            )
            subprocess.run([exe], check=True)

    @unittest.skipUnless(MEDIA.is_dir(), "run make prepare for Linux sources")
    def test_color(self) -> None:
        """Check transfer selection and each word of the 20 retail parameter sets."""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "color.h").write_text(
                definitions(".h", "enum histb_vpss_lchdr_mode {")
                + definitions(
                    "-internal.h",
                    "#define GK6323_VPSS_CTRL_HDR_IN",
                    "#define GK6323_VPSS_HDR_CFG_ADDR",
                    "#define GK6323_VPSS_HDR_PARAM_BASE",
                    "#define GK6323_VPSS_HDR_YLUT_BASE",
                    "#define GK6323_VPSS_HDR_SATLUT_BASE",
                    "#define GK6323_VPSS_HDR_SATLUT_LAST",
                )
                + definitions(
                    "-m2m.c",
                    "static u8 histb_vpss_gk6323_lchdr_mode(",
                    "static void histb_vpss_m2m_capture_colorimetry(",
                )
            )
            exe = work / "color"
            subprocess.run(
                [
                    "cc",
                    "-O2",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-I",
                    tmp,
                    "-I",
                    MEDIA,
                    Path(__file__).with_name("vpss_color.c"),
                    "-o",
                    exe,
                ],
                check=True,
            )
            # Little-endian HDR_IN and node 0x2400..0x2680 in mode and range order.
            blob = subprocess.check_output([exe])
            self.assertEqual(len(blob), 20 * 162 * 4)
            self.assertEqual(
                hashlib.sha256(blob).hexdigest(),
                "988e678571b1ae43cb890f511a5159157d154704b6d4e6c463f03c8df92e6b56",
            )

    @unittest.skipUnless(MEDIA.is_dir(), "run make prepare for Linux sources")
    def test_gk6323(self) -> None:
        """Check ZME limits and field history including cadence lock and replay."""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "types.h").write_text(
                definitions(
                    ".h",
                    "struct histb_vpss_pq_settings {",
                    "struct histb_vpss_field {",
                    "struct histb_vpss_dei_frame {",
                )
                + definitions(
                    "-internal.h",
                    "enum histb_vpss_mcdi_pass {",
                    "#define HISTB_VPSS_ZME_MAX_REDUCTION",
                    "#define GK6323_VPSS_ZME_MAX_OUT_WIDTH",
                )
                + definitions(
                    "-m2m.c",
                    "enum histb_vpss_dei_mode {",
                    "struct histb_vpss_dei_surface {",
                )
            )
            (work / "functions.h").write_text(
                definitions("-core.c", "bool histb_vpss_cv200_scale_valid(")
                + definitions("-gk6323.c", "bool histb_vpss_gk6323_scale_valid(")
                + definitions(
                    "-mcdi.c",
                    "#define GK6323_MCDI_DEI_CTRL",
                    "static bool histb_vpss_ifmd_consecutive(",
                    "static bool histb_vpss_ifmd_prepare(",
                )
                + definitions("-m2m.c", "static int histb_vpss_m2m_deinterlace(")
            )
            exe = work / "vpss"
            subprocess.run(
                [
                    "cc",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-I",
                    tmp,
                    "-I",
                    str(MEDIA),
                    str(Path(__file__).with_name("vpss_mock.c")),
                    "-o",
                    str(exe),
                ],
                check=True,
            )
            subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    unittest.main()
