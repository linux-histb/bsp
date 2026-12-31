# SPDX-License-Identifier: GPL-2.0-only
"""Resolve heterogeneous synthetic boards together, using only temporary files."""

import copy
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zlib
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rootfs"))
import bundle
from assemble_p5 import configure
from board_plan import (
    LOCK,
    MIB,
    TOP,
    Plan,
    current,
    impacted_boards,
    resolve,
    verified_boards,
)
from bootargs_tool import bootargs, command, decode, encode, parts, simulate
from compile_board import standby
from flash_plan import check_daily, make
from hwconfig_tool import encode as identity
from image_contract import check_performance, unwrap, validate_memory
from layout_header import header, shell_layout
from package import artifact_names, boot_bytes, check_nodes, verify_boot
from peripheral_contract import storage_tier
from snapshot import inputs
from sources import checkout_name, component, git, host_source, prepare
from uboot_donor import default_donor
from uboot_donor import package as donor_image


def change(path: Path, **fields: object) -> None:
    """Change flat TOML keys in a disposable fixture."""
    text = path.read_text()
    for key, value in fields.items():
        text, n = re.subn(
            rf"^{key} = (?:\[\n[\s\S]*?^\]|.*)",
            f"{key} = {json.dumps(value)}",
            text,
            flags=re.M,
        )
        if n != 1:
            raise AssertionError(key)
    path.write_text(text)


def sectors(identity_format: str = "histb-v1") -> str:
    """Synthetic geometry only. No values are a production partition recipe."""
    rows = []
    start = 0
    tail = 0
    for i in range(1, 26):
        size = {2: 1024, 3: 1024, 15: 40960, 25: 4194304}.get(i, 2048)
        if i == 15:
            tail = start + 30720
        rows.append(f"""[[partitions]]
index = "p{i}"
name = "slot{i}"
start_lba = {start}
num_sectors = {size}
""")
        start += size
    return f"""kind = "emmc-sectors-v1"
sector_size = 512
min_sectors = {start}
kernel_partition = "p15"
kernel_window_bytes = {15 * MIB}
root_partition = 25
identity_partition = 17
identity_offset = 4096
identity_format = "{identity_format}"
env_format = "none"
outer_container = "android-v1-16k"
inner_load = 0x01ffffc0
daily_file = "daily.img"
usb_file = "RAM.IMG"
root_label = "SYNTH_ROOT"
protected_ranges = [
 {{ start_lba = {tail}, num_sectors = 10240 }},
 {{ start_lba = {tail + 10240 - 128}, num_sectors = 128 }},
]
""" + "".join(rows)


def image(plan: Plan) -> bytes:
    """Pack a real minimal DT and an inert payload for host verification."""
    board = plan.board
    initrd = plan.soc["initrd"]
    init = (
        f"linux,initrd-start = <0 {initrd}>; linux,initrd-end = <0 {initrd + 8}>;"
        if board["allow_daily_initrd"]
        else ""
    )
    tree = f'''/dts-v1/;
/ {{
 compatible = {", ".join(map(json.dumps, board["compatible"]))};
 chosen {{
   histb,board = "{board["board"]}";
   bootargs = "{bootargs(plan)}";
   {init}
 }};
}};
'''
    dtb = subprocess.check_output(["dtc", "-q", "-O", "dtb"], input=tree.encode())
    raw = bytes(64) + dtb + bytes(8)
    payload = boot_bytes(raw, "Linux-" + board["release"], plan)
    verify_boot(payload, raw, plan=plan)
    return payload


