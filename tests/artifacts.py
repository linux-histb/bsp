#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Inspect emitted artifacts. No boot, loop devices, chroot or privileged operations."""

import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audio_contract import check_audio_modules, check_audio_nodes
from board_plan import TOP, Plan, current
from bootargs_tool import bootargs, check, encode
from flash_plan import check_daily
from hwconfig_tool import keys, profile
from image_contract import (
    check_modules,
    check_performance,
    component_hashes,
    unwrap,
    validate_memory,
)
from layout_header import partition_table, shell_layout
from media_contract import (
    check_cec_config,
    check_cec_modules,
    check_media_modules,
    check_media_nodes,
)
from package import assert_arm, check_nodes, verify_boot, words
from peripheral_contract import (
    check_cec_node,
    check_peripheral_modules,
    check_peripheral_nodes,
    storage_tier,
)
from snapshot import inputs
from sources import sha


def inspect_modules(archive: Path, *, plan: Plan, release: bool = True) -> int:
    """Read the installed tree without extracting or following links."""
    prefix = "usr/lib/modules/" + plan.board["release"] + "/"
    files = {}
    with subprocess.Popen(["zstd", "-dc", archive], stdout=subprocess.PIPE) as stream:
        with tarfile.open(fileobj=stream.stdout, mode="r|") as tables:
            for entry in tables:
                if entry.isdir():
                    continue
                path = entry.name.removeprefix(prefix)
                check(
                    entry.isfile()
                    and path != entry.name
                    and not Path(path).is_absolute()
                    and ".." not in Path(path).parts
                    and path not in files,
                    "invalid module archive",
                )
                files[path] = tables.extractfile(entry).read()
        check(stream.wait() == 0, "module decompression failed")
    if plan.board["audio_card"]:
        check_audio_modules(files, plan)
    if plan.board["has_media"]:
        check_media_modules(files, plan)
    if plan.board["has_cec"]:
        check_cec_modules(files, plan)
    check_peripheral_modules(files, plan)
    if release:
        keymaps = {
            name
            for name in files
            if name.startswith("kernel/drivers/media/rc/keymaps/")
            and name.endswith(".ko")
        }
        check(
            keymaps
            == (
                {f"kernel/drivers/media/rc/keymaps/{plan.board['rc_map']}.ko"}
                if plan.board["rc_map"]
                else set()
            ),
            "board IR keymaps",
        )
    return check_modules(plan, files)


def unpack(data: bytes, temporary: Path) -> dict[str, tuple[int, bytes]]:
    """Parse newc metadata and write only regular members for testing."""
    pos = 0
    entries = {}
    while data[pos : pos + 6] == b"070701":
        fields = [int(data[pos + 6 + 8 * i : pos + 14 + 8 * i], 16) for i in range(13)]
        mode, size, namesize = fields[1], fields[6], fields[11]
        name = data[pos + 110 : pos + 109 + namesize].decode().lstrip("/")
        if name == "TRAILER!!!":
            break
        check(
            name not in entries and ".." not in Path(name).parts and name,
            "invalid cpio member",
        )
        offset = (pos + 110 + namesize + 3) & ~3
        content = data[offset : offset + size]
        pos = (offset + size + 3) & ~3
        entries[name] = (mode, content)
        if mode & 0o170000 == 0o100000:
            path = temporary / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            path.chmod(mode & 0o777)
    else:
        raise ValueError("no cpio trailer")
    return entries


