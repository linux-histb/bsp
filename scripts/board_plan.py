#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Resolve one board, its SoC and only the sources it actually needs."""

import hashlib
import json
import os
import re
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TypedDict, get_args, get_origin, get_type_hints

TOP = Path(__file__).resolve().parents[1]
LOCK = json.loads((TOP / "sources.lock").read_bytes())
MIB = 1 << 20


class Board(TypedDict):
    """Board-specific inputs and runtime requirements."""

    board: str
    soc: str
    soc_vendor: str
    upstream: str
    defconfig: str
    uboot_defconfig: str
    release_config: str
    zram: bool
    zram_size: str
    emmc_mode: str
    emmc_hz: int
    emmc_bus_width: int
    has_trng: bool
    has_cec: bool
    has_media: bool
    media_pool: str
    cma_base: int
    cma_size: int
    audio_card: str
    rc_map: str
    gpio_line_names: list[str]
    led_lines: list[str]
    dtb: str
    release: str
    compatible: list[str]
    required_modules: list[str]
    modaliases: list[str]
    rescue_modules: list[str]
    rescue_config: str
    required_nodes: list[str]
    node_compatibles: list[str]
    disabled_nodes: list[str]
    gpio_links: list[str]
    forbidden_modules: list[str]
    console: str
    root_args: str
    ram_args: str
    baudrate: int
    bootdelay: int
    identity_header: str
    profile: str
    rescue_name: str
    rescue_hostname: str
    kernel_tools: list[str]
    post_build_tests: list[str]
    flash_enabled: bool
    maturity: str
    external_modules: list[str]
    allow_daily_initrd: bool
    audio_links: list[str]
    led_names: list[str]
    reserved_ir_keys: list[int]
    pmoc_wake_keys: list[int]
    pmoc_ir_protocol: str
    pmoc_led_mode: str
    pmoc_led_bank: int
    pmoc_led_power: int
    pmoc_led_status: int
    uboot_dtb_mode: str
    uboot_main_reg: str
    uboot_reg_slots: list[str]
    source_overrides: dict[str, dict[str, str]]
    source_patches: dict[str, list[str]]


class Soc(TypedDict):
    """Memory map and supported firmware ABI."""

    chip: str
    platform: str
    arch: str
    dt_vendor: str
    packer: str
    trampoline: str
    bl31: int
    bl31_window: int
    dtb: int
    dtb_limit: int
    image: int
    initrd: int
    entry: int
    reserved: int
    max_transfer: int
    usb_buffer: int
    usb_chunk: int
    usb_chunks: int
    usb_lmb_start: int
    usb_pgood_delay: int
    max_raw: int

    uboot_tool: str
    aux_firmware: str
    aux_offset: int
    aux_bytes: int
    aux_sha256: str
    soc_firmware: list[str]
    gpio_banks: list[str]
    emmc_node: str
    ir_node: str
    rng_node: str
    rng_provider: str
    rng_module: str
    rng_core: str
    peripheral_drivers: list[str]
    peripheral_modules: list[str]
    led_modules: list[str]
    aiao_node: str
    audio_codecs: list[str]
    audio_drivers: list[str]
    audio_properties: list[str]
    cma_limit: int
    media_modules: list[str]
    media_devices: list[str]
    cec_modules: list[str]
    cec_config: list[str]
    cec_node: str
    cec_properties: list[str]
    handles: list[str]
    controllers: list[str]
    peripheral_properties: list[str]
    emmc_hs_properties: list[str]


class Partition(TypedDict):
    """One explicitly numbered eMMC extent, measured in 512-byte sectors."""

    index: int
    name: str
    start_lba: int
    num_sectors: int


class ProtectedRange(TypedDict):
    """Absolute eMMC extent which no write window may overlap."""

    start_lba: int
    num_sectors: int


