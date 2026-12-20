# SPDX-License-Identifier: GPL-2.0-only
"""ALSA routing tests with a synthetic device tree and no real devices."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dataclasses import replace

from audio_contract import check_audio_modules, check_audio_nodes
from board_plan import TOP, current

TREE = """
/dts-v1/;
/ {
    soc {
        cpu: audio-controller@f8cd0000 {
            hisilicon,tx-channel = <1>;
            hisilicon,spdif-tx-channel = <0>;
            hisilicon,spdif-tx-pad = <0>;
        };
        hdmi: hdmi@f8ce0000 {};
        syscon@f8a20000 {
            dac: audio-codec@110 {
                phandle = <19>;
                compatible = "goke,gk6323v100c-tianlai-codec",
                             "hisilicon,hi3798mv310-tianlai-codec";
                status = "okay";
                reg = <0x110 4 0x114 4 0x160 4 0x164 4>;
            };
        };
    };
    sound {
        simple-audio-card,name = "HiSTB";
        simple-audio-card,dai-link@0 {
            reg = <0>;
            cpu { sound-dai = <&cpu 2>; };
            codec { sound-dai = <&hdmi>; };
        };
        simple-audio-card,dai-link@1 {
            reg = <1>;
            cpu { sound-dai = <&cpu 0>; };
            codec { sound-dai = <&dac>; };
        };
    };
};
"""


class Audio(unittest.TestCase):
    """Check both HiSTB playback paths."""

    def test_device_tree(self) -> None:
        """Reject switched links, the wrong transmitter and truncated DAC ranges."""
        with tempfile.TemporaryDirectory() as tmp:
            dtb = Path(tmp) / "test.dtb"

            def build(text: str) -> None:
                subprocess.run(
                    ["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", dtb],
                    input=text,
                    text=True,
                    check=True,
                )

            board = "HiSTB"
            data = TREE
            build(data)
            check_audio_nodes(dtb, board)
            for source, bad in (
                ("tx-channel = <1>", "tx-channel = <0>"),
                ("&cpu 2", "&cpu 1"),
                ("&dac", "&hdmi"),
                ("0x164 4", ""),
                ("spdif-tx-pad = <0>", "spdif-tx-pad = <1>"),
            ):
                with (
                    self.subTest(var=source),
                    self.assertRaises((ValueError, subprocess.CalledProcessError)),
                ):
                    build(data.replace(source, bad))
                    check_audio_nodes(dtb, board)
            hdmi_only = replace(
                current(), board={**current().board, "audio_links": ["hdmi:2"]}
            )
            hdmi_tree = """
            /dts-v1/;
            / {
                soc {
                    cpu: audio-controller@f8cd0000 {
                        hisilicon,spdif-tx-channel = <0>;
                        hisilicon,spdif-tx-pad = <0>;
                    };
                    hdmi: hdmi@f8ce0000 {};
                };
                sound {
                    simple-audio-card,name = "HDMIOnly";
                    simple-audio-card,dai-link@0 {
                        reg = <0>;
                        cpu { sound-dai = <&cpu 2>; };
                        codec { sound-dai = <&hdmi>; };
                    };
                };
            };
            """
            build(hdmi_tree)
            check_audio_nodes(dtb, "HDMIOnly", hdmi_only)

    def test_modules(self) -> None:
        """Refuse missing drivers, controls or alias rows."""
        files = {
            "modules.alias": b"alias of:N*T*Cgoke,gk6323v100c-aiao hi3798cv200_aiao\n"
            b"alias of:N*T*Cgoke,gk6323v100c-tianlai-codec "
            b"snd_soc_hi3798cv200_tianlai\n",
            "sound/hi3798cv200-aiao.ko": b"DAC Playback Volume",
            "sound/snd-soc-hi3798cv200-tianlai.ko": b"DAC Playback Switch",
        }
        check_audio_modules(files)
        for key in files:
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_audio_modules(files | {key: b""})

    def test_aliases(self) -> None:
        """Keep native hardware endpoints distinct from automatic converters."""
        data = (TOP / current().directory / "overlay/etc/asound.conf").read_text()
        flat = " ".join(data.split())
        for n, name in enumerate(("hdmi", "analog")):
            self.assertIn(f"pcm.{name}_hw {{ type hw card 0 device {n} }}", flat)
            key = "!hdmi" if n == 0 else name
            self.assertIn(f'pcm.{key} {{ type plug slave.pcm "{name}_hw" }}', flat)
        self.assertIn('pcm.!default "hdmi"', flat)
        self.assertIn("ctl.!default { type hw card 0 }", flat)
        self.assertIn(
            "alsa-utils", (TOP / "rootfs/packages/base.list").read_text().splitlines()
        )
