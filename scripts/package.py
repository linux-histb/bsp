#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Package one daily kernel and its RAM-only rescue sibling."""

import argparse
import gzip
import json
import re
import shutil
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

from board_plan import TOP, Plan, current
from bootargs_tool import bootargs, check, encode
from image_contract import (
    component_hashes,
    compress,
    unwrap,
    validate_memory,
    versions,
    wrap,
)
from layout_header import header, partition_table, shell_layout
from snapshot import verified_build
from sources import DEBS, checksum_lines, sha, validate

HEADER = struct.Struct(">7I4B32s")


def run(*args: str | Path, cwd: Path | None = None) -> bytes:
    """Return stdout only after a successful command."""
    return subprocess.check_output(args, cwd=cwd)


def words(*args: str | Path) -> list[str]:
    """Read fields from one tool invocation."""
    return run(*args).decode().strip().split()


def assert_arm(path: Path) -> None:
    """Require a little-endian AArch64 ELF object."""
    header = path.read_bytes()[:20]
    check(
        header[:6] == b"\x7fELF\x02\x01" and header[18:20] == b"\xb7\0",
        "not ARM64: " + path.name,
    )


def boot_bytes(raw: bytes, name: str, plan: Plan | None = None) -> bytes:
    """Wrap the trampoline in a reproducible standalone uImage."""
    plan = plan or current()
    check(len(name.encode()) < 32, "image name")
    check(
        0 < len(raw) < plan.soc["max_raw"]
        and plan.soc["entry"] + len(raw) < plan.soc["reserved"],
        "raw bundle overflow",
    )
    body = compress(raw)
    head = bytearray(
        HEADER.pack(
            0x27051956,
            0,
            0,
            len(body),
            plan.soc["entry"],
            plan.soc["entry"],
            zlib.crc32(body),
            17,
            2,
            1,
            1,
            name.encode(),
        )
    )
    struct.pack_into(">I", head, 4, zlib.crc32(head))
    return wrap(plan, bytes(head) + body)


def verify_boot(
    data: bytes, raw: bytes, *, rescue: bool = False, plan: Plan | None = None
) -> None:
    """Check the address, format, CRCs and decompressed payload."""
    plan = plan or current()
    check(
        64 < len(data) <= (plan.usb_limit if rescue else plan.kernel_limit), "boot size"
    )
    data = unwrap(plan, data)
    (
        magic,
        header_crc,
        timestamp,
        payload_size,
        load,
        entry,
        crc,
        osid,
        arch,
        kind,
        comp,
        _,
    ) = HEADER.unpack_from(data)
    check(
        payload_size == len(data) - 64,
        "boot size",
    )
    check(
        (magic, timestamp, load, entry, osid, arch, kind, comp)
        == (0x27051956, 0, plan.soc["entry"], plan.soc["entry"], 17, 2, 1, 1),
        "ARM32 standalone",
    )
    check(
        header_crc == zlib.crc32(data[:4] + bytes(4) + data[8:64])
        and crc == zlib.crc32(data[64:]),
        "CRC mismatch",
    )
    check(data[64:74] == bytes.fromhex("1f 8b 08 00 00 00 00 00 02 03"), "gzip header")
    check(gzip.decompress(data[64:]) == raw, "compression mismatch")


