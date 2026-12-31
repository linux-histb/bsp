# SPDX-License-Identifier: GPL-2.0-only
"""Host unit tests for gk-vdec-stateful.c V4L2 DRC, STREAMOFF and EOS contracts."""

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sources import host_source

TOP = Path(__file__).resolve().parents[1]
MOCK = TOP / "tests/vdec_stateful_mock.c"
SOURCE = host_source(
    "linux", "drivers/media/platform/hisilicon/gk-vdec/gk-vdec-stateful.c"
)
VDEC_DIR = SOURCE.parent


def _extract(filename: str, *names: str) -> str:
    code = (VDEC_DIR / filename).read_text()
    helpers = []
    for name in names:
        start = code.index(name)
        end = code.index("\n}", start) + 2
        helpers.append(code[start:end] + (";" if name.startswith("struct ") else ""))
    return "\n\n".join(helpers)


def _codec_helpers() -> str:
    """Compile the same DPB and drain functions as the decoder with mocked DMA."""
    helpers = []

    def include(filename: str, *names: str) -> None:
        helpers.append(_extract(filename, *names))

    helpers.extend(
        line
        for line in (VDEC_DIR / "gk-vdec.h").read_text().splitlines()
        if line.startswith(
            (
                "#define GK_WRAP_RESET_",
                "#define GK_VDEC_DEFAULT_",
                "#define GK_VDEC_MIN_",
                "#define GK_VDEC_MAX_",
                "#define GK_VDEC_STREAM_GUARD",
                "#define GK_VDEC_HFBC_PIX_THRESH",
            )
        )
    )
    for direction in ("out", "cap"):
        name = f"const u32 gk_vdec_{direction}_formats[]"
        helpers.append(_extract("gk-vdec-core.c", name) + ";")
    include(
        "gk-vdec-avs2.c",
        "u8 gk_vdec_avs2_bit_depth(",
        "void gk_vdec_avs2_try_cap_fmt(",
        "void gk_vdec_avs2_s_cap_fmt(",
    )
    include(
        "gk-vdec.h",
        "static inline u8 gk_vdec_hevc_bit_depth(",
        "static inline u8 gk_vdec_vp9_bit_depth(",
    )
    include(
        "gk-vdec-core.c",
        "bool gk_vdec_src_is_stateful(",
        "static u32 gk_vdec_depth_ctrl_id(",
        "bool gk_vdec_can_hfbc(",
        "static bool gk_vdec_force_linear_output(",
        "bool gk_vdec_want_hfbc(",
        "bool gk_vdec_src_mb_aligned(",
        "void gk_vdec_fill_out_fmt(",
        "void gk_vdec_fill_cap_fmt(",
        "static u8 gk_vdec_ctrl_depth(",
        "u8 gk_vdec_cap_bit_depth(",
        "static int gk_vdec_s_ctrl(",
    )
    helpers.append(
        _extract("gk-vdec-core.c", "bool gk_vdec_want_linear(").replace(
            "u32 width, u32 height,",
            "u32 width __attribute__((unused)), u32 height __attribute__((unused)),",
        )
    )
    include("gk-vdec.h", "static inline bool gk_vdec_ref_valid(")
    include("gk-vdec-mem.c", "struct gk_vdec_frame_buf *gk_vdec_find_ref_by_ts(")
    include("gk-vdec-hw.c", "int gk_vdec_hw_recover(")
    include(
        "gk-vdec-hevc.c",
        "static int gk_hevc_plan_apc(",
        "struct gk_hevc_pic_cfg {",
        "static u32 gk_hevc_recon_height(",
    )
    include(
        "gk-vdec-mdma.c",
        "static void gk_vdec_mdma_write_hdr(",
        "int gk_vdec_mdma_repair(",
    )
    include("gk-vdec.h", "static inline void gk_vdec_use_ref(")
    include(
        "gk-vdec-avs.c",
        "struct gk_avs_ref {",
        "struct gk_avs_pic_cfg {",
        "static int gk_avs_resolve_ref(",
        "static int gk_avs_build_refs(",
    )
    include(
        "gk-vdec-vp9.c",
        "struct gk_vp9_pic_cfg {",
        "void gk_vdec_vp9_commit_state(",
    )
    include("gk-vdec-h264.c", "int gk_vdec_h264_finish_held(")
    include(
        "gk-vdec-v4l2.c",
        "static int gk_vdec_buf_prepare(",
        "static void gk_vdec_h264_boundary(",
        "static int gk_vdec_dqbuf(",
    )
    include(
        "gk-vdec-vp6.c",
        "struct gk_vdec_vp6 {",
        "static void gk_vp6_free_surface(",
        "static void gk_vp6_free_surfaces(",
        "static int gk_vp6_copy_source(",
        "static int gk_vp6_stage(",
        "struct gk_vp6_geom_cb_ctx {",
        "static void gk_vp6_on_geom_change(",
        "static void gk_vp6_set_geometry(",
        "static void gk_vp6_emit(",
        "int gk_vdec_vp6_job_ready(",
        "void gk_vdec_vp6_device_run(",
    )
    # Use the complete MPEG-1 parser and DPB, stopping before the DMA encoders.
    mpeg1 = (VDEC_DIR.parent / "histb-vdec-mpeg1.c").read_text()
    start = mpeg1.index("static const u8 zigzag[")
    end = mpeg1.index("void histb_v5r6_encode_mpeg2_picture(")
    helpers.append(mpeg1[start:end])
    include(
        "gk-vdec-mpeg1.c",
        "struct gk_vdec_mpeg1 {",
        "static void gk_mpeg1_free_surface(",
        "static void gk_mpeg1_free_surfaces(",
        "static int gk_mpeg1_copy_source(",
        "static void gk_mpeg1_update_format(",
        "static bool gk_mpeg1_end_drain(",
        "static void gk_mpeg1_emit(",
        "int gk_vdec_mpeg1_start_streaming(",
        "void gk_vdec_mpeg1_stop_streaming(",
        "int gk_vdec_mpeg1_job_ready(",
        "static int gk_mpeg1_parse_source(",
        "void gk_vdec_mpeg1_device_run(",
    )
    include(
        "../histb-vdec-mpeg4.c",
        "static void mpeg4_zero(",
        "int histb_mpeg4_plan_display(",
        "int histb_mpeg4_plan_drain(",
    )
    include(
        "gk-vdec-mpeg4.c",
        "struct gk_mpeg4_output {",
        "struct gk_vdec_mpeg4 {",
        "static void gk_mpeg4_free_surface(",
        "static void gk_mpeg4_free_surfaces(",
        "static void gk_mpeg4_clear_anchors_locked(",
        "static void gk_mpeg4_on_geom_change(",
        "static void gk_mpeg4_update_format(",
        "static int gk_mpeg4_find_slot(",
        "static void gk_mpeg4_queue_output(",
        "static bool gk_mpeg4_end_drain(",
        "static void gk_mpeg4_emit(",
        "static int gk_mpeg4_plan_decode_output(",
        "int gk_vdec_mpeg4_job_ready(",
    )
    helpers.append('#include "gk-vdec-avs2-parse.c"')
    include(
        "gk-vdec-avs2.c",
        "static void gk_avs2_free_slot_buf(",
        "static void gk_avs2_free_all_surfaces(",
        "int gk_vdec_avs2_start_streaming(",
        "void gk_vdec_avs2_stop_streaming(",
        "int gk_vdec_avs2_job_ready(",
        "static void gk_avs2_on_geom_change(",
        "static void gk_avs2_apply_seq_format(",
        "static void gk_avs2_commit_pending_seq(",
        "static int gk_avs2_parse_source(",
        "static bool gk_avs2_end_drain(",
        "static void gk_avs2_emit(",
    )
    helpers.append('#include "../histb-vdec-vc1.c"')
    include(
        "gk-vdec-vc1-v4l2.c",
        "int gk_vc1_result_to_errno(",
        "bool gk_vc1_slot_busy(",
        "int gk_vc1_alloc_slot(",
        "void gk_vc1_queue_display(",
        "bool gk_vc1_dims_valid(",
        "void gk_vc1_set_geometry(",
        "int gk_vc1_stage_bpd(",
        "int gk_vc1_stage_slices(",
        "int gk_vc1_copy_source(",
        "int gk_vdec_vc1_job_ready(",
    )
    include(
        "gk-vdec-vc1.c",
        "int gk_vc1_open_view(",
        "void gk_vc1_close_view(",
        "static int gk_vc1_parse_picture_unit(",
        "static int gk_vc1_parse_slice_unit(",
        "static int gk_vc1_parse_field_picture_unit(",
        "static int gk_vc1_parse_field_slice_unit(",
        "static int gk_vc1_handle_adv_entry_point(",
        "static bool gk_vc1_end_drain(",
        "static void gk_vc1_finish_picture(",
        "static void gk_vc1_emit_one(",
        "static int gk_vc1_decode_adv_au(",
        "void gk_vdec_vc1_device_run(",
    )
    for codec in ("avs2", "mpeg1", "mpeg4", "vc1", "vp6"):
        suffix = "-v4l2" if codec == "vc1" else ""
        include(f"gk-vdec-{codec}{suffix}.c", f"bool gk_vdec_{codec}_get_display_size(")
    helpers.append(
        _extract(
            "gk-vdec-v4l2.c",
            "static int gk_vdec_enum_fmt_cap(",
            "static int gk_vdec_g_fmt(",
            "static int gk_vdec_try_fmt(",
            "static int gk_vdec_s_fmt(",
            "static int gk_vdec_g_selection(",
        ).replace("void *priv,", "void *priv __attribute__((unused)),")
    )
    return "\n\n".join(helpers)


