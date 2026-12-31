# SPDX-License-Identifier: GPL-2.0-only
"""Check V500 command, bitstream and rate-control paths with recorded inputs."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sources import host_source

MEDIA = host_source("linux", "drivers/media/platform/hisilicon/histb-venc-rc.c").parent

HEADERS = {
    "types": """
#include <stdbool.h>
#include <stdint.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef int32_t s32;
typedef int64_t s64;
""",
    "kernel": "#define DIV_ROUND_UP_ULL(n,d) (((n) + (d) - 1) / (d))",
    "limits": "#define U32_MAX UINT32_MAX\n#define U64_MAX UINT64_MAX",
    "math64": """
#define div_u64(n,d) ((uint64_t)(n) / (uint32_t)(d))
#define div64_u64(n,d) ((uint64_t)(n) / (uint64_t)(d))
#define div64_s64(n,d) ((int64_t)(n) / (int64_t)(d))
#define mul_u64_u32_div(n,m,d) ((uint64_t)((__uint128_t)(n) * (m) / (d)))
""",
    "minmax": """
#define min(a,b) ((a) < (b) ? (a) : (b))
#define max(a,b) ((a) > (b) ? (a) : (b))
#define min_t(t,a,b) min((t)(a),(t)(b))
#define max_t(t,a,b) max((t)(a),(t)(b))
#define clamp(x,l,h) min(max(x,l),h)
#define clamp_t(t,x,l,h) clamp((t)(x),(t)(l),(t)(h))
""",
}


@unittest.skipUnless(MEDIA.is_dir(), "run make prepare for Linux sources")
class VencTest(unittest.TestCase):
    """Check the encoder policy independently of the hardware queues."""

    def test_v500_stream(self) -> None:
        """Replay refresh, ROI, split geometry and slice completions."""
        source = (MEDIA / "histb-venc-stream.c").read_text()
        parts = []
        for header in ("histb-venc-internal.h", "histb-venc-v500-syntax.h"):
            for line in (MEDIA / header).read_text().splitlines():
                if line.startswith(
                    (
                        "#define HISTB_V500_STREAM_",
                        "#define HISTB_VENC_STREAM_META_SIZE",
                        "#define HISTB_VENC_V500_HEVC_PS_MAX_BYTES",
                    )
                ):
                    parts.append(line)
        for name in (
            "int histb_venc_v500_setup_picture(",
            "static int histb_venc_v500_length(",
            "static int histb_venc_collect_v500(",
        ):
            start = source.index(name)
            parts.append(source[start : source.index("\n}", start) + 2])
        for file, marker in (
            ("histb-venc-v500.c", "void histb_v500_set_refresh("),
            ("histb-venc-v500.c", "void histb_v500_set_roi("),
            ("histb-venc-v4l2.c", "static int histb_venc_validate_roi("),
        ):
            source = (MEDIA / file).read_text()
            start = source.index(marker)
            parts.append(source[start : source.index("\n}", start) + 2])
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            uapi = host_source("linux", "include/uapi/linux/histb-venc.h")
            (work / "histb-venc.h").write_bytes(uapi.read_bytes())
            header = (MEDIA / "histb-venc-v500.h").read_text()
            start = header.index("struct histb_v500_refresh {")
            (work / "refresh.h").write_text(
                header[start : header.index("};", start) + 2] + "\n"
            )
            (work / "stream.h").write_text("\n".join(parts) + "\n")
            self._compile_case(work, "venc_stream")

    def test_v500_b_frames(self) -> None:
        """Check HEVC display order, prediction and the retry path."""
        internal = (MEDIA / "histb-venc-internal.h").read_text()
        body = (MEDIA / "histb-venc-bframe.c").read_text()
        start = internal.index("enum histb_venc_order {")
        order = internal[start : internal.index("};", start) + 2]
        start = internal.index("static inline bool histb_venc_is_b(")
        functions = internal[
            start : internal.index("bool histb_venc_pair_ready(", start)
        ]
        functions += "\n" + body[body.index("void histb_venc_finish_order(") :]
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            inc = work / "linux"
            inc.mkdir()
            (inc / "types.h").write_text(
                "#pragma once\n#include <stddef.h>\n" + HEADERS["types"]
            )
            (inc / "bitops.h").write_text("#define fls(v) (32U - __builtin_clz(v))\n")
            (inc / "kernel.h").write_text(
                "#define ALIGN(n,a) (((n)+(a)-1)&~((a)-1))\n"
                "#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))\n"
            )
            (work / "order.h").write_text(order + "\n")
            (work / "predict.h").write_text(functions)
            self._compile_case(work, "venc_bframe", "histb-venc-v500-syntax.c")

    def test_v500_rate_control(self) -> None:
        """Check codec-specific counters, budget thresholds and a shared RC token."""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            inc = work / "linux"
            inc.mkdir()
            for name, defs in HEADERS.items():
                (inc / f"{name}.h").write_text("#pragma once\n" + defs + "\n")
            self._compile_case(
                work, "venc_rc", "histb-venc-rc.c", "histb-venc-avbr-policy.c"
            )

    @staticmethod
    def _compile_case(work: Path, name: str, *sources: str) -> None:
        exe = work / name
        subprocess.run(
            [
                "cc",
                "-O2",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-I",
                work,
                "-I",
                MEDIA,
                *(MEDIA / file for file in sources),
                Path(__file__).with_name(name + ".c"),
                "-o",
                exe,
            ],
            check=True,
        )
        subprocess.run([exe], check=True)


if __name__ == "__main__":
    unittest.main()