def build_bundle(
    work: Path,
    tmp: Path,
    initrd: Path | None = None,
    *,
    plan: Plan,
    rescue: bool = False,
) -> dict[str, object]:
    """Link and inspect one boot image, returning its component manifest."""
    check(
        (initrd is not None) == (rescue or plan.board["allow_daily_initrd"]),
        "initrd policy",
    )
    stem = "rescue" if rescue else "daily"
    dtb = tmp / (stem + ".dtb")
    shutil.copyfile(
        work
        / "obj/arch"
        / plan.soc["arch"]
        / "boot/dts"
        / plan.soc["dt_vendor"]
        / plan.board["dtb"],
        dtb,
    )
    args = bootargs(plan, rescue)
    run("fdtput", "-t", "s", dtb, "/chosen", "histb,board", plan.board["board"])
    run("fdtput", "-t", "s", dtb, "/chosen", "bootargs", args)
    if initrd is not None:
        for prop, offset in [("start", 0), ("end", initrd.stat().st_size)]:
            value = plan.soc["initrd"] + offset
            key = "linux,initrd-" + prop
            run("fdtput", "-t", "x", dtb, "/chosen", key, "0", f"{value:x}")
            check(
                [int(v, 16) for v in words("fdtget", "-t", "x", dtb, "/chosen", key)]
                == [0, value],
                key,
            )
    check(run("fdtget", dtb, "/chosen", "bootargs").decode().rstrip() == args, "chosen")
    check(
        words("fdtget", dtb, "/", "compatible") == plan.board["compatible"],
        "DT compatible",
    )
    check_nodes(dtb, plan)
    firmware = work / "tfa-out" / plan.soc["platform"] / "release/bl31.bin"
    image = work / "obj/arch" / plan.soc["arch"] / "boot/Image"
    blobs = {"arm64_bl31": firmware, "arm64_dtb": dtb, "arm64_image": image}
    if initrd is not None:
        check(
            plan.soc["initrd"] + initrd.stat().st_size < plan.soc["entry"],
            "RAM disk overlap",
        )
        blobs["rescue_ramfs"] = initrd
    defs = [
        "-D"
        + ("ARM64_RAMFS" if key == "rescue_ramfs" else key.upper())
        + "_BIN="
        + json.dumps(str(val))
        for key, val in blobs.items()
    ]
    defs.extend(
        f"-DHISTB_{key.upper()}={plan.soc[key]:#x}"
        for key in ("dtb", "image", "initrd", "bl31", "bl31_window")
    )
    run(
        "clang",
        "--target=armv7a-linux-gnueabi",
        "-c",
        "-x",
        "assembler-with-cpp",
        *defs,
        "-o",
        "boot.o",
        TOP / "boot" / plan.soc["trampoline"],
        cwd=tmp,
    )
    run(
        "ld.lld",
        "-m",
        "armelf_linux_eabi",
        "--build-id=none",
        f"-Ttext={plan.soc['entry']:#x}",
        "-e",
        "_start",
        "-o",
        "boot.elf",
        "boot.o",
        cwd=tmp,
    )
    run("llvm-objcopy", "-O", "binary", "boot.elf", "boot.bin", cwd=tmp)
    raw = (tmp / "boot.bin").read_bytes()
    symbols = {
        line.split()[2]: int(line.split()[0], 16)
        for line in run("llvm-nm", "-n", tmp / "boot.elf").decode().splitlines()
        if len(line.split()) == 3
    }
    for key in ("BL31", "DTB", "IMAGE") + (("INITRD",) if initrd else ()):
        check(symbols[key + "_ADDR"] == plan.soc[key.lower()], key + " address")
    check(symbols["_start"] == plan.soc["entry"], "entry")
    offsets = {}
    for key, path in blobs.items():
        start, end = (
            symbols[key] - plan.soc["entry"],
            symbols[key + "_end"] - plan.soc["entry"],
        )
        check(
            0 <= start < end <= len(raw) and raw[start:end] == path.read_bytes(),
            "embedded " + key,
        )
        offsets[key] = {"offset": start, "size": end - start, "sha256": sha(path)}
    payloads = {key: path.read_bytes() for key, path in blobs.items()}
    validate_memory(plan, payloads, len(raw), rescue)
    name = plan.board["rescue_name"] if rescue else "Linux-" + plan.board["release"]
    target = work / "dist" / ("rescue.img" if rescue else plan.layout["daily_file"])
    target.write_bytes(boot_bytes(raw, name, plan))
    data = target.read_bytes()
    verify_boot(data, raw, rescue=rescue, plan=plan)

    print(target.name, len(data), sha(target))
    return {
        "file": target.name,
        "bytes": len(data),
        "sha256": sha(target),
        "raw_bytes": len(raw),
        "hashes": component_hashes(
            unwrap(plan, data),
            raw,
            payloads,
            min(v["offset"] for v in offsets.values()),
        ),
        "blobs": offsets,
        "bootargs": args,
    }


