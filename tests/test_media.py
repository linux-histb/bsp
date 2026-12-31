# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the DMA pool, device and module contracts without board access."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dataclasses import replace

from board_plan import current
from media_contract import check_media_modules, check_media_nodes
from sources import host_source

BINDINGS = (
    ("gpu@f9200000", "mali", "lima"),
    ("display-controller@f8cc0000", "vdp", "histb-vdp"),
    ("hdmi@f8ce0000", "hdmi", "histb-hdmi-mv310"),
    ("video-decoder@f8c30000", "vdec", "gk-vdec"),
    ("video-post-processing@f8cb0000", "vpss", "histb-vpss"),
    ("video-codec@f8c80000", "venc", "histb-venc"),
    ("jpeg-decoder@f8c40000", "jpgd", "histb-jpgd"),
    ("png-decoder@f8c70000", "png", "histb-png"),
)


def tree() -> str:
    """Construct a minimal board with the shared media pool."""
    nodes = []
    for path, device, _ in BINDINGS:
        compat = f'"goke,gk6323v100c-{device}"'
        if device == "mali":
            compat += ', "arm,mali-450"'
        region = (
            "memory-region = <&pool>;" if device in {"vdec", "vpss", "venc"} else ""
        )
        nodes.append(f"""{path} {{
            compatible = {compat};
            status = "okay";
            reg = <0 0x{path.split("@")[1]} 0 0x1000>;
            {region}
        }};""")
    return (
        """/dts-v1/;
/ {
    reserved-memory {
        pool: media-smmu@28000000 {
            compatible = "shared-dma-pool";
            reg = <0 0x28000000 0 0x18000000>;
            reusable;
            linux,cma-default;
        };
    };
    soc {
    """
        + "\n".join(nodes)
        + "}; };"
    )


class Media(unittest.TestCase):
    """Validate HiSTB media devices."""

    def run_vdp(self, driver: str, test: str, stubs: tuple[str, ...] = ()) -> None:
        """Compile a display probe with the selected Linux source."""
        src = host_source("linux", f"drivers/gpu/drm/hisilicon/histb/{driver}")
        if not src.is_file():
            self.skipTest("run make prepare for Linux sources")
        with tempfile.TemporaryDirectory() as tmp:
            args = ["cc", "-O2", "-Wall", "-Wextra", "-Werror", "-I", str(src.parent)]
            if stubs:
                # The probe provides kernel helpers and includes the driver.
                include = Path(tmp) / "linux"
                include.mkdir()
                for name in stubs:
                    (include / f"{name}.h").touch()
                args.extend(["-I", tmp])
            else:
                args.append(str(src))
            exe = Path(tmp) / "probe"
            subprocess.run(
                [*args, str(Path(__file__).with_name(test)), "-o", str(exe)], check=True
            )
            subprocess.run([str(exe)], check=True)

    def test_wbc_csc(self) -> None:
        """Check filter loading and writeback levels in the hardware registers."""
        self.run_vdp("histb-vdp-pq-wbc.c", "wbc_csc.c")

    def test_vdp_zme(self) -> None:
        """Check V0 line selection, phase, gain and the separate CV200 layout."""
        self.run_vdp("histb-vdp-zme.c", "vdp_zme.c", ("math64", "unaligned"))

    def test_nodes(self) -> None:
        """Reject a high pool, wrong DMA owner, missing flag or disabled engine."""
        with tempfile.TemporaryDirectory() as tmp:
            dtb = Path(tmp) / "board.dtb"

            def check(data: str) -> None:
                subprocess.run(
                    ["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", dtb],
                    input=data,
                    text=True,
                    check=True,
                )
                check_media_nodes(dtb)

            data = tree()
            check(data)
            for old, new in (
                ("0x28000000", "0x30000000"),
                ("0x18000000", "0x18001000"),
                ("reusable;", "no-map;"),
                ("linux,cma-default;", ""),
                ("<&pool>", "<99>"),
                ("arm,mali-450", "arm,mali-400"),
                ("0xf8cb0000", "0xf8cc0000"),
            ):
                with self.subTest(key=old), self.assertRaises(ValueError):
                    check(data.replace(old, new, 1))
            for path, _, _ in BINDINGS:
                head, tail = data.split(path)
                with self.subTest(node=path), self.assertRaises(ValueError):
                    check(head + path + tail.replace("okay", "disabled", 1))
            alt_plan = replace(
                current(),
                board={
                    **current().board,
                    "media_pool": "/reserved-memory/media-smmu@30000000",
                    "cma_base": 0x30000000,
                    "cma_size": 0x10000000,
                },
            )
            alt_data = data.replace("28000000", "30000000").replace(
                "0x18000000", "0x10000000"
            )
            subprocess.run(
                ["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", dtb],
                input=alt_data,
                text=True,
                check=True,
            )
            check_media_nodes(dtb, alt_plan)

    def test_modules(self) -> None:
        """Check aliases, helper coverage and duplicate module detection."""
        modules = ["histb-hdmi", "histb-media-smmu"]
        aliases = []
        for _, device, module in BINDINGS:
            modules.append(module)
            match = "arm,mali-450" if device == "mali" else f"goke,gk6323v100c-{device}"
            aliases.append(f"alias of:N*T*C{match} {module.replace('-', '_')}")
        files = {f"kernel/{m}.ko": b"\x7fELF" for m in modules}
        files["modules.alias"] = "\n".join(aliases).encode()
        check_media_modules(files)
        for key in files:
            with self.subTest(module=key), self.assertRaises(ValueError):
                check_media_modules(files | {key: b""})
        with self.assertRaises(ValueError):
            check_media_modules(files | {"extra/lima.ko": b"\x7fELF"})
