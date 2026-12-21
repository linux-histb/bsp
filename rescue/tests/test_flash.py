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
from layout_header import identity_offsets, partition_table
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
        # Header-only fixture. No mkfs, loop, mount or privileged device.
        data = bytearray(4 * MIB)
        data[1080:1082] = b"\x53\xef"
        label = boot.current().layout["root_label"].encode()
        data[1144 : 1144 + len(label)] = label
        struct.pack_into("<I", data, 1028, len(data) // 1024)
        cls.fs.write_bytes(data)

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
        """Exercise the diagnostic guard with only regular sysfs fixtures."""
        start = (
            (TOP / "rescue/init")
            .read_text()
            .split("if [ -f /etc/histb-diagnostic ]; then", 1)[1]
            .split("\nfi", 1)[0]
        )
        start = start.replace("/sys/class/block/", "./").replace(
            "/run/led.state", "led.state"
        )
        start = start.replace("while :; do sleep 3600; done", "exit 1")
        start = start.replace("/etc/histb-parts", "parts")
        body = "blockdev() { return 0; }\nsleep() { exit 1; }\n" + start
        self.usb.mkdir()
        (self.usb / "parts").write_text(partition_table(self.plan))
        entries = []
        for part in ["", *self.parts]:
            path = self.usb / ("mmcblk0" + part) / "ro"
            path.parent.mkdir()
            path.write_text("1")
            entries.append(path)
        for bad in [None, *entries]:
            if bad:
                bad.write_text("0")
            run = subprocess.run(
                ["sh", "-c", body], cwd=self.usb, capture_output=True, timeout=3
            )
            self.assertEqual(run.returncode, 1 if bad else 0)
            self.assertEqual(b"Verified read-only" in run.stdout, not bad)
            if bad:
                bad.write_text("1")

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
            (
                "diagnostic",
                bundle(
                    args=boot.bootargs(boot.current(), True).replace(")", ")ro"),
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