def check_nodes(dtb: Path, plan: Plan | None = None) -> None:
    """Check enabled peripherals, radio identity and disabled slots in each DTB."""
    plan = plan or current()
    for node in plan.board["required_nodes"]:
        words("fdtget", "-p", dtb, node)
        check(words("fdtget", "-d", "okay", dtb, node, "status") == ["okay"], node)
    for node in plan.board["disabled_nodes"]:
        check(words("fdtget", dtb, node, "status") == ["disabled"], node)
    for link in plan.board["gpio_links"]:
        node, prop, bank, line, flags = link.split()
        handle = words("fdtget", "-t", "u", dtb, bank, "phandle")
        cells = words("fdtget", "-t", "u", dtb, node, prop)
        check(len(handle) == 1 and cells == [*handle, line, flags], link)
    for rule in plan.board["node_compatibles"]:
        node, expected = rule.split()
        check(words("fdtget", dtb, node, "compatible") == [expected], node)


def check_config(work: Path, plan: Plan) -> None:
    """Check the kernel requirements of the RAM rescue image."""
    actual = set((work / "obj/.config").read_text().splitlines())
    for line in (
        (TOP / plan.directory / "fragments" / plan.board["rescue_config"])
        .read_text()
        .splitlines()
    ):
        if line.startswith("CONFIG_"):
            check(line in actual, line + " required")


