# SPDX-License-Identifier: GPL-2.0-only
"""Test private provisioning on files, without a device or a mount."""

import base64
import os
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rootfs"))
import assemble_p5 as p5
from hwconfig_tool import encode


class RootImage(unittest.TestCase):
    """Build two small filesystems from the same synthetic package tree."""

    def setUp(self) -> None:
        """Use non-executable placeholders for Debian files and fake module metadata."""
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
        archive = self.work / "base.tar"
        subprocess.run(["tar", "-cf", archive, "-C", self.stage, "."], check=True)
        self.output.unlink()
        self.build(archive)
        self.assertIn(str(uuid.UUID(int=311)), self.inspect("stats"))

    def test_optional_keys(self) -> None:
        """Accept a prepared login policy and give each image a new UUID."""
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
