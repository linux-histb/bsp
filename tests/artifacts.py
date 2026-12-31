#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Inspect emitted artifacts. No boot, loop devices, chroot or privileged operations."""

import gzip
import hashlib
import json
import re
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
from package import assert_arm, check_dist, check_nodes, checksums, verify_boot, words
from peripheral_contract import (
    check_cec_node,
    check_peripheral_modules,
    check_peripheral_nodes,
)
from snapshot import inputs
from sources import sha
from uboot_provenance import VARIANTS, eligible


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


def verify_files(folder: Path, plan: Plan) -> None:
    """Reject missing, additional or duplicate checksum entries and artifacts."""
    check_dist(folder, plan, complete=True)
    check(
        (folder / "SHA256SUMS").read_bytes() == checksums(folder, plan),
        "bad checksum list",
    )


def check_provenance(folder: Path, pins: dict, provenance: dict, plan: Plan) -> None:
    """Bind packaged objects and original compiler versions to the completion pin."""
    check(
        provenance["versions"] == pins["compile_versions"]
        and provenance["versions"]
        and provenance["packaging_versions"],
        "compiler provenance",
    )
    check(
        set(provenance)
        == {
            "board",
            "config",
            "versions",
            "packaging_versions",
            "kernel_probes",
            "daily",
            "rescue",
        }
        and all(
            re.fullmatch(r"[A-Za-z0-9_+.-]+", key)
            and re.fullmatch(r"[0-9a-f.]+", value)
            for field in ("versions", "packaging_versions")
            for key, value in provenance[field].items()
        )
        and all(
            re.fullmatch("CONFIG_[A-Z0-9_]+", key) and isinstance(value, int)
            for key, value in provenance["kernel_probes"].items()
        ),
        "unexpected provenance metadata",
    )
    compiled = pins["compiled_sha256"]
    for variant in VARIANTS:
        pinned = {k: v for k, v in compiled.items() if k.startswith(variant + "/")}
        if pinned:
            check(eligible(folder.parent, plan, variant) == pinned, "U-Boot pin")
    for name in ("kernel.config", "Module.symvers", "modules.tar.zst"):
        check(sha(folder / name) == compiled[name], "compiled " + name)
    for kind in ("daily", "rescue"):
        for name in ("arm64_image", "arm64_bl31"):
            check(provenance[kind][name] == compiled[name], "compiled " + name)


def main(folder: Path, plan: Plan | None = None) -> None:
    """Verify images, module ABI and packaged rescue tools."""
    plan = plan or current()
    verify_files(folder, plan)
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
    provenance = json.loads((folder / "provenance.json").read_bytes())
    check_provenance(folder, pins, provenance, plan)
    check(provenance["config"] == sha(folder / "kernel.config"), "config hash")
    check(
        info["kernel"] == plan.board["release"]
        and info["layout"] == plan.layout["kind"]
        and info["usb_file"] == plan.layout["usb_file"]
        and info["hardware_tested"] is False
        and provenance["board"] == info["board"],
        "board metadata",
    )
    if plan.layout["env_format"] != "none":
        check(
            (folder / "bootargs.img").read_bytes() == encode(usb=True, plan=plan), "env"
        )
    with tempfile.TemporaryDirectory() as directory:
        temporary = Path(directory)
        for key, img, args in [
            ("daily", plan.layout["daily_file"], bootargs(plan)),
            ("rescue", "rescue.img", bootargs(plan, True)),
        ]:
            data = (folder / img).read_bytes()
            inner = unwrap(plan, data)
            raw = gzip.decompress(inner[64:])
            verify_boot(data, raw, rescue=key == "rescue", plan=plan)
            if key == "daily":
                check_daily(data, plan)
            check(
                info[key]["file"] == img
                and info[key]["bytes"] == len(data)
                and info[key]["bootargs"] == args
                and info[key]["sha256"] == sha(folder / img)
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
                and entries["etc/histb-parts"][1] == partition_table(plan).encode()
                and entries["etc/rescue-file"][1]
                == (plan.layout["usb_file"] + "\n").encode(),
                "rescue layout",
            )
            for name in (
                "init",
                "bin/guard",
                "bin/lights",
                "bin/job",
                "bin/blockdev",
                "bin/e2fsck",
                "bin/busybox",
                "bin/sha256sum",
                "bin/sh",
            ):
                check(entries[name][0] & 0o111, name)
            for name in (
                "guard",
                "blockdev",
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
            for name in ("init", "bin/job", "bin/lights"):
                check(
                    entries[name][1] == (TOP / "rescue" / Path(name).name).read_bytes(),
                    name,
                )
            for name, (_, data) in entries.items():
                check(
                    not any(
                        marker in name
                        for marker in (
                            ".ssh",
                            "authorized_keys",
                            "host_key",
                            "id_ed25519",
                            "dropbear",
                            "dhcp",
                        )
                    )
                    and b"ssh-ed25519 " not in data
                    and b"PRIVATE KEY-----" not in data,
                    "network service or key in rescue: " + name,
                )
            print(
                "Offline rescue: cpio entries",
                len(entries),
                "initrd bytes",
                len(initrd),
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
                for name in ["init", "bin/job", "bin/lights"]:
                    emu("busybox", "sh", "-n", temporary / name)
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
    main(Path(sys.argv[1]))