def make_ramfs(work: Path, tmp: Path, vault: Path, plan: Plan) -> Path:
    """Collect the rescue tools, shared libraries and module dependencies."""
    validate(vault, DEBS)
    packages = tmp / "pkg"
    for rel in sorted(DEBS):
        run("dpkg-deb", "-x", vault / rel, packages)
    (tmp / "layout.h").write_text(header(plan))
    run(
        "aarch64-linux-gnu-gcc",
        "-Os",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-fstack-protector-strong",
        "-Wl,-z,relro,-z,now",
        "-s",
        "-I",
        tmp,
        "-o",
        tmp / "guard",
        TOP / "rescue/flash.c",
    )
    files = {}
    dirs = {
        "/dev",
        "/proc",
        "/sys",
        "/usb",
        "/run",
        "/tmp",
    }

    def add(dst: str, src: str | Path, mode: str = "0755", link: bool = False) -> None:
        """Reserve a unique archive path with an explicit mode."""
        check(dst not in files, "duplicate " + dst)
        files[dst] = ("slink" if link else "file", str(src), mode)

    def text(dst: str, data: str | bytes, mode: str = "0644") -> None:
        """Stage a generated file for gen_init_cpio."""
        f = tmp / ("text" + str(len(files)))
        f.write_bytes(data if isinstance(data, bytes) else data.encode())
        add(dst, f, mode)

    add("/bin/busybox", packages / "usr/bin/busybox")
    assert_arm(packages / "usr/bin/busybox")
    apps = """
        [ cat echo grep hostname insmod mdev mount readlink sh sha256sum
        sleep sync touch umount usleep
    """
    for app in apps.split():
        add("/bin/" + app, "busybox", "0777", True)
    for d in ["/sbin", "/usr/bin", "/usr/sbin"]:
        add(d, "/bin", "0777", True)
    for s in ("init", "lights", "job"):
        add("/init" if s == "init" else "/bin/" + s, TOP / "rescue" / s)

    def elf(dst: str, src: Path) -> None:
        """Follow ELF dependencies only inside the verified package tree."""
        assert_arm(src)
        add(dst, src)
        dyn = run("aarch64-linux-gnu-readelf", "-Wd", src).decode()
        for library in re.findall(r"NEEDED.*?\[(.*?)\]", dyn):
            dstlib = "/lib/" + library
            if dstlib not in files:
                f = (packages / "usr/lib/aarch64-linux-gnu" / library).resolve()
                check(f.is_relative_to(packages), "escaping library")
                elf(dstlib, f)

    elf("/bin/guard", tmp / "guard")
    for exe in ("sbin/e2fsck", "sbin/blockdev"):
        elf("/bin/" + Path(exe).name, packages / "usr" / exe)
    check("/lib/ld-linux-aarch64.so.1" in files, "loader")
    text("/etc/hostname", plan.board["rescue_hostname"] + "\n")
    text("/etc/histb-layout", shell_layout(plan))
    text("/etc/histb-parts", partition_table(plan))
    text("/etc/rescue-file", plan.layout["usb_file"] + "\n")
    if plan.flash_enabled:
        text("/etc/flash-enabled", "1\n")
    text(
        "/etc/motd",
        f"[{plan.board['board']} USB RESCUE]\n"
        "eMMC partitions are not mounted. See /run/flash.log.\n",
    )
    modules = work / "stage/usr/lib/modules" / plan.board["release"]
    deps = {
        module_path: dependencies.split()
        for module_path, dependencies in (
            line.split(":", 1)
            for line in (modules / "modules.dep").read_text().splitlines()
        )
    }
    ordered = []

    def take(module_path: str) -> None:
        """Visit module dependencies before their consumer."""
        if module_path in ordered:
            return
        for dependency in deps[module_path]:
            take(dependency)
        ordered.append(module_path)

    for mod in plan.board["rescue_modules"]:
        matches = [
            module_path for module_path in deps if Path(module_path).name == mod + ".ko"
        ]
        check(len(matches) == 1, mod)
        take(matches[0])
    for mod in ordered:
        assert_arm(modules / mod)
        check(
            words("modinfo", "-F", "vermagic", modules / mod)[0]
            == plan.board["release"],
            "module ABI",
        )
        add("/lib/rescue/" + Path(mod).name, modules / mod, "0644")
    text(
        "/etc/insmod.list",
        "".join(Path(module_path).name + "\n" for module_path in ordered),
    )
    for dst in list(files) + list(dirs):
        dirs.update(str(parent) for parent in Path(dst).parents if str(parent) != "/")
    spec = [f"dir {d} 0755 0 0" for d in sorted(dirs)]
    spec += ["nod /dev/console 0600 0 0 c 5 1", "nod /dev/null 0666 0 0 c 1 3"]
    spec += [
        f"{kind} {d} {src} {mode} 0 0" for d, (kind, src, mode) in sorted(files.items())
    ]
    (tmp / "spec").write_text("\n".join(spec) + "\n")
    newc = run(work / "obj/usr/gen_init_cpio", "-t", "0", tmp / "spec")
    names = run_cpio(newc)
    check(
        all(member.lstrip("/") in names for member in files),
        "missing cpio entry",
    )
    initrd = tmp / "root.cpio.gz"
    initrd.write_bytes(compress(newc))
    return initrd


def daily_ramfs(work: Path, tmp: Path, plan: Plan) -> Path:
    """Package only the root validation helper, static BusyBox and layout."""
    layout = tmp / "histb-layout"
    layout.write_text(shell_layout(plan))
    spec = tmp / "daily.spec"
    spec.write_text(
        "".join(
            f"dir /{d} 0755 0 0\n"
            for d in ("dev", "etc", "proc", "sys", "bin", "newroot")
        )
        + "nod /dev/console 0600 0 0 c 5 1\n"
        + f"file /bin/busybox {tmp}/pkg/usr/bin/busybox 0755 0 0\n"
        + f"file /init {TOP}/rescue/daily-init 0755 0 0\n"
        + f"file /etc/histb-layout {layout} 0644 0 0\n"
    )
    archive = run(work / "obj/usr/gen_init_cpio", "-t", "0", spec)
    dest = tmp / "daily.cpio.gz"
    dest.write_bytes(compress(archive))
    return dest


