# SPDX-License-Identifier: GPL-2.0-only
"""Run the deployed layout, metadata and VBI packet helpers against host data."""

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sources import host_source

LINUX = host_source("linux")
VDP = LINUX / "drivers/gpu/drm/hisilicon/histb"
MEDIA = LINUX / "drivers/media/platform/hisilicon"


def extract(file: Path, *names: str) -> str:
    """Read the named driver functions, register fields and data layouts."""
    text = file.read_text()
    parts = []
    for name in names:
        start = text.index(name)
        if name.startswith("#define"):
            end = text.index("\n", start)
        else:
            end = text.index("\n}", start) + 2
            if name.startswith(("struct ", "enum ")):
                end += 1
        parts.append(text[start:end])
    return "\n".join(parts) + "\n"


@unittest.skipUnless(VDP.is_dir(), "run make prepare for Linux sources")
class MediaFormats(unittest.TestCase):
    """Exercise the Linux implementations without hardware access."""

    def test_media_layouts(self) -> None:
        """Check scanout limits, fbdev hotplug, event geometry and VBI packets."""
        jpg = MEDIA / "histb-jpgd.c"
        internal = VDP / "histb-vdp-internal.h"
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            defines = re.findall(
                r"^#define (?:GK6323_JPGD_|TTX_)\w+\s+[^\n]+",
                jpg.read_text() + (VDP / "histb-vdp-vbi.c").read_text(),
                re.M,
            )
            (work / "formats.h").write_text(
                "\n".join(defines)
                + "\n"
                + (LINUX / "include/media/gk-vdh.h").read_text()
                + extract(
                    internal,
                    "#define GK6323_PHYS_DMA_LIMIT",
                    "#define HISTB_VDP_MAX_WIDTH",
                    "#define HISTB_VDP_MAX_HEIGHT",
                    "struct histb_vdp_tile_layout {",
                    "static inline bool histb_vdp_tiled(",
                )
                + extract(
                    VDP / "histb-vdp-drv.c",
                    "#define HISTB_VDP_MAX_UPSCALE",
                    "static int histb_vdp_fbdev_probe(",
                )
                + extract(internal, "struct histb_gk6323_zme_plan {")
                + extract(
                    VDP / "histb-vdp-zme.c", "unsigned int histb_vdp_gk6323_vskip("
                )
                + extract(
                    VDP / "histb-vdp-video.c",
                    "int histb_vdp_tile_layout(",
                    "int histb_gk6323_v0_zme_plan(",
                )
                + extract(
                    VDP / "histb-vdp-vbi.c",
                    "struct gk6323_vbi_frame {",
                    "static void gk6323_vbi_format(",
                    "static int gk6323_vbi_pack(",
                )
                + extract(jpg, "static void gk6323_jpgd_reports(")
                + extract(
                    MEDIA / "histb-venc-internal.h",
                    "#define HISTB_VENC_PACKAGE_U_V",
                    "#define HISTB_VENC_PACKAGE_V_U",
                    "static inline bool histb_venc_is_packed_yuv(",
                    "static inline bool histb_venc_is_planar(",
                )
                + extract(
                    MEDIA / "histb-vpss-m2m.c",
                    "static bool histb_vpss_is_packed(",
                    "static u8 histb_vpss_packed_order(",
                )
                + extract(MEDIA / "histb-venc-core.c", "u8 histb_venc_yuv_package(")
                + extract(
                    MEDIA / "histb-venc-v4l2.c",
                    "static bool histb_venc_raw_supported(",
                    "static int histb_venc_enum_fmt(",
                ).replace("void *priv,", "void *priv __attribute__((unused)),")
            )
            for name in ("linux/histb-jpgd.h", "drm/histb_drm.h"):
                (work / Path(name).name).write_bytes(
                    (LINUX / "include/uapi" / name).read_bytes()
                )
            (work / "drm_fourcc.h").write_text(
                "#define fourcc_mod_code(v, n) ((0x7eULL << 56) | (n))\n"
            )
            exe = work / "formats"
            subprocess.run(
                [
                    "cc",
                    "-O2",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-I",
                    tmp,
                    Path(__file__).with_name("media_formats.c"),
                    "-o",
                    exe,
                ],
                check=True,
            )
            subprocess.run([exe], check=True)

    def test_graphics(self) -> None:
        """Check native TDE repeat nodes, FDR layouts, keys and BGR matrix order."""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            fields = (MEDIA / "gk-tde-internal.h").read_text()
            hdr = (VDP / "histb-vdp-hdr.c").read_text()
            defines = re.findall(
                r"^#define (?:TDE2D_|TDE_|GK6323_GHDR_GAMUT_)\w+[^\n]+",
                fields + hdr,
                re.M,
            )
            internal = VDP / "histb-vdp-internal.h"
            (work / "graphics.h").write_text(
                "\n".join(defines)
                + "\n"
                + extract(MEDIA / "gk-tde-hwc.h", "#define GK_HWC_MAX_PITCH")
                + extract(MEDIA / "gk-tde-internal.h", "struct tde_2d_packet {")
                + extract(MEDIA / "gk-tde-hwc.c", "bool tde_hwc_plane_fits(")
                + extract(
                    MEDIA / "gk-tde-2d.c",
                    "struct tde_2d_state {",
                    "static int tde_2d_prep_argb(",
                )
                + extract(internal, "enum histb_vdp_gfx_format {")
                + extract(internal, "static inline bool histb_gk6323_swap_rb(")
                + extract(
                    VDP / "histb-vdp-plane.c",
                    "bool histb_gk6323_gfx_modifier(",
                    "const struct drm_format_info *histb_gk6323_format_info(",
                )
                + extract(
                    VDP / "histb-vdp-gfx.c",
                    "static u32 histb_vdp_gfx_format(",
                    "static u32 histb_gk6323_key_rgb(",
                )
                + extract(VDP / "histb-vdp-hdr.c", "static void gk6323_ghdr_gamut(")
            )
            exe = work / "graphics"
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
                    LINUX / "include/uapi/drm",
                    Path(__file__).with_name("gk6323_graphics.c"),
                    "-o",
                    exe,
                ],
                check=True,
            )
            subprocess.run([exe], check=True)

    def test_blitter(self) -> None:
        """Exercise both V4L2 queues, PNG palette packing and SRC2 scaling."""
        v4l = MEDIA / "gk-tde-v4l2.c"
        blit = MEDIA / "gk-tde-2d.c"
        internal = MEDIA / "gk-tde-internal.h"
        hwc = MEDIA / "gk-tde-hwc.h"
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            defines = re.findall(
                r"^#define (?:TDE_|GK_HWC_)\w+[^\n]+",
                "".join(
                    p.read_text().replace("\\\n", " ")
                    for p in (internal, hwc, blit, v4l)
                ),
                re.M,
            )
            (work / "histb-tde.h").write_bytes(
                (LINUX / "include/uapi/linux/histb-tde.h").read_bytes()
            )
            (work / "blitter.h").write_text(
                "\n".join(defines)
                + "\n"
                + extract(
                    internal,
                    "struct gk_tde_yuv_format {",
                    "struct gk_tde_format {",
                    "struct tde_2d_packet {",
                    "static inline u32 tde_chroma_stride(",
                    "static inline unsigned int tde_bank(",
                )
                + extract(
                    hwc,
                    "struct gk_tde_hwc_layout {",
                    "static inline bool gk_tde_hwc_compression_layout(",
                )
                + extract(MEDIA / "gk-tde-hwc.c", "bool tde_hwc_yuv_cap_fmt(")
                + extract(
                    blit,
                    "static u32 tde_sample_step(",
                    "bool tde_scale_fits(",
                    "static void tde_resize(",
                    "struct tde_span {",
                    "static struct tde_span tde_span(",
                )
                + extract(
                    v4l, "static const struct gk_tde_yuv_format tde_yuv_formats[]"
                )
                + ";\n"
                + extract(v4l, "static const struct gk_tde_format tde_formats[]")
                + ";\n"
                + extract(
                    v4l,
                    "static const struct gk_tde_yuv_format *tde_find_yuv(",
                    "const struct gk_tde_format *tde_find_format(",
                    "static bool tde_capture_only(",
                    "static bool tde_direct_fits(",
                    "static int tde_enum_fmt(",
                    "static int tde_try_fmt(",
                )
                .replace("void *priv,", "void *priv __attribute__((unused)),")
                .replace(
                    "struct file *file,", "struct file *file __attribute__((unused)),"
                )
                + extract(MEDIA / "histb-png-core.c", "static u32 png_palette_mask(")
            )
            exe = work / "blitter"
            subprocess.run(
                [
                    "cc",
                    "-O2",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-I",
                    tmp,
                    Path(__file__).with_name("gk6323_blitter.c"),
                    "-o",
                    exe,
                ],
                check=True,
            )
            subprocess.run([exe], check=True)


if __name__ == "__main__":
    unittest.main()