class Isolation(unittest.TestCase):
    """Run all fixture plans in one interpreter without changing the checkout."""

    def setUp(self) -> None:
        """Copy the verified reference and vary board, layout and SoC separately."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(TOP / "boards", self.root / "boards")
        shutil.copytree(TOP / "boot", self.root / "boot")
        base = current()
        self.ref = base
        self.example = self.clone("example", "other-board")
        (self.example / "layout.toml").write_text(sectors("binary-v1"))
        change(
            self.example / "board.toml",
            uboot_defconfig="",
            external_modules=[],
            rc_map="",
            rescue_modules=[
                m for m in base.board["rescue_modules"] if m != base.board["rc_map"]
            ],
            compatible=["example,other-board", base.board["compatible"][-1]],
            release="6.18.68-other-board",
            root_args="root=/dev/mmcblk0p25 rdinit=/init rootwait rw",
            allow_daily_initrd=True,
            maturity="verified",
        )
        digest = resolve("other-board", self.root).policy_digest
        (self.example / "flash-policy.toml").write_text(
            f'[approved]\nother-board = "{digest}"\n'
        )
        change(self.example / "board.toml", flash_enabled=True)
        (self.example / "docs").mkdir(exist_ok=True)
        (self.example / "docs/board.svg").write_text("<svg/>\n")
        self.renamed = self.clone("vendorx", "renamed-box")
        self.sector = self.clone("fixture", "sector-box")
        self.other = self.clone("fixture", "other-soc")
        (self.sector / "layout.toml").write_text(sectors())
        change(
            self.sector / "board.toml",
            uboot_defconfig="",
            external_modules=[],
            rc_map="",
            rescue_modules=[
                m for m in base.board["rescue_modules"] if m != base.board["rc_map"]
            ],
            compatible=["fixture,receiver", base.board["compatible"][-1]],
            root_args="root=/dev/mmcblk0p25 rdinit=/init rootwait rw",
            allow_daily_initrd=True,
            led_lines=["5:4:on", "5:0:off", "4:3:off"],
            led_names=["green:power", "red:status", "blue:net"],
            gpio_line_names=[*base.board["gpio_line_names"], "4:3:blue-net"],
            pmoc_wake_keys=[k ^ 0x0101 for k in base.board["pmoc_wake_keys"][:6]],
            pmoc_led_mode="retain",
        )
        soc = self.root / "boards/hisilicon/test-chip"
        soc.mkdir(parents=True)
        original = base.board
        src = (
            self.root / "boards" / original["soc_vendor"] / original["soc"] / "soc.toml"
        )
        shutil.copyfile(src, soc / "soc.toml")
        change(
            soc / "soc.toml",
            dt_vendor="hisilicon",
            chip="test-chip",
            platform="test-chip",
            aux_firmware="",
            soc_firmware=[],
            gpio_banks=["12 /soc/gpio@12340000 42"],
            emmc_node="/soc/mmc@1000",
            ir_node="",
            rng_node="",
            controllers=[],
            peripheral_properties=[],
            emmc_hs_properties=[],
        )
        change(
            self.other / "board.toml",
            soc_vendor="hisilicon",
            soc="test-chip",
            compatible=["fixture,other", "hisilicon,test-chip"],
            led_lines=[],
            led_names=[],
            gpio_line_names=["12:7:enable"],
            pmoc_led_mode="retain",
            has_trng=False,
            has_media=False,
            has_cec=False,
            audio_card="",
            audio_links=[],
            uboot_dtb_mode="embed",
            required_nodes=["/soc/mmc@1000"],
            gpio_links=[],
            node_compatibles=[],
            disabled_nodes=[],
        )

    def clone(self, vendor: str, name: str) -> Path:
        """Keep the copied write policy in place to test denial."""
        directory = self.root / "boards" / vendor / name
        shutil.copytree(TOP / self.ref.directory, directory)
        change(
            directory / "board.toml",
            board=name,
            flash_enabled=False,
            maturity="experimental",
        )
        return directory

    def plans(self) -> list[Plan]:
        """Resolve each board from its isolated TOML files."""
        return [
            resolve(d.name, self.root) for d in (self.renamed, self.sector, self.other)
        ]

    def test_isolation(self) -> None:
        """Check every cross-board pair, including an identical compatible list."""
        plans = [
            *[resolve(b, self.root) for b in verified_boards(self.root)],
            *self.plans(),
        ]
        for plan in plans:
            payload = image(plan)
            self.assertEqual(check_daily(payload, plan), plan.board["release"])
            for other in plans:
                if plan is not other:
                    with (
                        self.subTest(target=other.vendor),
                        self.assertRaises(ValueError),
                    ):
                        check_daily(payload, other)
        env_plan = next(x for x in plans if x.layout["env_format"] != "none")
        with patch.dict(os.environ, BOARD="no-such-board"):
            self.assertEqual(
                decode(encode(False, env_plan), env_plan)["bootargs"],
                bootargs(env_plan),
            )
            self.assertRaises(ValueError, encode)
        self.assertTrue(current().flash_enabled)
        all_verified = verified_boards(self.root)
        self.assertEqual(all_verified, ["cm311-5-mv033v02", "other-board"])
        self.assertEqual(impacted_boards(None, self.root), (True, all_verified))
        self.assertEqual(
            impacted_boards(
                ["README.md", "boards/example/other-board/docs/board.svg"],
                self.root,
            ),
            (False, all_verified),
        )
        self.assertEqual(
            impacted_boards(["boards/example/other-board/board.toml"], self.root),
            (True, ["other-board"]),
        )
        self.assertEqual(
            impacted_boards(["boards/cmcc/cm311-5-mv033v02/layout.toml"], self.root),
            (True, ["cm311-5-mv033v02"]),
        )
        self.assertEqual(
            impacted_boards(["boards/goke/gk6323v100c/soc.toml"], self.root),
            (True, all_verified),
        )
        self.assertEqual(
            impacted_boards(["boards/fixture/sector-box/board.toml"], self.root),
            (False, all_verified),
        )

    def test_stock_bundle(self) -> None:
        """A stock board with no environment publishes only its own files."""
        _, plan, _ = self.plans()
        work = self.root / "out" / plan.board["board"]
        dist = work / "dist"
        dist.mkdir(parents=True)
        for name in artifact_names(plan):
            (dist / name).write_text("{}")
        self.assertNotIn("bootargs.img", artifact_names(plan))
        pins = {
            "bsp": "a" * 40,
            "lock_sha256": "b" * 64,
            "build_mode": "release",
            "sources": plan.sources,
        }
        with (
            patch("bundle.verified_build", return_value=pins),
            patch("bundle.verify_dist") as verify,
        ):
            target = bundle.bundle(work, plan)
            verify.assert_called_once_with(dist, plan)
        self.assertEqual(target.name, "sector-box-aaaaaaaaaaaa.tar.zst")
        with tarfile.open(
            fileobj=io.BytesIO(subprocess.check_output(["zstd", "-dc", target]))
        ) as archive:
            self.assertEqual(
                set(archive.getnames()),
                {
                    "sector-box",
                    "sector-box/SHA256SUMS",
                    *("sector-box/" + name for name in artifact_names(plan)),
                },
            )
            self.assertIn("sector-box/daily.img", archive.getnames())
            info = json.loads(archive.extractfile("sector-box/manifest.json").read())
            self.assertNotIn("u-boot", info["sources"])
            self.assertEqual(
                info["storage"]["protected_ranges"], plan.layout["protected_ranges"]
            )
            self.assertEqual(info["storage"]["identity"]["partition"], 17)
            images = [r for r in info["files"] if "partition" in r]
            self.assertEqual(len(images), 1)
            self.assertEqual(images[0]["partition"], 15)
            self.assertEqual(images[0]["window_bytes"], 15 * MIB)
            self.assertNotIn(
                "uboot",
                json.loads(archive.extractfile("sector-box/provenance.json").read()),
            )

    def test_compile(self) -> None:
        """Build each production C consumer for the host and ARM64."""
        for plan in self.plans():
            profile = (
                self.root / plan.directory / "fragments" / plan.board["release_config"]
            )
            check_performance(plan, profile.read_text(), self.root)
            self.assertFalse(plan.flash_enabled)
            self.assertEqual(plan.board["maturity"], "experimental")
            (self.root / "layout.h").write_text(header(plan))
            for cc in ("gcc", "aarch64-linux-gnu-gcc"):
                subprocess.run(
                    [
                        cc,
                        "-Os",
                        "-Wall",
                        "-Wextra",
                        "-Werror",
                        "-I",
                        self.root,
                        TOP / "rescue/flash.c",
                        "-o",
                        self.root / "flash",
                    ],
                    check=True,
                )
            with self.assertRaisesRegex(ValueError, "authorized"):
                make(self.root / "never", "test", {}, plan=plan)
            self.assertFalse((self.root / "never").exists())

    def test_windows(self) -> None:
        """Prove exact partition indices, lengths, addresses and initrd gates."""
        renamed, plan, other = self.plans()
        self.assertEqual(other.soc["dt_vendor"], "hisilicon")
        self.assertEqual(other.board["uboot_dtb_mode"], "embed")
        self.assertNotIn("u-boot", plan.sources)
        self.assertEqual(
            "u-boot" in renamed.sources, bool(renamed.board["uboot_defconfig"])
        )
        self.assertEqual(plan.layout["load"], 0x1FFBFC0)
        self.assertEqual(plan.kernel_limit, 15 * MIB)
        self.assertEqual(plan.partition("kernel")["num_sectors"], 40960)
        self.assertEqual(len(plan.layout["partitions"]), 25)
        self.assertEqual(parts(plan).count("524288("), 2)
        self.assertIn(" 0x7800;", command(False, plan))
        self.assertEqual(plan.board["rc_map"], "")
        self.assertEqual(len(plan.board["led_lines"]), 3)
        self.assertEqual(standby(plan)[2].count(","), 5)
        self.assertIn("HISTB_PMOC_LED_MODE=0", standby(plan))
        self.assertNotEqual(standby(plan), standby(renamed))
        self.assertRaises(ValueError, encode, False, plan)
        data = image(plan)
        self.assertEqual(data[16384:], unwrap(plan, data).ljust(16384, b"\0"))
        self.assertEqual(data[:8], b"ANDROID!")
        for offset in (8, 12, 36, 40, 576, 1644, len(data) - 1):
            bad = bytearray(data)
            bad[offset] ^= 1
            with self.assertRaises(ValueError):
                check_daily(bytes(bad), plan)
        for item in (renamed, plan, other):
            kernel = bytearray(64)
            kernel[56:60] = b"ARM\x64"
            struct.pack_into("<Q", kernel, 16, len(kernel))
            blobs = {
                "arm64_image": bytes(kernel),
                "arm64_dtb": bytes.fromhex("d00dfeed00000008"),
                "arm64_bl31": b"x",
            }
            if item.board["allow_daily_initrd"]:
                self.assertRaises(ValueError, validate_memory, item, blobs, 100, False)
                blobs["rescue_ramfs"] = b"x"
            validate_memory(item, blobs, 100, False)

    def test_rejections(self) -> None:
        """Reject copied policy, unsafe extents, protected writes and stale roots."""
        change(self.renamed / "board.toml", flash_enabled=True)
        with self.assertRaisesRegex(ValueError, "flash policy"):
            resolve(self.renamed.name, self.root)
        layout = self.sector / "layout.toml"
        for old, new in (
            ('index = "p3"', 'index = "p2"'),
            ("start_lba = 2048", "start_lba = 1"),
            ("num_sectors = 1024\n", "num_sectors = -1\n"),
            (str(15 * MIB), str(16 * MIB)),
            ("root_partition = 25", "root_partition = 24"),
            ("identity_offset = 4096", "identity_offset = 1048576"),
        ):
            layout.write_text(sectors().replace(old, new, 1))
            with self.subTest(value=new), self.assertRaises(ValueError):
                resolve(self.sector.name, self.root)
        layout.write_text(sectors())
        change(self.sector / "board.toml", allow_daily_initrd=False)
        self.assertRaises(ValueError, resolve, self.sector.name, self.root)

    def test_native_and_environment(self) -> None:
        """Sparse indices never become renumbered cmdline partitions."""
        path = self.sector / "layout.toml"
        data = sectors().replace(
            'env_format = "none"',
            'env_format = "uboot-single"\nenv_partition = 2\nenv_bytes = 65536',
        )
        path.write_text(data)
        plan = resolve(self.sector.name, self.root)
        blob = encode(False, plan)
        self.assertEqual(len(blob), MIB // 2)
        self.assertEqual(decode(blob, plan)["bootcmd"], command(False, plan))
        usb_blob = encode(True, plan)
        usb_cmd = decode(usb_blob, plan)["bootcmd"]
        offset = plan.layout["inner_load"] - plan.layout["load"]
        self.assertEqual(offset, 0x4000)
        self.assertIn(f"mw.l {plan.soc['usb_buffer'] + offset:#x} 0 0x10", usb_cmd)
        self.assertIn(f"mw.l {plan.layout['inner_load']:#x} 0 0x10", usb_cmd)
        self.assertIn(f"mw.l {plan.layout['inner_load'] + 2 * MIB:#x} 0 1", usb_cmd)
        for media, outcome in (
            ("rescue", "rescue"),
            ("absent", "emmc"),
            ("bad-header", "emmc"),
            ("bad-crc", "emmc"),
            ("hang", "blocked"),
        ):
            self.assertEqual(simulate(usb_blob, media, plan), outcome)
        raw = usb_blob[4 : plan.layout["env_bytes"]].replace(
            f"mw.l {plan.layout['inner_load']:#x} 0 0x10".encode(),
            f"mw.l {plan.layout['load']:#x} 0 0x10".encode(),
        )
        bad_env = (struct.pack("<I", zlib.crc32(raw)) + raw).ljust(
            plan.layout["env_copy"], b"\0"
        )
        with self.assertRaisesRegex(ValueError, "load window not cleared"):
            simulate(bad_env, "bad-header", plan)
        path.write_text(data.replace('index = "p4"', 'index = "p99"'))
        sparse = resolve(self.sector.name, self.root)
        self.assertEqual(parts(sparse), "")
        self.assertEqual(sparse.partition("root")["index"], 25)
        self.assertIn("root=/dev/mmcblk0p25", bootargs(sparse))

    def test_closure(self) -> None:
        """Only this board can select the optional module and changed kernel."""
        lock = copy.deepcopy(LOCK)
        lock["optional_sources"]["radio"] = lock["sources"]["linux"].copy()
        file = self.sector / "board.toml"
        change(file, external_modules=["radio"])
        file.write_text(
            file.read_text()
            + f'''
[source_overrides.linux]
commit = "{"a" * 40}"
tree = "{"b" * 40}"
'''
        )
        plan = resolve(self.sector.name, self.root, lock)
        self.assertEqual(set(plan.sources), {"linux", "trusted-firmware-a", "radio"})
        self.assertNotEqual(
            checkout_name(plan, "linux"), checkout_name(self.ref, "linux")
        )
        self.assertNotEqual(self.ref.sources["linux"], plan.sources["linux"])
        with (
            patch("sources.current", return_value=plan),
            patch("sources.source_root", return_value=self.root),
            patch.dict(os.environ, HISTB_POST_BUILD="1"),
        ):
            (self.root / "linux").mkdir()
            with self.assertRaises(FileNotFoundError):
                host_source("linux")
            override = self.root / checkout_name(plan, "linux")
            override.mkdir()
            self.assertEqual(host_source("linux"), override)
        digests = inputs(plan, self.root)
        self.assertTrue(
            {"board.toml", "layout.toml", "soc.toml", "release.config", "rescue.config"}
            <= {Path(p).name for p in digests}
        )
        path = self.sector / "fragments" / plan.board["release_config"]
        path.write_text(path.read_text() + "\n")
        self.assertNotEqual(digests, inputs(plan, self.root))

    def test_overlay_and_storage(self) -> None:
        """Layer this board's overrides, then check a different SoC's eMMC path."""
        _, plan, other = self.plans()
        dest = self.sector / "overlay/etc/network/interfaces"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("fixture\n")
        stage = self.root / "stage"
        stage.mkdir()
        configure(stage, b"", plan, self.root)
        self.assertEqual((stage / "etc/network/interfaces").read_text(), "fixture\n")
        self.assertIn("LABEL=SYNTH_ROOT ", (stage / "etc/fstab").read_text())
        self.assertEqual((stage / "etc/histb-layout").read_text(), shell_layout(plan))
        self.assertIn("/dev/mmcblk0p17", shell_layout(plan))
        fw_file = stage / "usr/lib/firmware/goke/gk6323-hdcp22-mcu-8051.bin"
        self.assertTrue(fw_file.is_file())
        self.assertEqual(fw_file.stat().st_size, 17668)
        self.assertEqual(fw_file.stat().st_mode & 0o777, 0o644)
        other_stage = self.root / "other-stage"
        other_stage.mkdir()
        configure(other_stage, b"", other, self.root)
        self.assertFalse((other_stage / "usr/lib/firmware").exists())
        tree = b"""/dts-v1/;
        / { soc { mmc@1000 { status="okay"; max-frequency=<100000000>; bus-width=<8>;
            cap-mmc-highspeed; non-removable; no-sd; no-sdio; mmc-hs400-1_8v;
        }; }; };"""
        dtb = self.root / "other.dtb"
        subprocess.run(["dtc", "-q", "-O", "dtb", "-o", dtb], input=tree, check=True)
        check_nodes(dtb, other)
        self.assertEqual(storage_tier(dtb, other), "hs400")
        narrow = replace(other, board={**other.board, "emmc_bus_width": 4})
        with self.assertRaisesRegex(ValueError, "eMMC timing"):
            storage_tier(dtb, narrow)
        hs_tree = b"""/dts-v1/;
        / { soc { mmc@1000 { status="okay"; max-frequency=<50000000>; bus-width=<8>;
            cap-mmc-highspeed; non-removable; no-sd; no-sdio;
        }; }; };"""
        hs_dtb = self.root / "other-hs.dtb"
        subprocess.run(
            ["dtc", "-q", "-O", "dtb", "-o", hs_dtb], input=hs_tree, check=True
        )
        hs_plan = replace(
            other,
            board={**other.board, "emmc_mode": "highspeed", "emmc_hz": 50000000},
            soc={**other.soc, "emmc_hs_properties": ["/soc/mmc@1000 x missing 1"]},
        )
        check_nodes(hs_dtb, hs_plan)
        self.assertEqual(storage_tier(hs_dtb, hs_plan), "highspeed")

    def test_paired_update(self) -> None:
        """Refuse mixed releases and stale daily layouts before publishing a job."""
        self.addCleanup(os.umask, os.umask(0o022))
        plan = resolve("other-board", self.root)
        release = plan.board["release"]
        older = "5.10.0-" + release.partition("-")[2]
        tree = self.root / "root"
        modules = tree / "lib/modules" / release
        modules.mkdir(parents=True)
        (modules / "modules.dep").write_text("driver.ko:\n")
        (tree / "etc").mkdir()
        (tree / "sbin").mkdir()
        (tree / "sbin/init").touch(mode=0o755)
        images = {"kernel": self.root / "daily", "rootfs": self.root / "fs"}
        for version, layout, error in (
            (older, shell_layout(plan), "modules.dep"),
            (release, "stale", "histb-layout"),
            (release, shell_layout(plan), ""),
        ):
            other = replace(plan, board={**plan.board, "release": version})
            images["kernel"].write_bytes(image(other))
            (tree / "etc/histb-layout").write_text(layout)
            with images["rootfs"].open("wb") as stream:
                stream.truncate(4 * MIB)
            subprocess.run(
                [
                    "mke2fs",
                    "-q",
                    "-t",
                    "ext4",
                    "-O",
                    "^has_journal",
                    "-L",
                    plan.layout["root_label"],
                    "-d",
                    tree,
                    images["rootfs"],
                ],
                check=True,
            )
            job = self.root / ("job-" + error)
            if error:
                with self.assertRaisesRegex(ValueError, error):
                    make(job, "test", images, "FORCE_FLASH", plan=plan)
                self.assertFalse(job.exists())
            else:
                make(job, "test", images, plan=plan)
                self.assertTrue((job / "FLASH_PLAN").is_file())

    def test_protected_tail(self) -> None:
        """Exercise a simulated write against ordinary files, never a device."""
        plan = resolve("other-board", self.root)
        self.assertEqual(plan.layout["identity_format"], "binary-v1")
        candidate = self.root / "candidate"
        candidate.write_bytes(image(plan))
        usb = self.root / "media"
        make(usb, "fixture", {"kernel": candidate}, "FORCE_FLASH", plan=plan)
        self.assertEqual((usb / "kernel.img").stat().st_size, 15 * MIB)
        ident = identity(
            {"MAC": bytes([2, 0, 0, 0, 0, 1]).hex(":"), "SERIAL": "FIXTURE"}, plan
        )
        offset = plan.layout["identity_offset"]
        self.assertEqual(ident[offset : offset + 160], bytes(160))
        (usb / "p17").write_bytes(ident)
        modules = usb / "p25-root/usr/lib/modules" / plan.board["release"]
        modules.mkdir(parents=True)
        (modules / "modules.dep").write_text("fixture.ko:\n")
        (usb / "p15").write_bytes(b"X" * (20 * MIB))
        (self.root / "layout.h").write_text(header(plan))
        guard = self.root / "guard"
        subprocess.run(
            [
                "gcc",
                "-Os",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-DFILE_TEST",
                "-I",
                self.root,
                TOP / "rescue/flash.c",
                "-o",
                guard,
            ],
            check=True,
        )
        subprocess.run([guard, "--simulate"], cwd=usb, check=True, capture_output=True)
        self.assertEqual(
            (usb / "p15").read_bytes(),
            (usb / "kernel.img").read_bytes() + b"X" * (5 * MIB),
        )

    def test_build_lock(self) -> None:
        """One held lock must block the same board and leave another free."""
        (self.root / ".git").mkdir()
        shutil.copytree(TOP / "scripts", self.root / "scripts")
        shutil.copyfile(TOP / "sources.lock", self.root / "sources.lock")
        held = self.root / "out" / self.renamed.name
        held.mkdir(parents=True)
        command = ["bash", "scripts/build", "--board"]
        with (held / ".build.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with subprocess.Popen(
                [*command, self.renamed.name, "plan"],
                cwd=self.root,
                stdout=subprocess.PIPE,
            ) as child:
                try:
                    other = subprocess.check_output(
                        [*command, self.sector.name, "plan"], cwd=self.root, timeout=10
                    )
                    self.assertEqual(
                        json.loads(other)["board"]["board"], self.sector.name
                    )
                    self.assertIsNone(child.poll())
                    self.assertFalse((held / "plan.json").exists())
                finally:
                    fcntl.flock(lock, fcntl.LOCK_UN)
                data, _ = child.communicate(timeout=10)
        self.assertEqual(json.loads(data)["board"]["board"], self.renamed.name)
        self.assertNotEqual((held / "plan.json").read_bytes(), other)

    def test_donor_args(self) -> None:
        """Only a matching slice may reach the selected register compiler."""
        plan = self.plans()[0]
        self.assertEqual(
            default_donor(plan, self.root),
            self.root / "boards/goke/gk6323v100c/firmware/ddr-auxcode-48k.bin",
        )
        self.assertIsNone(default_donor(self.plans()[2], self.root))
        donor = self.root / "donor"
        donor.write_bytes(bytes(MIB))
        payload = self.root / "payload"
        payload.write_bytes(b"fixture")
        dest = self.root / "out"
        tool = self.root / plan.soc["uboot_tool"]
        tool.parent.mkdir(parents=True)
        tool.write_text("# --main-reg")
        with (
            patch("uboot_donor.component", return_value=self.root),
            patch("uboot_donor.subprocess.run") as run,
        ):
            self.assertRaises(ValueError, donor_image, plan, donor, payload, dest)
            run.assert_not_called()
            size = plan.soc["aux_bytes"]
            offset = plan.soc["aux_offset"]
            aux = b"A" * size
            plan.soc["aux_sha256"] = hashlib.sha256(aux).hexdigest()
            clean = bytes(offset) + aux + bytes(MIB - offset - size)
            original = b"B" * offset + aux + b"C" * (MIB - offset - size)

            def pack(args: list[str | Path], *, check: bool) -> None:
                self.assertTrue(check)
                carrier = Path(args[args.index("--donor") + 1])
                self.assertEqual(carrier.read_bytes(), clean)
                dest.write_bytes(bytes(MIB))

            run.side_effect = pack
            for data in (original, aux):
                donor.write_bytes(data)
                donor_image(plan, donor, payload, dest)
                self.assertEqual(donor.read_bytes(), data)
            for data in (aux[:-1], bytes(size)):
                donor.write_bytes(data)
                self.assertRaises(ValueError, donor_image, plan, donor, payload, dest)
            self.assertEqual(run.call_count, 2)
            args = run.call_args.args[0]
            self.assertIn("--main-reg", args)
            self.assertEqual(args.count("--slot"), 2)
            for row in plan.board["uboot_reg_slots"]:
                key, name = row.split("=")
                self.assertIn(f"{key}={tool.parent / name}", args)

    def test_private_patch(self) -> None:
        """Apply an override to a private source while retaining the pristine pin."""
        root = self.root / "src"
        root.mkdir()
        lock = copy.deepcopy(LOCK)
        for name in ("linux", "trusted-firmware-a"):
            path = root / name
            git(root, "init", "-q", name)
            (path / "input").write_text("old\n")
            git(path, "add", "input")
            git(
                path,
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "commit",
                "-qm",
                "fixture",
            )
            lock["sources"][name].update(
                commit=git(path, "rev-parse", "HEAD"),
                tree=git(path, "rev-parse", "HEAD^{tree}"),
            )
        directory = self.sector / "patches"
        directory.mkdir()
        (directory / "test.patch").write_text(
            "--- a/input\n+++ b/input\n@@ -1 +1 @@\n-old\n+new\n"
        )
        file = self.sector / "board.toml"
        file.write_text(
            file.read_text() + '\n[source_patches]\nlinux = ["test.patch"]\n'
        )
        plan = resolve(self.sector.name, self.root, lock)
        work = self.root / "private"
        work.mkdir()
        with (
            patch("sources.TOP", self.root),
            patch("sources.current", return_value=plan),
            patch("sources.output_root", return_value=work),
        ):
            prepare(plan, root=root)
            source = host_source("linux", "input")
            self.assertEqual(source, component(plan, "linux") / "input")
            self.assertEqual(source.read_text(), "new\n")
        self.assertEqual((root / "linux/input").read_text(), "old\n")
        self.assertFalse(git(root / "linux", "status", "--porcelain"))