class NormalizedLayout(TypedDict):
    """All offsets relative to a partition are bytes. Absolute addresses are LBAs."""

    kind: str
    sector_size: int
    min_sectors: int
    disk_sectors: int
    partitions: list[Partition]
    kernel_partition: int
    kernel_window_bytes: int
    identity_partition: int
    identity_offset: int
    identity_format: str
    root_partition: int
    env_partition: int
    env_format: str
    env_copy: int
    env_bytes: int
    protected_ranges: list[ProtectedRange]
    daily_file: str
    usb_file: str
    root_label: str
    outer_container: str
    inner_load: int
    load: int
    partition_source: str


def number(index: int | str) -> int:
    """Canonicalize numeric and pN partition references."""
    if isinstance(index, str) and re.fullmatch(r"p[1-9][0-9]*", index):
        index = int(index[1:])
    if type(index) is not int or not 1 <= index <= 255:
        raise ValueError("Invalid partition index")
    return index


def normalize_layout(path: Path, soc: Soc) -> NormalizedLayout:
    """Translate both disk formats and bound every permitted write."""
    data = tomllib.loads(path.read_text())
    if "layout" in data and "kind" not in data:
        data["kind"] = data.pop("layout")
    if "load" in data and "inner_load" not in data:
        data["inner_load"] = data.pop("load")
    data.setdefault("daily_file", "kernel.img")
    data.setdefault("outer_container", "uimage")
    data.setdefault("inner_load", soc["image"] - 64)
    if type(data["inner_load"]) is not int:
        raise ValueError("Invalid load address")
    if "load" in data:
        raise ValueError("Conflicting load addresses")
    data["load"] = data["inner_load"] - (
        16384 if data["outer_container"] == "android-v1-16k" else 0
    )
    legacy = data["kind"] == "emmc-5part"
    if legacy:
        sizes = data.pop("sizes_mib")
        names = data.pop("names")
        disk = data.pop("disk_mib")
        if (
            names != ["fastboot", "bootargs", "hwconfig", "kernel", "rootfs"]
            or len(sizes) != 5
            or any(type(x) is not int for x in sizes)
            or type(disk) is not int
            or sizes[-1] != -1
            or min(sizes[:4]) <= 0
            or sizes[1:3] != [1, 1]
            or disk <= sum(sizes[:4])
            or data["env_copy"] != MIB // 2
        ):
            raise ValueError("Unsupported storage geometry")
        data.update(
            partitions=[
                dict(
                    index=i + 1,
                    name=name,
                    start_lba=sum(sizes[:i]) * 2048,
                    num_sectors=max(0, sizes[i]) * 2048,
                )
                for i, name in enumerate(names)
            ],
            kernel_partition=4,
            identity_partition=3,
            root_partition=5,
            env_partition=2,
            env_format="uboot-redundant",
            min_sectors=min(7000, disk) * 2048,
        )
    elif data["kind"] != "emmc-sectors-v1":
        raise ValueError("Unsupported storage geometry")
    data.setdefault("disk_sectors", 0)
    data.setdefault("min_sectors", data["disk_sectors"])
    data.setdefault("identity_offset", 0)
    data.setdefault("identity_format", "histb-v1")
    data.setdefault("protected_ranges", [])
    data.setdefault("env_partition", 0)
    data.setdefault("env_format", "none")
    data.setdefault("env_bytes", 0)
    data.setdefault("env_copy", 0)
    if "kernel_window_bytes" in data and not data["kernel_window_bytes"]:
        raise ValueError("Empty kernel window")
    data.setdefault("kernel_window_bytes", 0)
    data.setdefault("partition_source", "cmdline")
    for role in ("kernel", "identity", "root", "env"):
        key = role + "_partition"
        if role != "env" or data[key]:
            data[key] = number(data[key])
    for row in data["partitions"]:
        row["index"] = number(row["index"])
        validate_fields(row, Partition)
    for row in data["protected_ranges"]:
        validate_fields(row, ProtectedRange)
    validate_fields(data, NormalizedLayout)
    daily = identifier(data["daily_file"]).lower()
    usb = data["usb_file"].lower()
    reserved = {
        "bootloader.img",
        "u-boot.bin",
        "bootargs.img",
        "rescue.img",
        "rootfs.img",
        "hwconfig.img",
        "kernel.config",
        "module.symvers",
        "modules.tar.zst",
        "manifest.json",
        "provenance.json",
        "sha256sums",
        "flash_manifest",
        "flash_plan",
        "force_flash",
        "job.env",
        "flash_error.log",
    }
    limit = data["min_sectors"]
    if (
        data["sector_size"] != 512
        or not 0 < limit < 2**54
        or data["disk_sectors"] not in (0, limit)
        or data["outer_container"] not in ("uimage", "android-v1-16k")
        or data["partition_source"] not in ("cmdline", "native")
        or data["identity_format"] not in ("histb-v1", "binary-v1")
        or not re.fullmatch(r"[A-Z0-9_]{1,8}\.IMG", data["usb_file"])
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,16}", data["root_label"])
        or not daily.endswith(".img")
        or daily == usb
        or usb == "kernel.img"
        or {daily, usb} & reserved
    ):
        raise ValueError("Invalid storage contract")
    parts = {}
    names = set()
    end = 0
    for row in data["partitions"]:
        i = row["index"]
        name = identifier(row["name"])
        count = row["num_sectors"]
        if (
            i in parts
            or name in names
            or row["start_lba"] < end
            or len(name) > 31
            or (not legacy or i != 5)
            and count <= 0
        ):
            raise ValueError("Invalid partition geometry")
        end = row["start_lba"] + count if count else limit
        if end > limit or end <= row["start_lba"]:
            raise ValueError("Partition outside disk")
        names.add(name)
        parts[i] = row
    if list(parts) != list(range(1, len(parts) + 1)):
        # Linux blkdevparts assigns consecutive numbers. Preserve sparse IDs.
        data["partition_source"] = "native"
    roles = [data[r + "_partition"] for r in ("kernel", "identity", "root", "env")]
    if len(set(roles)) != 4 or not set(roles[:3]) <= parts.keys():
        raise ValueError("Invalid partition roles")
    kernel, identity, root = (parts[i] for i in roles[:3])
    if not 0 <= data["identity_offset"] <= identity["num_sectors"] * 512 - 512:
        raise ValueError("Identity outside partition")
    env = parts.get(roles[3])
    if data["env_format"] == "none":
        if roles[3] or data["env_bytes"] or data["env_copy"]:
            raise ValueError("Unexpected environment")
    else:
        copies = {"uboot-single": 1, "uboot-redundant": 2}.get(data["env_format"])
        if not env or not copies:
            raise ValueError("Missing environment")
        capacity = env["num_sectors"] * 512
        data["env_copy"] = data["env_copy"] or capacity // copies
        if (
            not 8 < data["env_bytes"] <= data["env_copy"]
            or data["env_copy"] * copies != capacity
        ):
            raise ValueError("Environment size")
    capacity = kernel["num_sectors"] * 512
    if not data["kernel_window_bytes"]:
        data["kernel_window_bytes"] = capacity
    window = data["kernel_window_bytes"]
    if not 16384 < window <= min(capacity, soc["max_transfer"]) or window % 512:
        raise ValueError("Unsafe kernel window")
    if window < capacity:
        tail = dict(
            start_lba=kernel["start_lba"] + window // 512,
            num_sectors=(capacity - window) // 512,
        )
        if tail not in data["protected_ranges"]:
            data["protected_ranges"].append(tail)
    writes = [
        (kernel["start_lba"], window // 512),
        (root["start_lba"], root["num_sectors"] or limit - root["start_lba"]),
    ]
    for area in data["protected_ranges"]:
        start = area["start_lba"]
        stop = start + area["num_sectors"]
        if not 0 <= start < stop <= limit or any(
            start < a + n and a < stop for a, n in writes
        ):
            raise ValueError("Unsafe protected range")
    return data


def validate_fields(table: dict, schema: type) -> None:
    """Reject unrecognized fields, integer booleans and ill-typed lists."""
    fields = get_type_hints(schema)
    if table.keys() != fields.keys():
        raise ValueError(f"{schema.__name__} fields: {table.keys() ^ fields.keys()}")
    for key, expected in fields.items():
        value = table[key]
        if type(value) is not (get_origin(expected) or expected):
            raise ValueError(f"Wrong type: {key}")
        if (
            isinstance(value, list)
            and get_args(expected)[0] in (int, str)
            and any(type(x) is not get_args(expected)[0] for x in value)
        ):
            raise ValueError(f"Invalid list: {key}")


def identifier(value: str) -> str:
    """Reject paths, globs, shell syntax and option-like names."""
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_+.-]*", value):
        raise ValueError(f"Invalid identifier: {value!r}")
    return value


