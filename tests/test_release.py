# SPDX-License-Identifier: GPL-2.0-only
"""Exercise interrupted compilation, distribution contents and public bundles."""

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bundle
import package
from artifacts import check_provenance, verify_files
from board_plan import TOP, Plan, current, resolve
from compile_board import compile_board
from layout_header import shell_layout
from package import artifact_names, check_dist, checksums
from snapshot import complete_build
from sources import checksum_lines, sha
from uboot_provenance import VARIANTS, eligible, producer, publish, variant_products


class Release(unittest.TestCase):
    """Keep build tests isolated from all real outputs and private profiles."""

    def setUp(self) -> None:
        """Select the current board in a disposable workspace."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = current()

    def test_interrupted_dev(self) -> None:
        """Restoring release inputs must not bless an interrupted dev Image."""
        board = self.plan.board
        work = self.root / "out" / board["board"]
        obj = work / "obj"
        obj.mkdir(parents=True)
        (obj / "Module.symvers").touch()
        image = obj / "arch" / self.plan.soc["arch"] / "boot/Image"
        image.parent.mkdir(parents=True)
        modules = work / "stage/usr/lib/modules" / board["release"]
        pin = work / "pinned.json"
        pin.write_text("release")
        linux = self.root / "kernel"
        config = linux / "arch" / self.plan.soc["arch"] / "configs" / board["defconfig"]
        config.parent.mkdir(parents=True)
        config.write_text("dev")

        def build(*args: str | Path) -> None:
            if "Image" in args:
                self.assertFalse(pin.exists())
                image.write_bytes(config.read_bytes())
            if "modules_install" in args:
                modules.mkdir(parents=True, exist_ok=True)
                (modules / "driver.ko").write_bytes(config.read_bytes())
            if args[0] == "depmod":
                raise InterruptedError

        with (
            patch.dict(os.environ, JOBS="1", BUILD_MODE="dev", USE_CCACHE="0"),
            patch("compile_board.output_root", return_value=work),
            patch("compile_board.component", return_value=linux),
            patch(
                "compile_board.subprocess.check_output", return_value=board["release"]
            ),
            patch("compile_board.run", side_effect=build),
            self.assertRaises(InterruptedError),
        ):
            compile_board(self.plan)
        config.write_text("release")
        self.assertEqual(image.read_text(), "dev")
        self.assertEqual((modules / "driver.ko").read_text(), "dev")
        self.assertFalse(pin.exists())

        # Exercise the real shell gate after restoring the input.
        scripts = self.root / "scripts"
        scripts.mkdir()
        (self.root / ".git").mkdir()
        shutil.copyfile(TOP / "scripts/build", scripts / "build")
        (scripts / "board_plan.py").write_text(f"print({self.plan.dump()!r})")
        (scripts / "sources.py").touch()
        result = subprocess.run(
            ["bash", "scripts/build", "--board", board["board"], "package"],
            cwd=self.root,
            capture_output=True,
            text=True,
        )
        self.assertEqual(config.read_text(), "release")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("completed release build", result.stderr)

    def compilation_files(self, plan: Plan) -> list[Path]:
        """Create the exact objects required to publish a release pin."""
        obj = self.root / "obj"
        boot = obj / "arch" / plan.soc["arch"] / "boot"
        firmware = self.root / "tfa-out" / plan.soc["platform"] / "release/bl31.bin"
        modules = self.root / "stage/usr/lib/modules" / plan.board["release"]
        files = [
            firmware,
            boot / "Image",
            boot / "dts" / plan.soc["dt_vendor"] / plan.board["dtb"],
            obj / ".config",
            obj / "Module.symvers",
            obj / "modules.tar.zst",
            obj / "usr/gen_init_cpio",
            modules / "modules.dep",
            modules / "rescue.ko",
        ]
        for path in files:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(path.name)
        return files

    def test_build_record(self) -> None:
        """Refuse changed binaries and retain the original tool versions on repack."""
        plan = self.plan
        files = self.compilation_files(plan)
        obj = self.root / "obj"
        if "u-boot" in plan.sources:
            for variant in VARIANTS:
                folder = self.root / variant
                folder.mkdir()
                for name in variant_products(plan, variant):
                    path = folder / name
                    path.write_text(name)
                    files.append(path)
                publish(folder, variant, producer(plan, variant), plan)
        fragment = TOP / plan.directory / "fragments" / plan.board["rescue_config"]
        shutil.copyfile(fragment, obj / ".config")
        source = {"build_mode": "release", "source_state": {"bsp": "original"}}
        original = {"clang": "18.1", "8051_assembler_sha256": "a" * 64}
        dist = self.root / "dist"
        dist.mkdir()
        (dist / plan.layout["daily_file"]).touch()
        (dist / "rescue.img").touch()
        hashes = {
            "arm64_image": sha(obj / "arch" / plan.soc["arch"] / "boot/Image"),
            "arm64_bl31": sha(
                self.root / "tfa-out" / plan.soc["platform"] / "release/bl31.bin"
            ),
        }
        args = [
            "package",
            "--work",
            str(self.root),
            "--vault",
            str(self.root),
        ]
        with (
            patch("snapshot.source_snapshot", return_value=source) as current_source,
            patch.object(sys, "argv", args),
            patch("package.make_ramfs") as ramfs,
            patch("package.daily_ramfs"),
            patch("package.build_bundle", return_value={"hashes": hashes}),
            patch("package.versions", return_value={"clang": "20.0"}),
            patch("builtins.print"),
        ):
            complete_build(self.root, plan, source, original)
            for path in files:
                data = path.read_bytes()
                path.write_bytes(b"other board")
                with (
                    self.subTest(name=path.relative_to(self.root)),
                    self.assertRaisesRegex(ValueError, "compiled artifacts"),
                ):
                    package.main()
                path.write_bytes(data)
            current_source.return_value = {**source, "build_mode": "dev"}
            with self.assertRaisesRegex(ValueError, "Changed sources"):
                package.main()
            ramfs.assert_not_called()
            current_source.return_value = source
            package.main()
            self.assertEqual(ramfs.call_args.args[3], plan)
        pins = json.loads((self.root / "pinned.json").read_bytes())
        provenance = json.loads((dist / "provenance.json").read_bytes())
        self.assertEqual(provenance["versions"], original)
        self.assertEqual(provenance["packaging_versions"], {"clang": "20.0"})
        check_provenance(dist, pins, provenance, plan)
        if "u-boot" in plan.sources:
            bootrom = self.root / "uboot-local/bootloader.img"
            bootrom.write_bytes(b"swapped bootloader")
            with self.assertRaisesRegex(ValueError, "compiled artifacts"):
                check_provenance(dist, pins, provenance, plan)
            # Even replacing the companion cannot change the published release pin.
            publish(bootrom.parent, "uboot-local", producer(plan, "uboot-local"))
            with self.assertRaisesRegex(ValueError, "U-Boot pin"):
                check_provenance(dist, pins, provenance, plan)
        provenance["versions"] = provenance["packaging_versions"]
        with self.assertRaisesRegex(ValueError, "compiler provenance"):
            check_provenance(dist, pins, provenance, plan)

    def test_stale_bootloader(self) -> None:
        """A donor-free rebuild cannot bless stale private p1 output."""
        plan = resolve("cm311-5-mv033v02")
        self.compilation_files(plan)

        def recorded(selected: Plan) -> dict[str, str]:
            source = {"build_mode": "release", "sources": selected.sources}
            with patch("snapshot.source_snapshot", return_value=source):
                complete_build(self.root, selected, source, {"clang": "18.1"})
            return json.loads((self.root / "pinned.json").read_bytes())[
                "compiled_sha256"
            ]

        local = self.root / "uboot-local"
        local.mkdir()
        for name in VARIANTS["uboot-local"]:
            (local / name).write_bytes(b"previous")
        self.assertNotIn("uboot-local/bootloader.img", recorded(plan))
        publish(local, "uboot-local", producer(plan, "uboot-local"))
        self.assertIn("uboot-local/bootloader.img", recorded(plan))
        public = self.root / "uboot"
        public.mkdir()
        for name in VARIANTS["uboot"]:
            (public / name).write_bytes(b"rebuilt")
        legacy = producer(plan, "uboot")
        del legacy["format"]
        publish(public, "uboot", legacy)
        self.assertEqual(eligible(self.root, plan, "uboot"), {})
        pin = {**plan.sources["u-boot"], "commit": "a" * 40, "tree": "b" * 40}
        for updated in (
            replace(plan, sources={**plan.sources, "u-boot": pin}),
            replace(plan, board={**plan.board, "uboot_reg_slots": []}),
            replace(plan, board={**plan.board, "uboot_main_reg": "other.reg.txt"}),
            replace(plan, board={**plan.board, "uboot_defconfig": "new_defconfig"}),
            replace(plan, soc={**plan.soc, "aux_sha256": "a" * 64}),
        ):
            publish(public, "uboot", producer(updated, "uboot"), updated)
            hashes = recorded(updated)
            self.assertIn("uboot/u-boot.bin", hashes)
            self.assertEqual(
                "uboot/bootloader.img" in hashes,
                "bootloader.img" in variant_products(updated, "uboot"),
            )
            self.assertFalse(any(name.startswith("uboot-local/") for name in hashes))
        no_aux = replace(plan, soc={**plan.soc, "aux_firmware": ""})
        publish(public, "uboot", producer(no_aux, "uboot"), no_aux)
        hashes = recorded(no_aux)
        self.assertIn("uboot/u-boot.bin", hashes)
        self.assertNotIn("uboot/bootloader.img", hashes)

    def test_distribution(self) -> None:
        """Reject unrelated files even when a checksum entry covers them."""
        dist = self.root / "dist"
        dist.mkdir()
        plan = self.plan
        for name in artifact_names(plan):
            (dist / name).write_text(name)
        manifest = dist / "SHA256SUMS"
        valid = checksums(dist, plan)
        manifest.write_bytes(valid)
        verify_files(dist, plan)

        extra = dist / "unrelated"
        extra.touch()
        self.assertEqual(checksums(dist, plan), valid)
        with self.assertRaisesRegex(ValueError, "artifacts"):
            check_dist(dist, plan, complete=False)
        manifest.write_bytes(
            valid + subprocess.check_output(["sha256sum", extra.name], cwd=dist)
        )
        with self.assertRaisesRegex(ValueError, "artifacts"):
            verify_files(dist, plan)
        extra.unlink()
        first, rest = valid.split(b"\n", 1)
        for broken in (manifest.read_bytes(), rest, first + b"\n" + valid):
            manifest.write_bytes(broken)
            with self.assertRaisesRegex(ValueError, "checksum list"):
                verify_files(dist, plan)

    def test_bundle(self) -> None:
        """Exercise both archives, all tar headers and the default bootloader gate."""
        plan = resolve("cm311-5-mv033v02")
        board = plan.board["board"]
        dist, uboot = self.root / "dist", self.root / "uboot"
        dist.mkdir()
        uboot.mkdir()
        for name in artifact_names(plan):
            (dist / name).write_text(name)
        (dist / "provenance.json").write_text('{"daily": {}, "rescue": {}}')
        for name in variant_products(plan, "uboot"):
            (uboot / name).write_text(name)
        publish(uboot, "uboot", producer(plan, "uboot"), plan)
        pinned = eligible(self.root, plan, "uboot")
        sums = uboot / "SHA256SUMS"
        self.assertEqual(pinned["uboot/SHA256SUMS"], sha(sums))
        pins = {
            "bsp": "a" * 40,
            "lock_sha256": "b" * 64,
            "build_mode": "dev",
            "sources": plan.sources,
            "compiled_sha256": {},
        }
        with (
            patch("bundle.verified_build", return_value=pins),
            patch("bundle.verify_dist") as verify,
        ):
            with self.assertRaisesRegex(ValueError, "release build"):
                bundle.bundle(self.root, plan)
            verify.assert_not_called()
            pins["build_mode"] = "release"
            pins["compiled_sha256"] = {
                k.replace("uboot/", "uboot-local/"): v for k, v in pinned.items()
            }
            with self.assertRaisesRegex(ValueError, "unbound"):
                bundle.bundle(self.root, plan)
            pins["compiled_sha256"] = pinned
            saved = sums.read_bytes()
            sums.write_bytes(saved.replace(b"  ", b"  ./"))
            with self.assertRaisesRegex(ValueError, "U-Boot distribution"):
                bundle.bundle(self.root, plan)
            sums.write_bytes(saved)
            target = bundle.bundle(self.root, plan)
            verify.assert_called_with(dist, plan)
            self.assertEqual(target.name, board + "-aaaaaaaaaaaa.tar.zst")
            data = target.read_bytes()
            sidecar = target.with_name(target.name + ".sha256")
            self.assertEqual(sidecar.read_text(), f"{sha(target)}  {target.name}\n")
            self.assertEqual(bundle.bundle(self.root, plan).read_bytes(), data)
            target.write_bytes(b"other release")
            with self.assertRaisesRegex(ValueError, "different bundle"):
                bundle.bundle(self.root, plan)
            self.assertEqual(target.read_bytes(), b"other release")
        raw = subprocess.check_output(["zstd", "-dc"], input=data)
        names = {
            "kernel.img",
            "rescue.img",
            "bootargs.img",
            "modules.tar.zst",
            "Module.symvers",
            "kernel.config",
            "u-boot.bin",
            "bootloader.img",
            "provenance.json",
            "manifest.json",
            "SHA256SUMS",
        }
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            self.assertEqual(
                archive.getnames(),
                [board, *[f"{board}/{name}" for name in sorted(names)]],
            )
            files = {}
            for entry in archive:
                self.assertEqual(
                    (entry.uid, entry.gid, entry.mtime, entry.uname, entry.gname),
                    (0, 0, 0, "", ""),
                )
                if entry.name == board:
                    self.assertTrue(entry.isdir())
                    self.assertEqual(entry.mode, 0o755)
                else:
                    self.assertTrue(entry.isfile())
                    self.assertEqual(entry.mode, 0o644)
                    files[Path(entry.name).name] = archive.extractfile(entry).read()
        sums = files.pop("SHA256SUMS")
        self.assertEqual(
            sums,
            checksum_lines(
                {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}
            ),
        )
        info = json.loads(files.pop("manifest.json"))
        self.assertEqual(info["bsp"], pins["bsp"])
        self.assertEqual(info["format"], 1)
        self.assertEqual(info["board"], board)
        self.assertEqual(info["compatible"], plan.board["compatible"])
        self.assertEqual(info["soc"], plan.soc["chip"])
        self.assertEqual(info["soc_firmware"], plan.soc["soc_firmware"])
        self.assertEqual(info["policy"], plan.policy_digest)
        self.assertEqual(info["allow_daily_initrd"], plan.board["allow_daily_initrd"])
        self.assertEqual(info["sources_lock_sha256"], pins["lock_sha256"])
        self.assertEqual(
            info["sources"],
            {
                name: {key: spec[key] for key in ("commit", "tree")}
                for name, spec in plan.sources.items()
            },
        )
        layout = shell_layout(plan)
        self.assertIn(f"HISTB_BOARD={board}\n", layout)
        self.assertIn(f"POLICY_DIGEST={plan.policy_digest}\n", layout)
        self.assertEqual(
            info["histb_layout_sha256"], hashlib.sha256(layout.encode()).hexdigest()
        )
        storage = info["storage"]
        for key in (
            "min_sectors",
            "disk_sectors",
            "sector_size",
            "partition_source",
            "partitions",
            "protected_ranges",
            "root_partition",
            "root_label",
        ):
            self.assertEqual(storage[key], plan.layout[key])
        self.assertEqual(
            storage["identity"], {"partition": 3, "format": "histb-v1", "offset": 0}
        )
        self.assertEqual(info["usb_file"], plan.layout["usb_file"])
        self.assertEqual(
            json.loads(files.pop("provenance.json"))["uboot"],
            json.loads((uboot / "provenance.json").read_bytes()),
        )
        self.assertCountEqual([row["name"] for row in info["files"]], files)
        for row in info["files"]:
            payload = files[row["name"]]
            self.assertEqual(row["size"], len(payload))
            self.assertEqual(row["sha256"], hashlib.sha256(payload).hexdigest())
            self.assertTrue(row["role"])
            partition = {"bootloader.img": 1, "bootargs.img": 2, "kernel.img": 4}.get(
                row["name"]
            )
            self.assertEqual(row.get("partition"), partition)
            if partition:
                self.assertEqual(
                    row["window_bytes"], (16 if partition == 4 else 1) << 20
                )
            else:
                self.assertNotIn("window_bytes", row)
            if partition == 4:
                self.assertEqual(
                    row["padded_sha256"],
                    hashlib.sha256(payload.ljust(16 << 20, b"\0")).hexdigest(),
                )
            else:
                self.assertNotIn("padded_sha256", row)