def main(folder: Path, plan: Plan | None = None) -> None:
    """Verify images, module ABI and packaged rescue tools."""
    plan = plan or current()
    info = json.loads((folder / "manifest.json").read_text())
    config = (folder / "kernel.config").read_text()
    if info["build_mode"] == "release":
        check_performance(plan, config)
    if plan.board["has_cec"]:
        check_cec_config(config, plan)
    check(info["sources_lock_sha256"] == sha(TOP / "sources.lock"), "stale lock")
    pinned = folder.parent / "pinned.json"
    check(sha(pinned) == info["pinned_json_sha256"], "pin hash")
    pins = json.loads(pinned.read_bytes())
    check(
        info["build_mode"] == pins["build_mode"]
        and info["source_state"] == pins["source_state"],
        "source record",
    )
    check(pins["inputs"] == inputs(plan), "changed board inputs")
    check(pins["sources"] == plan.sources, "source selection")
    check(info["board"] == plan.board["board"] == pins["board"], "wrong board")
    check(info["flash_enabled"] == plan.flash_enabled, "flash permission")
    provenance = json.loads((folder / "build-provenance.json").read_bytes())
    check(provenance["config"] == sha(folder / "kernel.config"), "config hash")
    sums = {
        filename: digest
        for digest, filename in (
            line.split("  ")
            for line in (folder / "SHA256SUMS").read_text().splitlines()
        )
    }
    check(set(sums) == {p.name for p in folder.iterdir()} - {"SHA256SUMS"}, "file list")
    for filename, digest in sums.items():
        check(sha(folder / filename) == digest, "bad sum " + filename)
    for name, usb in [
        ("bootargs-emmc.img", False),
        ("bootargs-usb-rescue.img", True),
    ]:
        if plan.layout["env_format"] == "none":
            check(not (folder / name).exists(), "unexpected env")
        else:
            check((folder / name).read_bytes() == encode(usb, plan), "env")
    with tempfile.TemporaryDirectory() as directory:
        temporary = Path(directory)
        for key, img, args in [
            ("daily", plan.layout["daily_file"], bootargs(plan)),
            ("rescue", plan.layout["usb_file"], bootargs(plan, True)),
        ]:
            data = (folder / img).read_bytes()
            inner = unwrap(plan, data)
            raw = gzip.decompress(inner[64:])
            verify_boot(data, raw, rescue=key == "rescue", plan=plan)
            if key == "daily":
                check_daily(data, plan)
            check(
                info[key]["sha256"] == sha(folder / img)
                and len(raw) == info[key]["raw_bytes"],
                "bundle",
            )
            blobs = {}
            last = 0
            for tag, metadata in sorted(
                info[key]["blobs"].items(), key=lambda item: item[1]["offset"]
            ):
                start = metadata["offset"]
                end = start + metadata["size"]
                check(
                    last <= start < end <= len(raw)
                    and hashlib.sha256(raw[start:end]).hexdigest()
                    == metadata["sha256"],
                    tag,
                )
                blobs[tag] = raw[start:end]
                last = end
            validate_memory(plan, blobs, len(raw), key == "rescue")
            first = min(item["offset"] for item in info[key]["blobs"].values())
            check(
                component_hashes(inner, raw, blobs, first)
                == info[key]["hashes"]
                == provenance[key],
                "provenance",
            )
            dtb = temporary / "test.dtb"
            dtb.write_bytes(blobs["arm64_dtb"])
            check(
                subprocess.check_output(["fdtget", dtb, "/chosen", "bootargs"])
                .decode()
                .strip()
                == args,
                "bootargs",
            )
            check(
                words("fdtget", dtb, "/", "compatible") == plan.board["compatible"],
                "board",
            )
            check(
                words("fdtget", dtb, "/chosen", "histb,board") == [plan.board["board"]],
                "board ID",
            )
            check_nodes(dtb, plan)
            if plan.board["audio_card"]:
                check_audio_nodes(dtb, plan.board["audio_card"], plan)
            if plan.board["has_media"]:
                check_media_nodes(dtb, plan)
            if plan.board["has_cec"]:
                check_cec_node(dtb, plan)
            check_peripheral_nodes(dtb, plan)
            properties = set(words("fdtget", "-p", dtb, "/chosen"))
            if key == "daily" and not plan.board["allow_daily_initrd"]:
                check(
                    not any(x.startswith("linux,initrd-") for x in properties),
                    "unexpected daily initrd",
                )
                continue
            check(
                "rdinit=/init" in args.split()
                and (key == "daily" or "root=/dev/" not in args),
                "rescue command line",
            )
            initrd = blobs["rescue_ramfs"]
            for suffix, addr in [
                ("start", plan.soc["initrd"]),
                ("end", plan.soc["initrd"] + len(initrd)),
            ]:
                check(
                    [
                        int(x, 16)
                        for x in words(
                            "fdtget",
                            "-t",
                            "x",
                            dtb,
                            "/chosen",
                            "linux,initrd-" + suffix,
                        )
                    ]
                    == [0, addr],
                    suffix,
                )
            if key == "daily":
                directory = temporary / "daily"
                directory.mkdir()
                daily = unpack(gzip.decompress(initrd), directory)
                check(
                    daily["init"][1] == (TOP / "rescue/daily-init").read_bytes()
                    and daily["etc/histb-layout"][1] == shell_layout(plan).encode(),
                    "daily initrd",
                )
                assert_arm(directory / "bin/busybox")
                continue
            entries = unpack(gzip.decompress(initrd), temporary)
            check(
                entries["etc/histb-layout"][1] == shell_layout(plan).encode()
                and entries["etc/histb-parts"][1] == partition_table(plan).encode(),
                "rescue layout",
            )
            for name in (
                "init",
                "bin/guard",
                "bin/lights",
                "bin/histb-storage-trng-audit" if plan.diagnostic else "bin/job",
                "bin/dhcp",
                "bin/blockdev",
                "bin/dropbear",
                "bin/e2fsck",
                "bin/busybox",
                "bin/sha256sum",
                "bin/dd",
                "bin/sh",
            ):
                check(entries[name][0] & 0o111, name)
            for name in (
                "guard",
                "blockdev",
                "dropbear",
                "dropbearkey",
                "e2fsck",
                "busybox",
            ):
                assert_arm(temporary / "bin" / name)
            for name in (temporary / "etc/insmod.list").read_text().splitlines():
                check(
                    words("modinfo", "-F", "vermagic", temporary / "lib/rescue" / name)[
                        0
                    ]
                    == plan.board["release"],
                    name,
                )
            check(
                ("etc/flash-enabled" in entries) == plan.flash_enabled,
                "rescue write policy",
            )
            if plan.diagnostic:
                check(
                    "bin/job" not in entries
                    and args.count(")ro")
                    == (
                        len(plan.layout["partitions"])
                        if plan.layout["partition_source"] == "cmdline"
                        else 0
                    ),
                    "read only",
                )
                check(
                    entries["etc/histb-diagnostic"][1].decode().strip()
                    == storage_tier(dtb, plan),
                    "tier",
                )
                check(
                    entries["bin/histb-diag"][1].removesuffix(b"\0")
                    == b"histb-storage-trng-audit",
                    "audit",
                )
                check(
                    b"blockdev --setro /dev/mmcblk0" in entries["init"][1], "disk guard"
                )
                check(b"rng" not in entries["etc/insmod.list"][1], "RNG autoload")
                assert_arm(temporary / "bin/histb-read")
                if plan.board["has_trng"]:
                    prefix = "lib/modules/" + plan.board["release"] + "/"
                    for name in (plan.soc["rng_module"], plan.soc["rng_core"]):
                        ko = temporary / prefix / name
                        check(
                            words("modinfo", "-F", "vermagic", ko)[0]
                            == plan.board["release"],
                            name,
                        )
            auth = entries["root/.ssh/authorized_keys"]
            check(
                auth[0] & 0o777 == 0o600 and auth[1].startswith(b"ssh-ed25519 "),
                "key permissions",
            )
            if "DEVICE_PROFILE" in os.environ:
                check(
                    auth[1]
                    == keys(
                        profile(Path(os.environ["DEVICE_PROFILE"]), plan)[
                            "SSH_AUTHORIZED_KEYS"
                        ]
                    ),
                    "key identity",
                )
            check(
                not any(
                    "host_key" in filename or "id_ed25519" in filename
                    for filename in entries
                ),
                "private key in image",
            )
            print(
                "cpio entries",
                len(entries),
                "initrd bytes",
                len(initrd),
                "Dropbear public key present",
            )
            if shutil.which("qemu-aarch64"):

                def emu(*cmd: str | Path, ok: tuple[int, ...] = (0,)) -> bytes:
                    """Run an ARM64 tool against its packaged dynamic loader."""
                    result = subprocess.run(
                        [
                            "qemu-aarch64",
                            "-L",
                            temporary,
                            temporary / "bin" / cmd[0],
                            *cmd[1:],
                        ],
                        capture_output=True,
                        timeout=8,
                    )
                    check(
                        result.returncode in ok,
                        (cmd, result.returncode, result.stderr[:120]),
                    )
                    return result.stdout + result.stderr

                output = emu("busybox", "--list").decode().splitlines()
                for entry, (_mode, metadata) in entries.items():
                    if (
                        entry.startswith("bin/")
                        and metadata.removesuffix(b"\0") == b"busybox"
                    ):
                        check(entry[4:] in output, "missing applet " + entry)
                script = (
                    "bin/histb-storage-trng-audit" if plan.diagnostic else "bin/job"
                )
                for name in ["init", script, "bin/lights", "bin/dhcp"]:
                    emu("busybox", "sh", "-n", temporary / name)
                check(
                    b"Dropbear" in emu("dropbear", "-h", ok=(0, 1)),
                    "Dropbear executable",
                )
                check(b"e2fsck" in emu("e2fsck", "-V"), "e2fsck executable")
                check(
                    b"blockdev" in emu("blockdev", "--version"), "blockdev executable"
                )
                check(
                    b"REFUSED" in emu("guard", "--simulate", ok=(1,)),
                    "production guard",
                )
                print("QEMU user: ARM64 tools and shell syntax OK, no hardware I/O")
        count = inspect_modules(
            folder / "modules.tar.zst",
            plan=plan,
            release=info["build_mode"] == "release",
        )
        print("Verified modules, aliases and dependency closure:", count)
        print("Artifact checks passed")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