def read_table(path: Path, schema: type) -> dict:
    """Check exact TOML types, including bool versus int, before using fields."""
    table = tomllib.loads(path.read_text())
    if schema is Board:
        for key, default in dict(
            flash_enabled=False,
            maturity="experimental",
            kernel_tools=[],
            post_build_tests=[],
            uboot_defconfig="",
            rc_map="",
            node_compatibles=[],
            disabled_nodes=[],
            gpio_links=[],
            forbidden_modules=[],
            external_modules=[],
            source_overrides={},
            source_patches={},
            allow_daily_initrd=False,
            audio_links=[],
            led_names=[],
            reserved_ir_keys=[],
            pmoc_wake_keys=[],
            pmoc_ir_protocol="nec",
            pmoc_led_mode="retain",
            pmoc_led_bank=0,
            pmoc_led_power=0,
            pmoc_led_status=0,
            uboot_dtb_mode="separate",
            uboot_main_reg="",
            uboot_reg_slots=[],
            zram_size="",
            emmc_bus_width=8,
            media_pool="",
            cma_base=0,
            cma_size=0,
        ).items():
            table.setdefault(key, default)
    if schema is Soc:
        for key, expected in get_type_hints(Soc).items():
            if key in (
                "uboot_tool",
                "aux_firmware",
                "aux_sha256",
                "rng_module",
                "rng_core",
                "rng_provider",
                "aiao_node",
                "cec_node",
                "rng_node",
                "ir_node",
            ):
                table.setdefault(key, "")
            if key.startswith(("aux_", "cma_")):
                table.setdefault(key, 0)
            if get_origin(expected) is list:
                table.setdefault(key, [])
    validate_fields(table, schema)
    return table


