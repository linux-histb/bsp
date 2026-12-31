# SPDX-License-Identifier: GPL-2.0-only
"""Test private provisioning on files, without a device or a mount."""

import base64
import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
import uuid
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rootfs"))
import assemble_p5 as p5
from flash_plan import make
from hwconfig_tool import encode


class BluetoothAffinity(unittest.TestCase):
    """Run the board helper with synthetic CPU, serial and process files."""

    def test_uart2(self) -> None:
        """Leave UART0 and unrelated tasks alone, including when CPU1 is offline."""
        path = (
            p5.TOP
            / "boards/cmcc/cm311-5-mv033v02/overlay"
            / "usr/local/sbin/histb-bt-irq-affinity"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = (
                path.read_text().replace("/proc/", "./proc/").replace("/sys/", "./sys/")
            )
            taskset = root / "taskset"
            taskset.write_text('#!/bin/sh\necho "$@" >>calls\n')
            taskset.chmod(0o755)
            files = {
                "sys/devices/system/cpu/cpu1/online": "0",
                "sys/devices/system/cpu/cpu2/online": "0",
                "proc/tty/driver/ttyAMA": (
                    "0: uart:PL011 mmio:0xF8B00000 irq:55 tx:0\n"
                    "1: uart:PL011 rev2 mmio:0xF8B02000 irq:71 rx:0\n"
                ),
                "proc/irq/55/smp_affinity_list": "0",
                "proc/irq/71/smp_affinity_list": "0",
                "proc/11/comm": "pr/ttyAMA1\n",
                "proc/25/comm": "pr/ttyAMA0\n",
            }
            for name, data in files.items():
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(data)
            env = dict(os.environ, PATH=tmp + ":" + os.environ["PATH"])
            uart = root / "proc/irq/71/smp_affinity_list"
            calls = root / "calls"
            subprocess.run(["sh", "-c", script], cwd=root, env=env, check=True)
            self.assertEqual(uart.read_text(), "0")
            self.assertFalse(calls.exists())
            uart.unlink()
            (root / "sys/devices/system/cpu/cpu1/online").write_text("1")
            subprocess.run(["sh", "-c", script], cwd=root, env=env, check=True)
            self.assertFalse(calls.exists())
            (root / "sys/devices/system/cpu/cpu2/online").write_text("1")
            subprocess.run(["sh", "-c", script], cwd=root, env=env, check=True)
            self.assertFalse(uart.exists())
            self.assertEqual(calls.read_text(), "-pc 2 25\n")
            uart.write_text("0")
            subprocess.run(["sh", "-c", script], cwd=root, env=env, check=True)
            self.assertEqual(uart.read_text(), "1\n")
            self.assertEqual((root / "proc/irq/55/smp_affinity_list").read_text(), "0")
            self.assertEqual(calls.read_text(), "-pc 2 25\n-pc 0 25\n")
            (root / "proc/25/comm").unlink()
            (root / "proc/tty/driver/ttyAMA").write_text("")
            subprocess.run(["sh", "-c", script], cwd=root, env=env, check=True)
            self.assertEqual(calls.read_text(), "-pc 2 25\n-pc 0 25\n")


class RootImage(unittest.TestCase):
    """Build two small filesystems from the same synthetic package tree."""

    def setUp(self) -> None:
        """Use a merged /usr tree with a stub init and synthetic module metadata."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.stage = self.work / "input"
        for name in (
            "usr/lib/systemd/system/ssh.service",
            "usr/lib/systemd/system/networking.service",
            "usr/sbin/ifup",
            "etc/ssh/sshd_config",
            "etc/shadow",
        ):
            path = self.stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        (self.stage / "sbin").symlink_to("/usr/sbin")
        (self.stage / "usr/sbin/init").symlink_to("/lib/systemd/systemd")
        (self.stage / "lib").symlink_to("usr/lib")
        self.systemd = self.stage / "usr/lib/systemd/systemd"
        self.systemd.touch(mode=0o755)
        self.public = self.work / "public"
        data = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + bytes(range(32))
        self.public.write_bytes(
            b"ssh-ed25519 " + base64.b64encode(data) + b" comment\n"
        )
        self.output = self.work / "rootfs.img"
        self.archive = self.work / "modules.tar.zst"

    def modules(self, release: str) -> None:
        """Create the selected ELF and alias fixtures under a single release."""
        board = p5.current().board
        table = self.work / "pkg/usr/lib/modules" / release
        table.mkdir(parents=True)
        names = board["required_modules"] + board["rescue_modules"]
        for name in names:
            (table / (name + ".ko")).write_bytes(
                b"\x7fELF\x02\x01"
                + bytes(12)
                + b"\xb7\0vermagic="
                + release.encode()
                + b" SMP\0"
            )
        (table / "modules.dep").write_text("".join(x + ".ko:\n" for x in names))
        (table / "modules.alias").write_text(
            "".join("alias " + a + "\n" for a in board["modaliases"])
        )
        for name in ("modules.dep.bin", "modules.alias.bin"):
            (table / name).write_bytes(b"index")
        subprocess.run(
            [
                "tar",
                "--zstd",
                "-cf",
                self.archive,
                "-C",
                self.work / "pkg",
                "usr/lib/modules",
            ],
            check=True,
        )

    def build(self, source: Path) -> None:
        """Exercise the same assembly and ext4 validator as the CLI."""
        p5.assemble(
            source, self.archive, self.public, self.output, 32, uuid.UUID(int=311)
        )

    def inspect(self, query: str) -> str:
        """Read one object from the generated image without mounting it."""
        return subprocess.check_output(
            ["debugfs", "-R", query, self.output], stderr=subprocess.DEVNULL, text=True
        )

    def test_tar_device_filter(self) -> None:
        """Ignore root device entries while keeping dhcpcd's udev plugin."""
        plugin = "usr/lib/aarch64-linux-gnu/dhcpcd/dev/udev.so"
        for name in ("dev/console", plugin):
            path = self.stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"fixture")
        archive = self.work / "base.tar"
        for index, members in enumerate(
            (["."], sorted(p.name for p in self.stage.iterdir()))
        ):
            with self.subTest(members=members):
                subprocess.run(
                    ["tar", "-cf", archive, "-C", self.stage, *members], check=True
                )
                output = self.work / f"root-{index}"
                p5.populate(output, archive)
                self.assertFalse((output / "dev/console").exists())
                self.assertEqual((output / plugin).read_bytes(), b"fixture")

    def test_assembly(self) -> None:
        """Compare directory and archive builds including metadata and ownership."""
        release = p5.current().board["release"]
        self.modules(release)
        self.build(self.stage)
        self.assertIn(str(uuid.UUID(int=311)), self.inspect("stats"))
        services = [
            "histb-ssh-hostkeys",
            "networking",
            "ssh",
            "histb-hwconfig",
        ]
        if p5.current().board["zram"]:
            services.append("histb-zram")
        console = self.inspect("cat /etc/sysctl.d/90-histb-console.conf")
        if p5.current().board["board"] == "cm311-5-mv033v02":
            self.assertIn("kernel.printk = 6", console.splitlines())
            unit = "histb-bt-irq-affinity.service"
            service = self.inspect(f"cat /{p5.SYSTEM}/{unit}")
            self.assertIn("DefaultDependencies=no", service)
            self.assertIn("Before=systemd-udev-trigger.service", service)
            self.assertIn("WantedBy=multi-user.target bluetooth.target", service)
            for target in ("multi-user", "bluetooth"):
                stat = self.inspect(f"stat /{p5.SYSTEM}/{target}.target.wants/{unit}")
                self.assertIn(f'"../{unit}"', stat)
            self.assertIn(
                "0755", self.inspect("stat /usr/local/sbin/histb-bt-irq-affinity")
            )
        else:
            self.assertEqual(console, "")
        for name in services:
            target = "sysinit" if name == "histb-hwconfig" else "multi-user"
            stat = self.inspect(
                f"stat /{p5.SYSTEM}/{target}.target.wants/{name}.service"
            )
            self.assertIn("symlink", stat)
        if not p5.current().board["zram"]:
            self.assertEqual(
                self.inspect(
                    f"stat /{p5.SYSTEM}/multi-user.target.wants/histb-zram.service"
                ),
                "",
            )
        self.assertIn("0600", self.inspect("stat /root/.ssh/authorized_keys"))
        self.assertIn("comment", self.inspect("cat /root/.ssh/authorized_keys"))
        self.assertIn("0755", self.inspect("stat /usr/local/sbin/histb-hwconfig"))
        self.assertIn(
            "defaults,noatime,x-systemd.growfs", self.inspect("cat /etc/fstab")
        )
        self.assertIn(
            "iface eth0 inet dhcp", self.inspect("cat /etc/network/interfaces")
        )
        self.assertIn(
            ".ko:", self.inspect(f"cat /usr/lib/modules/{release}/modules.dep")
        )
        self.assertEqual(self.inspect("cat /etc/machine-id"), "")
        if p5.current().soc["soc_firmware"]:
            fw_rel = "/usr/lib/firmware/goke/gk6323-hdcp22-mcu-8051.bin"
            stat = self.inspect(f"stat {fw_rel}")
            self.assertIn("0644", stat)
            self.assertIn("Size: 17668", stat)
            dumped = self.work / "dumped-hdcp.bin"
            self.inspect(f"dump {fw_rel} {dumped}")
            self.assertEqual(
                hashlib.sha256(dumped.read_bytes()).hexdigest(),
                "529de43b7779c81a97abe23954fa84ef8b0a3713be99d9fc73705382625f9157",
            )
        archive = self.work / "base.tar"
        subprocess.run(["tar", "-cf", archive, "-C", self.stage, "."], check=True)
        self.output.unlink()
        self.build(archive)
        self.assertIn(str(uuid.UUID(int=311)), self.inspect("stats"))

    def test_without_bluetooth_overlay(self) -> None:
        """Keep the UART2 helper and its target links local to the board."""
        plan = p5.current()
        other = replace(plan, board={**plan.board, "board": "no-overlay"})
        p5.configure(self.stage, b"", other)
        self.assertEqual(list(self.stage.rglob("histb-bt-irq-affinity*")), [])

    def fixture_image(self) -> None:
        """Format the staged test tree without invoking the production assembler."""
        plan = p5.current()
        with self.output.open("wb") as stream:
            stream.truncate(4 * p5.MIB)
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
                self.stage,
                self.output,
            ],
            check=True,
        )

    def test_init(self) -> None:
        """Reject missing, dangling, cyclic and non-executable init on both paths."""
        self.modules(p5.current().board["release"])
        init = self.stage / "usr/sbin/init"
        init.unlink()
        for state in ("missing", "dangling", "cycle", "non-executable"):
            if state == "dangling":
                init.symlink_to("../lib/systemd/missing")
            elif state == "cycle":
                init.unlink()
                init.symlink_to("/sbin/init")
            elif state == "non-executable":
                init.unlink()
                init.symlink_to("../lib/systemd/systemd")
                self.systemd.chmod(0o644)
            with (
                self.subTest(state=state),
                self.assertRaisesRegex(ValueError, "/sbin/init"),
            ):
                self.build(self.stage)
            self.assertFalse(self.output.exists())
            self.fixture_image()
            job = self.work / state
            with (
                self.subTest(state=state),
                self.assertRaisesRegex(ValueError, "/sbin/init"),
            ):
                make(job, "test", {"rootfs": self.output})
            self.assertFalse(job.exists())
            self.output.unlink()

    def test_root_modules(self) -> None:
        """List only releases with real module indexes and refuse an empty list."""
        modules = self.stage / "usr/lib/modules"
        for release in ("5.10.0-test", "6.18.1-test", "6.19.0-test"):
            (modules / release).mkdir(parents=True)
        (modules / "5.10.0-test/modules.dep").touch()
        job = self.work / "job"
        self.fixture_image()
        with self.assertRaisesRegex(ValueError, "modules.dep"):
            make(job, "test", {"rootfs": self.output})
        self.assertFalse(job.exists())
        self.output.unlink()
        for release in ("6.18.1-test", "6.19.0-test"):
            (modules / release / "modules.dep").write_text("module.ko:\n")
        self.fixture_image()
        make(job, "test", {"rootfs": self.output})
        self.assertEqual(
            (job / "job.env").read_text(), "ROOTFS_KRELS=6.18.1-test,6.19.0-test\n"
        )
        subprocess.run(
            ["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=job, check=True
        )

    def test_private_job(self) -> None:
        """Root-only updates remain private even with a normal login umask."""
        self.modules(p5.current().board["release"])
        job = self.work / "usb"
        previous = os.umask(0o022)
        try:
            self.build(self.stage)
            make(job, "test", {"rootfs": self.output})
        finally:
            os.umask(previous)
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)
        self.assertEqual(job.stat().st_mode & 0o777, 0o700)
        for path in job.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600, path.name)

    def test_optional_keys(self) -> None:
        """Allow absent login keys and give each image a new UUID."""
        self.modules(p5.current().board["release"])
        ids = set()
        for _ in range(2):
            p5.assemble(self.stage, self.archive, None, self.output, 32)
            ids.add(
                next(
                    line
                    for line in self.inspect("stats").splitlines()
                    if "Filesystem UUID" in line
                )
            )
            self.assertEqual(self.inspect("cat /root/.ssh/authorized_keys"), "")
            self.output.unlink()
        self.assertEqual(len(ids), 2)

    def test_preserve_staged_keys(self) -> None:
        """Omitting keys keeps the staged file while applying the SSH policy."""
        self.modules(p5.current().board["release"])
        keys = self.stage / "root/.ssh/authorized_keys"
        keys.parent.mkdir(mode=0o700, parents=True)
        keys.write_bytes(self.public.read_bytes())
        keys.chmod(0o600)
        p5.assemble(self.stage, self.archive, None, self.output, 32)
        self.assertEqual(
            self.inspect("cat /root/.ssh/authorized_keys"), self.public.read_text()
        )
        policy = "etc/ssh/sshd_config.d/05-histb.conf"
        self.assertEqual(
            self.inspect(f"cat /{policy}"), (p5.OVERLAY / policy).read_text()
        )
        self.assertIn(
            "symlink",
            self.inspect(f"stat /{p5.SYSTEM}/multi-user.target.wants/ssh.service"),
        )

    def test_refuse(self) -> None:
        """Reject mismatched modules and preinstalled host private keys."""
        self.modules("wrong")
        baked = self.stage / "etc/ssh/ssh_host_ed25519_key"
        baked.touch()
        with self.assertRaisesRegex(ValueError, "host private"):
            self.build(self.stage)
        baked.unlink()
        with self.assertRaisesRegex(ValueError, "module member"):
            self.build(self.stage)
        self.assertFalse(self.output.exists())

    def test_soc_firmware_integrity(self) -> None:
        """Allow empty SoC firmware lists and reject tampered firmware digests."""
        plan = p5.current()
        self.modules(plan.board["release"])
        no_fw = replace(plan, soc={**plan.soc, "soc_firmware": []})
        p5.assemble(self.stage, self.archive, None, self.output, 32, plan=no_fw)
        self.assertEqual(
            self.inspect("stat /usr/lib/firmware/goke/gk6323-hdcp22-mcu-8051.bin"),
            "",
        )
        self.output.unlink()
        if plan.soc["soc_firmware"]:
            src_rel, dst_rel, _ = plan.soc["soc_firmware"][0].split()
            bad_fw = replace(
                plan,
                soc={
                    **plan.soc,
                    "soc_firmware": [f"{src_rel} {dst_rel} {'0' * 64}"],
                },
            )
            with self.assertRaisesRegex(ValueError, "firmware SHA-256 mismatch"):
                p5.assemble(
                    self.stage, self.archive, None, self.output, 32, plan=bad_fw
                )
            self.assertFalse(self.output.exists())

    def test_identity(self) -> None:
        """Apply a HiSTB identity to either wired interface name."""
        plan = p5.current()
        base = plan.layout["identity_offset"]
        text_copy = plan.layout["identity_format"] == "histb-v1"
        state = self.work / "state"
        device = self.work / "p3"
        compat = self.work / "compat"
        layout = self.work / "histb-layout"
        part = f"/dev/mmcblk0p{plan.layout['identity_partition']}"
        layout.write_text(p5.shell_layout(plan).replace(part, str(device)))
        (self.work / "start").write_text(str(plan.partition("identity")["start_lba"]))
        helper = (p5.OVERLAY / "usr/local/sbin/histb-hwconfig").read_text()
        for old, new in [
            ("/run/histb-hwconfig", state),
            ("/proc/device-tree/compatible", compat),
            ("/etc/histb-layout", layout),
            ("/sys/class/block/${device##*/}", self.work),
            ("/sys/class/net", self.work),
        ]:
            helper = helper.replace(old, str(new))
        helper = helper.replace("! -b ", "! -f ").replace(
            "ip link set", "echo link set"
        )
        addr = bytes([2, 0, 0, 0, 0, 1]).hex(":")
        record = encode({"MAC": addr, "SERIAL": "EXAMPLE_ONLY"}, plan)
        path = state / "identity"
        for interface in ("eth0", "end0"):
            compat.write_bytes(
                plan.board["compatible"][0].encode()
                + b"\x00"
                + (b"goke," if interface == "eth0" else b"hisilicon,")
                + b"chip\x00"
            )
            net = self.work / interface
            net.touch()
            device.write_bytes(record)
            run = subprocess.run(
                ["sh", "-c", helper], capture_output=True, text=True, timeout=3
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn("address " + addr, run.stdout)
            self.assertIn("INTERFACE=" + interface, path.read_text())
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            for offset in (base, base + 160) if text_copy else ():
                bad = bytearray(record)
                bad[offset] ^= 1
                device.write_bytes(bad)
                run = subprocess.run(
                    ["sh", "-c", helper], capture_output=True, text=True, timeout=3
                )
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertIn("address " + addr, run.stdout)
            device.write_bytes(bytes(base + 512))
            run = subprocess.run(
                ["sh", "-c", helper], capture_output=True, text=True, timeout=3
            )
            self.assertEqual(run.returncode, 0)
            self.assertIn("warning", run.stderr)
            self.assertNotIn("link set", run.stdout)
            self.assertFalse(path.exists())
            net.unlink()
