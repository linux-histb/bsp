#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build a private HiSTB ext4 image from trusted Debian and BSP inputs."""

import argparse
import hashlib
import os
import subprocess
import sys
import tarfile
import tempfile
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from board_plan import MIB, Plan, current
from bootargs_tool import check
from flash_plan import check_init, check_rootfs
from hwconfig_tool import private_output
from image_contract import check_modules
from layout_header import shell_layout
from sources import sha

TOP = Path(__file__).resolve().parents[1]
OVERLAY = TOP / "rootfs/overlay"
SYSTEM = "etc/systemd/system"


def dest(root: Path, name: str) -> Path:
    """Disallow staging writes through symlinks or hard links."""
    path = root / name
    check(path.is_relative_to(root) and ".." not in path.parts, name)
    check(path.resolve() == path and not path.is_symlink(), f"linked path: {name}")
    if path.is_file():
        check(path.stat().st_nlink == 1, f"shared file: {name}")
    return path


def put(root: Path, name: str, data: bytes, mode: int = 0o644) -> None:
    """Replace an ordinary staged file with known permissions."""
    path = dest(root, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        check(path.is_file(), name)
        path.unlink()
    path.write_bytes(data)
    path.chmod(mode)


def populate(root: Path, source: Path) -> None:
    """Copy the trusted input to a private workspace, preserving numeric owners."""
    root.mkdir()
    if source.is_dir():
        check(not root.is_relative_to(source.resolve()), "output inside staged root")
        subprocess.run(["cp", "-a", str(source) + "/.", root], check=True)
    else:
        check(source.is_file(), "expected a root directory or rootfs.tar")
        subprocess.run(
            [
                "tar",
                "-xf",
                source,
                "-C",
                root,
                "--numeric-owner",
                "--same-permissions",
                "--anchored",
                "--exclude=./dev/*",
                "--exclude=dev/*",
            ],
            check=True,
        )
    root.chmod(0o755)
    check(
        not any(dest(root, "etc/ssh").glob("ssh_host_*_key")),
        "remove SSH host private keys",
    )
    for unit in ("ssh", "networking"):
        check(
            (root / f"usr/lib/systemd/system/{unit}.service").is_file(),
            f"missing {unit}.service",
        )
    check((root / "usr/sbin/ifup").is_file(), "missing ifupdown")


def install_modules(root: Path, archive: Path, plan: Plan) -> None:
    """Install the selected release after checking every ELF, alias and dependency."""
    prefix = "usr/lib/modules/" + plan.board["release"] + "/"
    check(
        not dest(root, prefix).exists(), "use a fresh root without this module release"
    )
    files = {}
    with subprocess.Popen(
        ["zstd", "-dc", "--", archive], stdout=subprocess.PIPE
    ) as proc:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as tree:
            for entry in tree:
                if entry.isdir():
                    continue
                name = entry.name.removeprefix(prefix)
                check(
                    entry.isfile()
                    and name != entry.name
                    and str(Path(name)) == name
                    and not Path(name).is_absolute()
                    and ".." not in Path(name).parts
                    and name not in files,
                    "unexpected module member",
                )
                files[name] = tree.extractfile(entry).read()
        check(proc.wait() == 0, "module decompression")
    check(
        all(
            files.get(key)
            for key in (
                "modules.dep",
                "modules.dep.bin",
                "modules.alias",
                "modules.alias.bin",
            )
        ),
        "missing depmod indexes",
    )
    check_modules(plan, files)
    for name, data in sorted(files.items()):
        put(root, prefix + name, data)


def install_firmware(root: Path, plan: Plan, base: Path = TOP) -> None:
    """Install SHA-256-verified SoC firmware files declared in soc.toml."""
    chip_dir = base / "boards" / plan.board["soc_vendor"] / plan.soc["chip"]
    for entry in plan.soc["soc_firmware"]:
        fields = entry.split()
        check(len(fields) == 3, "invalid soc_firmware")
        src_rel, dst_rel, expected = fields
        src = chip_dir / src_rel
        check(
            dst_rel.startswith("usr/lib/firmware/")
            and not chip_dir.is_symlink()
            and not src.parent.is_symlink()
            and not src.is_symlink()
            and src.is_file()
            and src.resolve().is_relative_to(chip_dir.resolve()),
            src_rel,
        )
        data = src.read_bytes()
        check(
            bool(data) and hashlib.sha256(data).hexdigest() == expected,
            f"firmware SHA-256 mismatch: {src_rel}",
        )
        put(root, dst_rel, data, 0o644)


def configure(root: Path, auth: bytes, plan: Plan, base: Path = TOP) -> None:
    """Layer generic and board-specific files before binding the selected layout."""
    install_firmware(root, plan, base)
    for overlay in (OVERLAY, base / plan.directory / "overlay"):
        if overlay.is_symlink():
            raise ValueError("Refuse linked overlay")
        for path in sorted(overlay.rglob("*")):
            if path.is_symlink():
                raise ValueError("Refuse linked overlay file")
            if not path.is_file() or ("zram" in path.name and not plan.board["zram"]):
                continue
            data = path.read_bytes()
            if path == overlay / "etc/fstab":
                data = data.replace(b"@ROOT_LABEL@", plan.layout["root_label"].encode())
            put(
                root,
                path.relative_to(overlay).as_posix(),
                data,
                0o755 if path.stat().st_mode & 0o111 else 0o644,
            )
    put(root, "etc/histb-layout", shell_layout(plan).encode())
    check(
        ("LABEL=" + plan.layout["root_label"] + " / ext4 ")
        in (root / "etc/fstab").read_text(),
        "root volume label mismatch",
    )
    put(root, "etc/machine-id", b"")
    dbus = dest(root, "var/lib/dbus")
    if dbus.is_dir():
        (dbus / "machine-id").unlink(missing_ok=True)
        (dbus / "machine-id").symlink_to("/etc/machine-id")
    if auth:
        for name in ("root", "root/.ssh"):
            d = dest(root, name)
            d.mkdir(exist_ok=True)
            d.chmod(0o700)
        put(root, "root/.ssh/authorized_keys", auth, 0o600)

    units = [
        ("histb-hwconfig", "sysinit"),
        ("histb-ssh-hostkeys", "multi-user"),
        ("ssh", "multi-user"),
        ("networking", "multi-user"),
    ]
    if plan.board["zram"]:
        units.append(("histb-zram", "multi-user"))
    if (
        base / plan.directory / "overlay" / SYSTEM / "histb-bt-irq-affinity.service"
    ).is_file():
        # The UART IRQ may only be requested when the HCI driver binds.
        for target in ("multi-user", "bluetooth"):
            units.append(("histb-bt-irq-affinity", target))
    socket = dest(root, SYSTEM + "/sockets.target.wants") / "ssh.socket"
    if socket.is_symlink():
        socket.unlink()
    for name, target in units:
        unit = name + ".service"
        directory = dest(root, f"{SYSTEM}/{target}.target.wants")
        directory.mkdir(parents=True, exist_ok=True)
        link = directory / unit
        if link.is_symlink():
            link.unlink()
        location = "usr/lib/systemd/system" if name in {"ssh", "networking"} else SYSTEM
        link.symlink_to(os.path.relpath(root / location / unit, directory))


def assemble(
    source: Path,
    modules: Path,
    public: Path | None,
    output: Path,
    size_mib: int,
    filesystem_id: uuid.UUID | None = None,
    *,
    plan: Plan | None = None,
) -> None:
    """Build a new ordinary file without mounting a device or changing inputs."""
    plan = plan or current()
    check(32 <= size_mib <= 1024, "expected 32 to 1024 MiB")
    check(not output.exists() and not output.is_symlink(), "output already exists")
    auth = b""
    if public is not None:
        check(public.is_file(), "expected a public key file")
        for line in public.read_bytes().splitlines():
            if not line.strip() or line.lstrip().startswith(b"#"):
                continue
            result = subprocess.run(
                ["ssh-keygen", "-l", "-f", "-"], input=line + b"\n", capture_output=True
            )
            check(result.returncode == 0, "invalid public key")
            auth += line + b"\n"
        check(auth, "empty public key file")
    epoch = max(1, int(os.environ.get("SOURCE_DATE_EPOCH", "1700000000")))
    check(epoch < 2**31, "timestamp out of range")
    env = dict(os.environ, E2FSPROGS_FAKE_TIME=str(epoch), LC_ALL="C", TZ="UTC")
    volume = str(filesystem_id or uuid.uuid4())
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        tmp = Path(folder).resolve()
        root = tmp / "stage"
        populate(root, source)
        install_modules(root, modules, plan)
        configure(root, auth, plan)
        check_init(root)
        subprocess.run(
            ["find", root, "-exec", "touch", "-h", "-d", f"@{epoch}", "{}", "+"],
            check=True,
        )
        image = tmp / "rootfs.img"
        with private_output(image) as f:
            f.truncate(size_mib * MIB)
        image.chmod(0o600)
        subprocess.run(
            [
                "mke2fs",
                "-q",
                "-t",
                "ext4",
                "-b",
                "4096",
                "-L",
                plan.layout["root_label"],
                "-U",
                volume,
                "-E",
                f"hash_seed={volume},lazy_itable_init=0,lazy_journal_init=0",
                "-d",
                root,
                image,
            ],
            env=env,
            check=True,
        )
        subprocess.run(
            ["e2fsck", "-fn", image], env=env, check=True, stdout=subprocess.DEVNULL
        )
        check_rootfs(image, plan)
        os.link(image, output)
    print(sha(output), output.name)


def main() -> None:
    """Select a Debian root, matching modules and optional administrator keys."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--rootfs", type=Path, required=True, help="staged directory or rootfs.tar"
    )
    parser.add_argument("--modules", type=Path, required=True)
    parser.add_argument("--authorized-keys", type=Path)
    parser.add_argument(
        "--uuid", type=uuid.UUID, help="fixed UUID for offline comparisons"
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--size-mib", type=int, default=1024)
    args = parser.parse_args()
    if os.geteuid():
        parser.error("run as root to preserve Debian users and file owners")
    os.umask(0o022)
    assemble(
        args.rootfs,
        args.modules,
        args.authorized_keys,
        args.output,
        args.size_mib,
        args.uuid,
    )


if __name__ == "__main__":
    main()