@dataclass(frozen=True)
class Plan:
    """Shared normalized contract for fetch, compilation, rescue and verification."""

    vendor: str
    board: Board
    soc: Soc
    layout: NormalizedLayout
    sources: dict[str, dict[str, str]]
    flash_enabled: bool

    def partition(self, role: str) -> Partition:
        """Find a role by index without assuming a dense table."""
        index = self.layout[role + "_partition"]
        return next(p for p in self.layout["partitions"] if p["index"] == index)

    @property
    def root_limit(self) -> int:
        """Return a conservative staging bound, including grow-to-end roots."""
        root = self.partition("root")
        return min(
            1024 * MIB,
            512
            * (root["num_sectors"] or self.layout["min_sectors"] - root["start_lba"]),
        )

    @property
    def policy_digest(self) -> str:
        """Bind authorization to canonical board identity and storage limits."""
        policy = [
            self.vendor,
            self.board["board"],
            self.board["compatible"],
            self.board["soc_vendor"],
            self.soc["chip"],
            self.layout,
        ]
        return hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest()

    @property
    def directory(self) -> Path:
        """Return the relative board directory."""
        return Path("boards") / self.vendor / self.board["board"]

    @property
    def kernel_limit(self) -> int:
        """Return the kernel partition capacity in bytes."""
        return self.layout["kernel_window_bytes"]

    @property
    def usb_limit(self) -> int:
        """Return the total bytes copied into the U-Boot image buffer."""
        return self.soc["usb_chunk"] * self.soc["usb_chunks"]

    def dump(self) -> str:
        """Serialize without embedding local filesystem paths."""
        return json.dumps(asdict(self), sort_keys=True, indent=2) + "\n"