def run_cpio(data: bytes) -> set[str]:
    """List archive members without extracting files."""
    result = subprocess.run(
        ["cpio", "-it", "--quiet"], input=data, capture_output=True, check=True
    )
    return set(result.stdout.decode().splitlines())


def artifact_names(plan: Plan) -> set[str]:
    """Return the exact payload set authenticated by the checksum file."""
    names = {
        plan.layout["daily_file"],
        "rescue.img",
        "kernel.config",
        "Module.symvers",
        "modules.tar.zst",
        "provenance.json",
        "manifest.json",
    }
    if plan.layout["env_format"] != "none":
        names.add("bootargs.img")
    return names


def check_dist(dist: Path, plan: Plan, *, complete: bool) -> None:
    """Reject foreign files and links before writing or verifying artifacts."""
    expected = artifact_names(plan) | {"SHA256SUMS"}
    entries = list(dist.iterdir())
    actual = {p.name for p in entries}
    check(
        not dist.is_symlink()
        and (actual == expected if complete else actual <= expected)
        and all(p.is_file() and not p.is_symlink() for p in entries),
        "unexpected or missing distribution artifacts",
    )


def checksums(dist: Path, plan: Plan) -> bytes:
    """Hash only board-declared files, in canonical order."""
    return checksum_lines({name: sha(dist / name) for name in artifact_names(plan)})


def main() -> None:
    """Assemble both images and write the digest list last."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--vault", required=True, type=Path)
    options = parser.parse_args()
    plan = current()
    work = options.work.resolve()
    dist = work / "dist"
    pinned = verified_build(work, plan)
    check_config(work, plan)
    check_dist(dist, plan, complete=False)
    (dist / "SHA256SUMS").unlink(missing_ok=True)
    for name in ("modules.tar.zst", "Module.symvers", ".config"):
        shutil.copyfile(
            work / "obj" / name, dist / ("kernel.config" if name == ".config" else name)
        )
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        staging = Path(tmp)
        initrd = make_ramfs(work, staging, options.vault, plan)
        daily = (
            daily_ramfs(work, staging, plan)
            if plan.board["allow_daily_initrd"]
            else None
        )
        info = {
            "board": plan.board["board"],
            "layout": plan.layout["kind"],
            "kernel": plan.board["release"],
            "sources_lock_sha256": sha(TOP / "sources.lock"),
            "daily": build_bundle(work, staging, daily, plan=plan),
            "rescue": build_bundle(work, staging, initrd, plan=plan, rescue=True),
            "pinned_json_sha256": sha(work / "pinned.json"),
            "hardware_tested": False,
            "flash_enabled": plan.flash_enabled,
            "build_mode": pinned["build_mode"],
            "source_state": pinned["source_state"],
            "usb_file": plan.layout["usb_file"],
        }
    config_lines = (dist / "kernel.config").read_text().splitlines()
    probes = {
        key: int(value)
        for key, _, value in (line.partition("=") for line in config_lines)
        if key
        in {
            "CONFIG_RUSTC_VERSION",
            "CONFIG_RUSTC_LLVM_VERSION",
            "CONFIG_PAHOLE_VERSION",
        }
    }
    provenance = {
        "kernel_probes": probes,
        "versions": pinned["compile_versions"],
        "packaging_versions": versions(),
        "board": plan.board["board"],
        "config": sha(dist / "kernel.config"),
        "daily": info["daily"]["hashes"],
        "rescue": info["rescue"]["hashes"],
    }
    (dist / "provenance.json").write_text(
        json.dumps(provenance, sort_keys=True, indent=2) + "\n"
    )
    print("Build provenance", json.dumps(provenance, sort_keys=True))
    if plan.layout["env_format"] != "none":
        (dist / "bootargs.img").write_bytes(encode(usb=True, plan=plan))
    (dist / "manifest.json").write_text(
        json.dumps(info, indent=2, sort_keys=True) + "\n"
    )
    (dist / "SHA256SUMS").write_bytes(checksums(dist, plan))
    check_dist(dist, plan, complete=True)


if __name__ == "__main__":
    main()
