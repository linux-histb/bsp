#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the rescue guard against ordinary files only."""

import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import bootargs_tool as boot
import hwconfig_tool as hw
from flash_plan import make
from layout_header import identity_offsets, partition_table, shell_layout
from package import boot_bytes, verify_boot
from sources import sha

TOP = Path(__file__).resolve().parents[2]
MIB = 1 << 20


def bundle(
    compatible: str = "",
    args: str = "",
    release: str = "",
    *,
    initrd: bool | None = None,
    name: str = "",
) -> bytes:
    """Build an inert payload with an embedded board DTB."""
    plan = boot.current()
    compatible = compatible or plan.board["compatible"][0]
    args = args or boot.bootargs(plan)
    release = release or plan.board["release"]
    if initrd is None:
        initrd = plan.board["allow_daily_initrd"]
    start = plan.soc["initrd"]
    ram = (
        f"linux,initrd-start = <0 {start}>; linux,initrd-end = <0 {start + 8}>;"
        if initrd
        else ""
    )
    compat = ", ".join(map(json.dumps, [compatible, *plan.board["compatible"][1:]]))
    tree = f'''/dts-v1/;
/ {{
 compatible = {compat};
 chosen {{ {ram} histb,board = "{plan.board["board"]}"; bootargs = "{args}"; }};
}};
'''
    dtb = subprocess.check_output(["dtc", "-q", "-O", "dtb"], input=tree.encode())
    raw = bytes(64) + dtb
    image = boot_bytes(raw, name or "Linux-" + release)
    verify_boot(image, raw)
    return image