def resolve(board_id: str, root: Path = TOP, lock: dict = LOCK) -> Plan:
    """Build a fail-closed plan. A copied TOML cannot grant flash permission."""
    identifier(board_id)
    candidates = list((root / "boards").glob(f"*/{board_id}/board.toml"))
    if len(candidates) != 1:
        raise ValueError(f"Expected one board definition for {board_id}")
    config = candidates[0]
    vendor = identifier(config.parent.parent.name)
    board: Board = read_table(config, Board)
    if board["board"] != board_id:
        raise ValueError("Board ID does not match its directory")
    board_dir = config.parent
    chip_dir = (
        root / "boards" / identifier(board["soc_vendor"]) / identifier(board["soc"])
    )
    soc: Soc = read_table(chip_dir / "soc.toml", Soc)
    layout: NormalizedLayout = normalize_layout(board_dir / "layout.toml", soc)
    if soc["chip"] != board["soc"] or (soc["arch"], soc["packer"]) != (
        "arm64",
        "arm32-bl31-v1",
    ):
        raise ValueError("Unsupported SoC or boot ABI")
    for value in (
        board["defconfig"],
        *filter(
            None, (board["uboot_defconfig"], board["rc_map"], board["uboot_main_reg"])
        ),
        board["dtb"],
        board["release"],
        board["profile"],
        soc["dt_vendor"],
        soc["platform"],
        soc["trampoline"],
        *board["required_modules"],
        *board["forbidden_modules"],
        *board["rescue_modules"],
    ):
        identifier(value)
    if set(board["required_nodes"]) & set(board["disabled_nodes"]):
        raise ValueError("Conflicting device states")
    for link in board["gpio_links"]:
        fields = link.split()
        if (
            len(fields) != 5
            or fields[0] not in board["required_nodes"]
            or fields[2] not in board["required_nodes"]
            or not re.fullmatch(r"[a-z][a-z0-9-]*-gpios", fields[1])
            or not all(re.fullmatch(r"[0-9]+", x) for x in fields[3:])
        ):
            raise ValueError("Invalid GPIO contract")
    for entry in board["node_compatibles"]:
        fields = entry.split()
        if len(fields) != 2 or fields[0] not in board["required_nodes"]:
            raise ValueError("Invalid DT compatible requirement")
    if set(board["required_modules"]) & set(board["forbidden_modules"]):
        raise ValueError("Conflicting module requirements")
    for field in ("rescue_config", "release_config"):
        if not (board_dir / "fragments" / identifier(board[field])).is_file():
            raise ValueError(f"Missing {field} requirements")
    if board["emmc_bus_width"] not in (1, 4, 8):
        raise ValueError("Unsupported eMMC bus width")
    if board["zram_size"] and not re.fullmatch(r"[1-9][0-9]*[MG]", board["zram_size"]):
        raise ValueError("Invalid zram size")
    if (
        board["emmc_mode"] not in {"hs400", "hs200", "highspeed"}
        or board["emmc_hz"] <= 0
    ):
        raise ValueError("Invalid eMMC profile")
    if board["rc_map"] and board["rc_map"] not in board["rescue_modules"]:
        raise ValueError("Missing rescue keymap")
    if board["maturity"] not in {"experimental", "verified"} or board[
        "uboot_dtb_mode"
    ] not in {"separate", "embed"}:
        raise ValueError("Invalid maturity or U-Boot DT mode")
    fw_src = r"firmware/[A-Za-z0-9][A-Za-z0-9._-]*\.bin"
    fw_dst = (
        r"usr/lib/firmware/(?:[A-Za-z0-9][A-Za-z0-9._-]*/)*"
        r"[A-Za-z0-9][A-Za-z0-9._-]*\.bin"
    )
    if soc["aux_firmware"]:
        aux_path = chip_dir / soc["aux_firmware"]
        if (
            not re.fullmatch(fw_src, soc["aux_firmware"])
            or soc["aux_bytes"] <= 0
            or not re.fullmatch("[0-9a-f]{64}", soc["aux_sha256"])
            or chip_dir.is_symlink()
            or aux_path.parent.is_symlink()
            or aux_path.is_symlink()
            or not aux_path.is_file()
            or aux_path.stat().st_size != soc["aux_bytes"]
            or hashlib.sha256(aux_path.read_bytes()).hexdigest() != soc["aux_sha256"]
        ):
            raise ValueError("Invalid Auxcode firmware")
    seen_targets: set[str] = set()
    for entry in soc["soc_firmware"]:
        fields = entry.split()
        if len(fields) != 3:
            raise ValueError("Invalid SoC firmware")
        src_rel, dst_rel, digest = fields
        fw_path = chip_dir / src_rel
        if (
            not re.fullmatch(fw_src, src_rel)
            or not re.fullmatch(fw_dst, dst_rel)
            or dst_rel in seen_targets
            or not re.fullmatch("[0-9a-f]{64}", digest)
            or chip_dir.is_symlink()
            or fw_path.parent.is_symlink()
            or fw_path.is_symlink()
            or not fw_path.is_file()
            or not 0 < fw_path.stat().st_size <= 512 * 1024
            or hashlib.sha256(fw_path.read_bytes()).hexdigest() != digest
        ):
            raise ValueError("Invalid SoC firmware")
        seen_targets.add(dst_rel)
    if board["uboot_defconfig"] and board["uboot_main_reg"]:
        tool = Path(soc["uboot_tool"])
        if (
            tool.is_absolute()
            or ".." in tool.parts
            or tool.suffix != ".py"
            or not re.fullmatch("[0-9a-f]{64}", soc["aux_sha256"])
            or soc["aux_bytes"] <= 0
            or soc["aux_offset"] < 0
        ):
            raise ValueError("Invalid donor format")
    slots = set()
    for row in board["uboot_reg_slots"]:
        index, _, name = row.partition("=")
        if not index.isdecimal() or int(index) in slots or not identifier(name):
            raise ValueError("Invalid register slot")
        slots.add(int(index))
    if any(not 0 < key <= 0xFFFFFFFF for key in board["reserved_ir_keys"]):
        raise ValueError("Invalid reserved IR code")
    keys = board["pmoc_wake_keys"]
    protocol = board["pmoc_ir_protocol"]
    if not keys:
        raise ValueError(
            "Invalid standby profile: pmoc_wake_keys needs at least one key"
        )
    if (
        protocol not in ("nec", "tc9012", "nec-2-header", "sony-12")
        or len(keys) > 8
        or len(set(keys)) != len(keys)
        or any(not 0 <= key <= 0xFFFFFFFF for key in keys)
        or (
            protocol == "nec"
            and any((key >> 24) ^ ((key >> 16) & 255) != 255 for key in keys)
        )
        or board["pmoc_led_mode"] not in ("retain", "gpio")
    ):
        raise ValueError("Invalid standby profile")
    banks = {int(row.split()[0]) for row in soc["gpio_banks"]}
    if len(banks) != len(soc["gpio_banks"]) or (
        board["pmoc_led_mode"] == "gpio"
        and (
            board["pmoc_led_bank"] not in banks
            or board["pmoc_led_power"] == board["pmoc_led_status"]
            or not all(0 <= board[k] < 8 for k in ("pmoc_led_status", "pmoc_led_power"))
        )
    ):
        raise ValueError("Invalid GPIO bank")
    if any(not re.fullmatch(r"[a-zA-Z0-9:_+-]+", n) for n in board["led_names"]) or len(
        board["led_names"]
    ) > len(board["led_lines"]):
        raise ValueError("Invalid LED names")
    if board["has_media"] and (
        not soc["media_devices"]
        or not board["media_pool"]
        or not 0
        <= board["cma_base"]
        < board["cma_base"] + board["cma_size"]
        <= soc["cma_limit"]
    ):
        raise ValueError("Invalid media aperture")
    if board["has_cec"] and (
        len(soc["cec_modules"]) != 4 or not soc["cec_node"] or not soc["cec_config"]
    ):
        raise ValueError("Missing CEC contract")
    if board["has_trng"] and not all(
        soc[k] for k in ("rng_node", "rng_provider", "rng_module", "rng_core")
    ):
        raise ValueError("Missing TRNG contract")
    codecs = dict(row.split() for row in soc["audio_codecs"])
    if bool(board["audio_links"]) != bool(board["audio_card"]) or any(
        link.partition(":")[0] not in codecs or not link.partition(":")[2].isdecimal()
        for link in board["audio_links"]
    ):
        raise ValueError("Invalid audio links")
    for field in ("gpio_line_names", "led_lines"):
        pins = set()
        for assignment in board[field]:
            match = re.fullmatch(r"((?:0|[1-9][0-9]*):[0-7]):([a-z0-9-]+)", assignment)
            if (
                not match
                or match[1] in pins
                or int(match[1].split(":")[0]) not in banks
                or (field == "led_lines" and match[2] not in ("on", "off", "keep"))
            ):
                raise ValueError(f"Invalid {field} assignment")
            pins.add(match[1])
    if not (root / "boot" / soc["trampoline"]).is_file():
        raise ValueError("Missing trampoline")
    if (
        not board["compatible"]
        or not all(re.fullmatch(r"[A-Za-z0-9,._+-]+", v) for v in board["compatible"])
        or not re.fullmatch("[A-Za-z0-9._-]{1,64}", board["identity_header"])
        or not re.fullmatch(r"[0-9][0-9A-Za-z._+]*-[0-9A-Za-z._+-]+", board["release"])
        or len(board["release"]) > 25
    ):
        raise ValueError("Invalid boot contract")
    for rescue in (True, False):
        args = (
            board["console"] + " " + board["ram_args" if rescue else "root_args"]
        ).split()
        roots = [x for x in args if x.startswith("root=")]
        init = [x for x in args if x.startswith("rdinit=")]
        if (
            roots
            != ([] if rescue else [f"root=/dev/mmcblk0p{layout['root_partition']}"])
            or init
            != (["rdinit=/init"] if rescue or board["allow_daily_initrd"] else [])
            or any(x.startswith(("blkdevparts=", "init=")) or x == "--" for x in args)
        ):
            raise ValueError("Invalid root or initrd contract")
    if not (
        0
        < soc["dtb"]
        < soc["dtb"] + soc["dtb_limit"]
        <= layout["load"]
        <= layout["inner_load"]
        < soc["image"]
        < soc["bl31"]
        < soc["bl31"] + soc["bl31_window"]
        <= soc["initrd"]
        < soc["entry"]
        < soc["reserved"]
        and layout["load"] + soc["max_transfer"] < soc["bl31"]
        and 0 < soc["max_raw"] <= soc["reserved"] - soc["entry"]
    ):
        raise ValueError("Unsafe memory map")
    buffer, chunk = soc["usb_buffer"], soc["usb_chunk"]
    if not (
        soc["dtb"] + soc["dtb_limit"] <= buffer
        and 0 < chunk
        and buffer + chunk < soc["usb_lmb_start"] <= layout["load"]
        and (buffer | chunk | layout["load"]) % 4 == 0
        and 0 < chunk * soc["usb_chunks"] <= soc["max_transfer"]
        and soc["usb_pgood_delay"] > 0
    ):
        raise ValueError("Unsafe USB staging window")
    if any(
        not re.fullmatch(r"test_[a-z0-9_]+[.]py", name)
        for name in board["post_build_tests"]
    ):
        raise ValueError("Invalid post-build test name")
    if not set(board["kernel_tools"]).issubset({"rustc", "pahole"}):
        raise ValueError("Unknown optional kernel tool")
    if set(lock["sources"]) != {"linux", "trusted-firmware-a", "u-boot"}:
        raise ValueError("Unexpected source set")
    optional = lock.get("optional_sources", {})
    if (
        optional.keys() & lock["sources"].keys()
        or not set(board["external_modules"]) <= optional.keys()
    ):
        raise ValueError("Unknown or shadowed optional source")
    selected = ["linux", "trusted-firmware-a", *board["external_modules"]]
    if board["uboot_defconfig"]:
        selected.append("u-boot")
    if len(selected) != len(set(selected)) or not (
        board["source_overrides"].keys() | board["source_patches"].keys()
    ) <= set(selected):
        raise ValueError("Invalid source selection")
    pins = lock["sources"] | optional
    for name, override in board["source_overrides"].items():
        if not isinstance(override, dict) or not {"commit", "tree"} <= override.keys():
            raise ValueError("Incomplete pin override")
        pins[name] = pins[name] | override
    for files in board["source_patches"].values():
        if type(files) is not list or not files or len(set(files)) != len(files):
            raise ValueError("Invalid patches")
        for file in files:
            path = board_dir / "patches" / identifier(file)
            if path.is_symlink() or not path.is_file():
                raise ValueError("Missing patch")
    sources = {name: pins[name] for name in selected}
    for name, spec in pins.items():
        identifier(name)
        required = {"url", "branch", "commit", "tree"}
        if name == "trusted-firmware-a":
            required.add("build_string")
        elif name == "u-boot":
            required.update({"tag", "base"})
            if (
                spec["branch"] != "histb"
                or not re.fullmatch(r"v[0-9]{4}\.[0-9]{2}", spec.get("tag", ""))
                or not re.fullmatch("[0-9a-f]{40}", spec.get("base", ""))
            ):
                raise ValueError("Invalid U-Boot base")
        if set(spec) != required or not all(
            isinstance(v, str) and v for v in spec.values()
        ):
            raise ValueError(f"Invalid lock fields: {name}")
        if (
            name in lock["sources"]
            and spec["url"] != f"https://github.com/linux-histb/{name}.git"
        ):
            raise ValueError("Unexpected core source URL")
        if not re.fullmatch(r"https://[A-Za-z0-9._/-]+[.]git", spec["url"]) or not all(
            re.fullmatch("[0-9a-f]{40}", spec[key]) for key in ("commit", "tree")
        ):
            raise ValueError(f"Invalid source pin: {name}")
    plan = Plan(vendor, board, soc, layout, sources, False)
    if not board["flash_enabled"]:
        return plan
    digest = plan.policy_digest
    raw_policy = tomllib.loads((board_dir / "flash-policy.toml").read_text())
    approved = raw_policy.get("approved")
    if (
        set(raw_policy) != {"approved"}
        or not isinstance(approved, dict)
        or set(approved) != {board_id}
        or approved.get(board_id) != digest
    ):
        raise ValueError("Board or geometry missing from flash policy")
    return Plan(vendor, board, soc, layout, sources, True)