class VdecStatefulContractTest(unittest.TestCase):
    """Exercise gk-vdec-stateful.c V4L2 DRC, STREAMOFF and EOS invariants."""

    @unittest.skipUnless(SOURCE.is_file(), "run make prepare for Linux sources")
    def test_request_parameters(self) -> None:
        """Exercise per-sequence and per-picture request fields in decode order."""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            core = (VDEC_DIR / "gk-vdec-core.c").read_text()
            controls = core.split("static int gk_vdec_validate_ctrls(", 1)[1]
            body = controls.split("case V4L2_PIX_FMT_H264_MVC:", 1)[1]
            (work / "h264-validation.inc").write_text(
                body.split("case V4L2_PIX_FMT_HEVC_SLICE:", 1)[0]
            )
            header = (VDEC_DIR / "gk-vdec.h").read_text()
            limit = next(
                s
                for s in header.splitlines()
                if s.startswith("#define GK_VDEC_HEVC_MAX_SLICES")
            )
            (work / "hevc-validation.inc").write_text(
                limit
                + "\n"
                + _extract("gk-vdec.h", "static inline u8 gk_vdec_hevc_bit_depth(")
                + "\n"
                + _extract("gk-vdec-core.c", "static int gk_vdec_validate_hevc(")
            )
            for codec, end in (
                ("h264", "if (sps->bit_depth_luma_minus8"),
                ("hevc", "ten_bit = (sps->"),
            ):
                run = _extract(f"gk-vdec-{codec}.c", f"int gk_vdec_{codec}_run(")
                start = run.index("decode = gk_vdec_find_ctrl_data(")
                (work / f"{codec}-params.inc").write_text(
                    run[start : run.index(end, start)]
                )
            exe = work / "requests"
            subprocess.run(
                [
                    "cc",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-O2",
                    "-I",
                    tmp,
                    Path(__file__).with_name("vdec_requests.c"),
                    "-o",
                    exe,
                ],
                check=True,
            )
            subprocess.run([exe], check=True)

    @unittest.skipUnless(SOURCE.is_file(), "run make prepare for Linux sources")
    def test_pixel_format_descriptions_fit(self) -> None:
        """v4l_enum_fmt warns if description[32] cannot hold the trailing NUL."""
        source = host_source("linux", "drivers/media/v4l2-core/v4l2-ioctl.c")
        descriptions = dict(
            re.findall(
                r'case (V4L2_PIX_FMT_\w+):\s*descr\s*=\s*"([^"]*)"',
                source.read_text(),
            )
        )
        self.assertIn("V4L2_PIX_FMT_HISTB_TILED_10", descriptions)
        for fourcc, description in descriptions.items():
            self.assertLess(len(description.encode()), 32, fourcc)

    @unittest.skipUnless(SOURCE.is_file(), "run make prepare for Linux sources")
    def test_stateful_state_machine(self) -> None:
        """Compile and run the host C harness against production gk-vdec-stateful.c."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            inc = tmp_path / "inc"
            (inc / "media").mkdir(parents=True)
            (inc / "linux").mkdir()
            uapi = host_source("linux", "include/uapi/linux")
            for name in ("videodev2.h", "v4l2-common.h", "v4l2-controls.h"):
                (inc / "linux" / name).write_bytes((uapi / name).read_bytes())
            (inc / "linux/export.h").write_text("#define EXPORT_SYMBOL_GPL(name)\n")
            (inc / "linux/compiler.h").write_text("#define __user\n")
            for hdr in (
                "linux/bitops.h",
                "linux/minmax.h",
                "linux/mutex.h",
                "media/v4l2-event.h",
                "media/v4l2-mem2mem.h",
                "media/videobuf2-v4l2.h",
                "gk-vdec.h",
            ):
                (inc / hdr).write_text("/* host mock stub */\n")
            (inc / "vdec-layout.inc").write_text(
                host_source("linux", "include/media/gk-vdh.h").read_text()
                + _extract(
                    "gk-vdec.h",
                    "struct gk_vdec_avs_meta {",
                    "static inline size_t gk_vdec_recon_size(",
                )
            )
            ctx = _extract("gk-vdec.h", "struct gk_vdec_ctx {")
            (inc / "vp9-state.inc").write_text(
                "\n".join(re.findall(r"^.*\bvp9_.*;", ctx, re.MULTILINE))
            )
            # Run the real reference and layout checks up to bitstream DMA setup.
            for codec, start in (
                ("avs", "cfg.is_anchor ="),
                ("vp9", "cfg.key_frame ="),
            ):
                run = _extract(f"gk-vdec-{codec}.c", f"int gk_vdec_{codec}_run(")
                layout = run[run.index(start) : run.index("src_cpu = vb2_plane_vaddr")]
                if codec == "vp9":
                    # Stage the real eight-slot refresh mask after the mocked decode.
                    layout += run[
                        run.index("if (cfg.key_frame) {") : run.index("frame->ref_ts =")
                    ]
                (inc / f"{codec}-layout.inc").write_text(layout)
            (inc / "vdec-queue.inc").write_text(
                _extract("gk-vdec-v4l2.c", "bool gk_vdec_queue_fits(")
                + "\n\n"
                + _extract("gk-vdec-core.c", "void gk_vdec_complete_empty_last(")
            )
            (inc / "vdec-codec.inc").write_text(_codec_helpers())
            exe = tmp_path / "vdec_stateful_mock"
            subprocess.run(
                [
                    "cc",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-I",
                    str(inc),
                    "-I",
                    str(VDEC_DIR),
                    str(MOCK),
                    "-o",
                    str(exe),
                ],
                check=True,
            )
            res = subprocess.run([str(exe)], check=True, capture_output=True, text=True)
            self.assertIn("ALL 5 TEST GROUPS PASSED", res.stdout)
            for case in (
                "streamon-parse-first",
                "streamon-parse-first-prealloc",
                "streamon-latch-first",
                "streamon-latch-first-late-qbuf",
                "vp6",
                "vp6-late-qbuf",
                "vp6-instant-start",
                "vp6-instant-start-stop",
                "vp6-geometry-failure",
                "hevc-cap-depth",
                "vp9-cap-depth",
                "geometry-hevc",
                "geometry-vp9",
                "geometry-h264",
                "geometry-stateful",
                "reference-layout",
                "hevc-linear",
                "vp9-linear-refresh",
                "avs-inter-refs",
                "output-zero-bytesused",
                "mpeg1",
                "mpeg1-delayed",
                "mpeg1-seek-zero-eos",
                "mpeg1-zero-eos",
                "vp6-initial",
                "mpeg1-initial",
                "stop-drc",
                "start-drc-reshape",
                "start-drc-prealloc",
                "start-drc-prealloc-seek",
                "start-drc-too-small",
                "start-drc-count",
                "start-drc-short-plane",
                "start-drc-seek",
                "start-drc-tiled",
                "start-drc-tiled-depth",
                "start-drc-depth",
                "seek-drc-compatible",
                "seek-drc-grow",
                "seek-unread-last",
                "start-unread-last",
                "seek-multiple-last",
                "seek-dequeued-last",
                "seek-capture-off",
                "reset-mask",
                "mdma-header",
                "concealment",
                "vc1-eos-standalone",
                "vc1-eos-appended",
                "vc1-eos-empty",
                "vc1-eos-sequence",
                "vc1-eos-zero",
                "vc1-field-tb",
                "vc1-field-bt",
                "h264-flush",
                "h264-timestamp",
                "stop-noop",
                "stop-empty",
                "stop-seek-eof",
                "stop-seek-grow",
                "stop-seek-grow-late",
                "stop-pending-frames",
                "stop-late-capture",
                "stop-cancel",
                "mpeg1-anchor",
                "mpeg4-anchor",
                "avs2-anchor",
                "avs2-enum-fmt",
                "avs2-seek-retained",
                "avs2-field-tb",
                "avs2-field-bt",
                "avs2-alternate",
            ):
                with self.subTest(scenario=case):
                    subprocess.run([str(exe), case], check=True)


if __name__ == "__main__":
    unittest.main()