class Recovery(unittest.TestCase):
    """Validate state transitions on simulated media."""

    @classmethod
    def setUpClass(cls) -> None:
        """Compile host and ARM64 guards and create file-only fixtures."""
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        (cls.root / "layout.h").write_bytes(
            subprocess.check_output(["python3", TOP / "scripts/layout_header.py"])
        )
        cls.guard = cls.root / "guard"
        for compiler, name, flags in [
            ("gcc", cls.guard, ["-DFILE_TEST"]),
            ("aarch64-linux-gnu-gcc", cls.root / "arm", []),
        ]:
            subprocess.run(
                [
                    compiler,
                    "-Os",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-I",
                    cls.root,
                    *flags,
                    TOP / "rescue/flash.c",
                    "-o",
                    name,
                ],
                check=True,
            )
        cls.runner = [cls.guard]
        if os.environ.get("HISTB_ARM_TEST"):
            arm = cls.root / "arm-test"
            subprocess.run(
                [
                    "aarch64-linux-gnu-gcc",
                    "-DFILE_TEST",
                    "-static",
                    "-Os",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-I",
                    cls.root,
                    TOP / "rescue/flash.c",
                    "-o",
                    arm,
                ],
                check=True,
            )
            cls.runner = ["qemu-aarch64", arm]
        cls.kernel = cls.root / "testkernel"
        cls.kernel.write_bytes(bundle())
        cls.fs = cls.root / "testfs"
        plan = boot.current()
        tree = cls.root / "rootfs"
        modules = tree / "usr/lib/modules" / plan.board["release"]
        modules.mkdir(parents=True)
        (modules / "modules.dep").write_text("driver.ko:\n")
        (tree / "lib").symlink_to("usr/lib")
        (tree / "usr/sbin").mkdir()
        (tree / "sbin").symlink_to("usr/sbin")
        (tree / "usr/sbin/init").symlink_to("/lib/systemd/systemd")
        (tree / "usr/lib/systemd").mkdir()
        (tree / "usr/lib/systemd/systemd").touch(mode=0o755)
        if plan.board["allow_daily_initrd"]:
            (tree / "etc").mkdir()
            (tree / "etc/histb-layout").write_text(shell_layout(plan))
        with cls.fs.open("xb") as stream:
            stream.truncate(4 * MIB)
        subprocess.run(
            [
                "mke2fs",
                "-q",
                "-t",
                "ext4",
                "-b",
                "1024",
                "-O",
                "^has_journal",
                "-L",
                plan.layout["root_label"],
                "-d",
                tree,
                cls.fs,
            ],
            check=True,
        )

    @classmethod
    def tearDownClass(cls) -> None:
        """Remove the temporary fixture tree."""
        cls.tmp.cleanup()

    def setUp(self) -> None:
        """Isolate each simulated USB job in its own directory."""
        self.plan = boot.current()
        self.parts = [f"p{p['index']}" for p in self.plan.layout["partitions"]]
        self.kpart = f"p{self.plan.layout['kernel_partition']}"
        self.rpart = f"p{self.plan.layout['root_partition']}"
        self.ipart = f"p{self.plan.layout['identity_partition']}"
        self.protected = [p for p in self.parts if p not in {self.kpart, self.rpart}]
        self.usb = self.root / self._testMethodName
        self.inputs = {"kernel": self.kernel, "rootfs": self.fs}
        self.token = "FORCE_FLASH"

    def prepare(
        self, signal: str = "FORCE_FLASH", targets: tuple[str, ...] = ("kernel",)
    ) -> None:
        """Create simulated partition files and a matching simulated job."""
        self.token = signal
        make(self.usb, "test1", {k: self.inputs[k] for k in targets}, signal)
        for name in self.parts:
            if name == self.ipart:
                continue
            size = (
                self.plan.kernel_limit
                if name == self.kpart
                else 5 * MIB
                if name == self.rpart
                else 1 * MIB
            )
            with (self.usb / name).open("wb") as f:
                if name == self.kpart and "kernel" not in targets:
                    f.write(self.kernel.read_bytes())
                else:
                    f.write(b"original")
                f.truncate(size)
        (self.usb / self.ipart).write_bytes(
            hw.encode(
                hw.profile((TOP / self.plan.directory) / "device.example.conf"),
                self.plan,
            )
        )
        self.dep = (
            self.usb
            / f"{self.rpart}-root/usr/lib/modules"
            / self.plan.board["release"]
            / "modules.dep"
        )
        self.dep.parent.mkdir(parents=True)
        self.dep.write_text("driver.ko:\n")
        self.start = self.hashes()

    def hashes(self) -> dict[str, str]:
        """Read the full contents of all simulated partitions."""
        return {name: sha(self.usb / name) for name in self.parts}

    def check_run(self, code: int = 1, writes: bool = False) -> str:
        """Check exit status and prove that protected partitions never change."""
        before = self.hashes()
        r = subprocess.run(
            [*self.runner, "--simulate"],
            cwd=self.usb,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.stderr = r.stderr
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        cur = self.hashes()
        for name in self.protected:
            self.assertEqual(cur[name], self.start[name])
        if not writes:
            self.assertEqual(before, cur)
        return r.stdout

    def bind(self) -> None:
        """Bind the test trigger to the edited manifest."""
        p = self.usb / "FLASH_MANIFEST"
        (self.usb / self.token).write_text(
            "task_id=test1\nmanifest_sha256=" + sha(p) + "\n"
        )

    def test_default_zero_writes(self) -> None:
        """Require idle mode on media without a trigger."""
        self.prepare()
        for n in [self.token, "SHA256SUMS", "FLASH_MANIFEST", "kernel.img"]:
            (self.usb / n).unlink()
        self.assertIn("IDLE", self.check_run(0))

    def test_force_both_full_readback(self) -> None:
        """Verify both target ranges before declaring success."""
        self.prepare(targets=("kernel", "rootfs"))
        output = self.check_run(0, True)
        self.assertEqual(output.count("verified "), 2)
        self.assertIn("DONE", output)
        self.assertEqual(sha(self.usb / self.kpart), sha(self.usb / "kernel.img"))
        self.assertEqual(
            (self.usb / self.rpart).read_bytes()[: 4 * MIB], self.fs.read_bytes()
        )
        self.assertTrue((self.usb / "FLASHED_OK_test1").exists())
        self.bind()
        self.check_run()

    def test_interrupted_before_write_and_retry(self) -> None:
        """Refuse retries after the durable marker transition."""
        self.prepare()
        (self.usb / "POWER_CUT").touch()
        self.check_run()
        self.assertTrue((self.usb / "INPROGRESS_test1").exists())
        (self.usb / "POWER_CUT").unlink()
        self.check_run()
        self.bind()
        self.check_run()

    def test_invalid_payload_before_marker(self) -> None:
        """Reject a checksum mismatch before consuming the trigger."""
        self.prepare()
        p = self.usb / "kernel.img"
        (self.usb / "SHA256SUMS").write_text("0" * 64 + "  kernel.img\n")
        m = self.usb / "FLASH_MANIFEST"
        m.write_text(
            m.read_text().split("sums_sha256=")[0]
            + "sums_sha256="
            + sha(self.usb / "SHA256SUMS")
            + "\n"
        )
        self.bind()
        self.check_run()
        self.assertTrue((self.usb / self.token).is_file())
        with p.open("r+b") as f:
            f.write(b"bad!")
        self.check_run()

    def replace_payload(self, name: str, data: bytes) -> None:
        """Rebind all integrity fields so the guard reaches the content checks."""
        p = self.usb / name
        p.write_bytes(data)
        sums = self.usb / "SHA256SUMS"
        sums.write_text(f"{sha(p)}  {name}\n")
        manifest = self.usb / "FLASH_MANIFEST"
        text = manifest.read_text().split("sums_sha256=")[0]
        if name == "rootfs.img":
            text = re.sub(r"rootfs_bytes=\d+", f"rootfs_bytes={len(data)}", text)
        manifest.write_text(text + "sums_sha256=" + sha(sums) + "\n")
        self.bind()

    def untouched(self, reason: str) -> None:
        """Check both the refusal stage and unchanged trigger and partitions."""
        self.check_run()
        self.assertIn(reason, self.stderr)
        self.assertTrue((self.usb / self.token).is_file())
        self.assertFalse(list(self.usb.glob("INPROGRESS_*")))
        self.assertFalse(list(self.usb.glob("FLASHED_OK_*")))

    def test_read_only_disks(self) -> None:
        """Run init's storage and job logic against regular files only."""
        init = (TOP / "rescue/init").read_text().split("/bin/lights &\n", 1)[1]
        script = shell_layout(self.plan) + init
        for path in ("/etc/", "/run/", "/dev/", "/sys/class/block/"):
            script = script.replace(path, "./")
        script = script.replace("-b ", "-f ").replace("/bin/job", "echo JOB >>jobs")
        script = script.replace("./$disk/ro", "./ro-$disk")
        script = (
            """
            blockdev() {
                [ "$1" = --setro ] || exit 2
                echo "$2" >>locked
                [ "$2" != "$FAIL" ]
            }
            guard() { [ "$1" = --mac ] && [ "$IDENTITY" = valid ]; }
            sleep() { if [ "$1" = 3600 ]; then exit 0; fi; }
        """
            + script
        )
        self.usb.mkdir()
        (self.usb / "histb-parts").write_text(partition_table(self.plan))
        devices = {"", *self.parts, "boot0", "boot1", "p99"}
        for part in devices:
            (self.usb / ("mmcblk0" + part)).touch()
            (self.usb / ("ro-mmcblk0" + part)).touch()
        for enabled, valid, fail in [
            (False, True, ""),
            (True, True, ""),
            (True, False, ""),
            (True, True, "boot0"),
        ]:
            with self.subTest(enabled=enabled, valid=valid, fail=fail):
                for path in ("identity-ok", "jobs", "locked", "led.state"):
                    (self.usb / path).unlink(missing_ok=True)
                if enabled:
                    (self.usb / "flash-enabled").touch()
                subprocess.run(
                    ["sh", "-c", script],
                    cwd=self.usb,
                    env={
                        "IDENTITY": "valid" if valid else "",
                        "FAIL": "./mmcblk0" + fail if fail else "",
                    },
                    capture_output=True,
                    timeout=3,
                    check=True,
                )
                if not fail:
                    expected = devices - (
                        {"", self.kpart, self.rpart} if enabled else set()
                    )
                    self.assertCountEqual(
                        (self.usb / "locked").read_text().splitlines(),
                        ["./mmcblk0" + part for part in expected],
                    )
                jobs = self.usb / "jobs"
                if enabled and valid and not fail:
                    self.assertEqual(jobs.read_text(), "JOB\n")
                else:
                    self.assertFalse(jobs.exists())
                    self.assertEqual(
                        (self.usb / "led.state").read_text().strip(),
                        "ERROR" if enabled else "IDLE",
                    )

    def test_good_kernel_only(self) -> None:
        """Use a matching root module index and leave root unchanged."""
        self.prepare()
        self.assertIn("DONE", self.check_run(0, True))
        self.assertEqual(self.hashes()[self.rpart], self.start[self.rpart])
        self.assertEqual(sha(self.usb / self.kpart), sha(self.usb / "kernel.img"))

    def test_daily_only(self) -> None:
        """Check payload roles even if the file and header are relabelled."""
        self.prepare()
        cases = [
            (
                "wrong-board",
                bundle("test,other-board", release="6.18.68-other"),
                "daily image name",
            ),
            (
                boot.current().layout["usb_file"],
                bundle(
                    args=boot.bootargs(boot.current(), True),
                    initrd=True,
                    name=boot.current().board["rescue_name"],
                ),
                "daily image name",
            ),
            ("other-dtb", bundle("test,other-board"), "board compatible"),
            (
                "initramfs",
                bundle(initrd=not self.plan.board["allow_daily_initrd"]),
                "initramfs",
            ),
            (
                "rdinit",
                bundle(args=boot.bootargs(boot.current(), True)),
                "daily bootargs",
            ),
        ]
        for tag, image, reason in cases:
            with self.subTest(tag=tag):
                candidate = self.root / (tag + ".img")
                candidate.write_bytes(image)
                with self.assertRaisesRegex(ValueError, reason):
                    make(self.root / ("bad-" + tag), "reject", {"kernel": candidate})
                if reason != "daily image name":
                    continue
                self.replace_payload(
                    "kernel.img", image.ljust(self.plan.kernel_limit, b"\0")
                )
                self.untouched(reason)

    def test_candidate_release(self) -> None:
        """Use the header release rather than the running rescue release."""
        self.prepare()
        release = "6.18.69-" + boot.current().board["release"].partition("-")[2]
        update = bundle(release=release)
        self.replace_payload(
            "kernel.img", update.ljust(self.plan.kernel_limit, bytes(1))
        )
        self.untouched(f"missing {self.rpart} modules")
        self.dep.parent.rename(self.dep.parent.with_name(release))
        self.assertIn("DONE", self.check_run(0, True))

    def test_modules(self) -> None:
        """Refuse an absent, empty or wrong-release installed module index."""
        self.prepare()
        self.dep.parent.rename(self.dep.parent.with_name("6.18.68-other"))
        self.untouched(f"missing {self.rpart} modules")
        self.dep.parent.mkdir()
        self.dep.touch()
        self.untouched(f"missing {self.rpart} modules")

    def test_retained_kernel(self) -> None:
        """Match root-only jobs to the installed daily header before any write."""
        self.prepare(targets=("rootfs",))
        installed = self.usb / self.kpart
        release = self.plan.board["release"]
        other = "5.10.0-" + release.partition("-")[2]
        self.assertNotEqual(release, other)
        job = self.usb / "job.env"
        self.assertEqual(job.read_text(), f"ROOTFS_KRELS={release}\n")
        for data in (b"", bundle(release=other)):
            installed.write_bytes(data)
            self.untouched("paired --kernel + --rootfs")
        job.write_text(f"ROOTFS_KRELS={other}\n")
        self.untouched("invalid payload SHA256")
        job.write_text(f"ROOTFS_KRELS={release}\n")
        installed.write_bytes(
            self.kernel.read_bytes().ljust(self.plan.kernel_limit, b"\0")
        )
        self.assertIn("DONE", self.check_run(0, True))
        self.assertEqual(sha(installed), self.start[self.kpart])
        self.assertEqual(
            (self.usb / self.rpart).read_bytes()[: 4 * MIB], self.fs.read_bytes()
        )

    def test_short_ext4(self) -> None:
        """A still aligned but shortened ext4 volume cannot be written."""
        self.prepare(targets=("rootfs",))
        data = bytearray(self.fs.read_bytes())
        struct.pack_into("<I", data, 1028, len(data) // 1024 + 4)
        candidate = self.root / "short.img"
        candidate.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "ext4 length"):
            make(self.root / "short-job", "reject", {"rootfs": candidate})
        self.replace_payload("rootfs.img", data)
        self.untouched("ext4 label or size")

    def test_bad_targets_and_bounds(self) -> None:
        """Reject protected partitions and invalid lengths or identifiers."""
        self.prepare()
        p = self.usb / "FLASH_MANIFEST"
        orig = p.read_text()
        for bad in [
            *self.protected[:3],
            f"kernel,{self.protected[0]}",
            "bootargs",
            f"../{self.kpart}",
            "rootfs",
        ]:
            p.write_text(orig.replace("targets=kernel", "targets=" + bad))
            self.bind()
            self.check_run()
        for bad in [
            "board=wrong",
            "layout=bad",
            "policy=bad",
            f"kernel_bytes={self.plan.kernel_limit + 1}",
            "rootfs_bytes=" + "9" * 20,
            "task_id=../../bad",
        ]:
            p.write_text(
                re.sub("^" + bad.split("=")[0] + "=.*$", bad, orig, flags=re.M)
            )
            self.bind()
            self.check_run()
        p.write_text(orig + f"targets={self.protected[0]}\n")
        self.bind()
        self.check_run()

    def test_ir_filter_and_deadline(self) -> None:
        """Require two distinct, timely presses outside reserved codes."""
        self.prepare("FLASH_PLAN", ("rootfs",))
        reserved = self.plan.board["reserved_ir_keys"]
        cases = [
            "",
            "10 10 0\n1000 10 0\n",
            "0 10 0\n300 20 2\n",
            "10 10 0\n5000 30 0\n",
            "0 10 0\n100 11 0\n",
        ]
        if reserved:
            cases.insert(4, f"10 {reserved[-1]:x} 0\n400 {reserved[0]:x} 0\n")
        for ev in cases:
            (self.usb / "events").write_text(ev)
            self.assertIn("IDLE", self.check_run(0))
        (self.usb / "events").write_text("10 10 0\n500 11 0\n")
        self.assertIn("DONE", self.check_run(0, True))
        self.assertEqual(self.hashes()[self.kpart], self.start[self.kpart])

    def test_read_only_and_conflicts(self) -> None:
        """Fail closed on unwritable media and conflicting signals."""
        self.prepare()
        (self.usb / "READONLY").touch()
        self.check_run()
        (self.usb / "FLASH_PLAN").touch()
        self.check_run()
        (self.usb / "FLASH_PLAN").unlink()
        (self.usb / self.token).write_text("wrong\n")
        self.check_run()

    def test_bad_identity(self) -> None:
        """Refuse inconsistent hardware identity fields."""
        self.prepare()
        p = self.usb / self.ipart
        d = bytearray(p.read_bytes())
        mac_off = identity_offsets(self.plan.layout["identity_format"])[0]
        d[self.plan.layout["identity_offset"] + mac_off] ^= 1
        p.write_bytes(d)
        self.start = self.hashes()
        self.check_run()

    def test_failed_readback_never_marks_success(self) -> None:
        """Keep the in-progress marker after a readback failure."""
        self.prepare()
        (self.usb / "BAD_READBACK").touch()
        self.check_run(1, True)
        self.check_run()
        self.assertTrue((self.usb / "INPROGRESS_test1").exists())
        self.assertFalse((self.usb / "FLASHED_OK_test1").exists())