def current() -> Plan:
    """Select the requested target or the documented default."""
    board_id = os.environ.get("BOARD", LOCK["default_board"])
    return resolve(board_id)


def source_root() -> Path:
    """Keep local component checkouts below the BSP."""
    return TOP / "src"


def output_root(board_id: str) -> Path:
    """Isolate all products by board."""
    return TOP / "out" / identifier(board_id)


def verified_boards(top: Path = TOP) -> list[str]:
    """Build verified boards in CI while validating all discovered plans."""
    plans = [
        resolve(p.parent.name, top)
        for p in sorted((top / "boards").glob("*/*/board.toml"))
    ]
    return [p.board["board"] for p in plans if p.board["maturity"] == "verified"]


def _is_doc_path(rel: str) -> bool:
    parts = rel.split("/")
    return (
        rel == "LICENSE"
        or rel.endswith(".md")
        or parts[0] == "docs"
        or (len(parts) >= 4 and parts[0] == "boards" and parts[3] == "docs")
    )


def impacted_boards(paths: list[str] | None, top: Path = TOP) -> tuple[bool, list[str]]:
    """Scope CI builds to touched board profiles unless shared inputs changed."""
    verified = verified_boards(top)
    if paths is None:
        return True, verified
    code = [
        Path(p).as_posix() for p in paths if p and not _is_doc_path(Path(p).as_posix())
    ]
    if not code:
        return False, verified
    touched: set[str] = set()
    for rel in code:
        parts = rel.split("/")
        if (
            len(parts) < 4
            or parts[0] != "boards"
            or not (top / "boards" / parts[1] / parts[2] / "board.toml").is_file()
        ):
            return True, verified
        touched.add(parts[2])
    selected = [b for b in verified if b in touched]
    return (True, selected) if selected else (False, verified)


if __name__ == "__main__":
    print(current().dump(), end="")
