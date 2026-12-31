# SPDX-License-Identifier: GPL-2.0-only
"""Execute the linked standby firmware against a register-level bridge model."""

import os
import re
import runpy
import struct
import subprocess
import sys
import tempfile
import tomllib
import unittest
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from board_plan import TOP, Plan, current
from compile_board import standby
from sources import host_source

PLAT = host_source("trusted-firmware-a", "plat/hisilicon/gk6323v100c")
IR = 0xF8001000
LED = 0xF8004044
DIR = 0xF8004400
GATE = 0xF8000048
WDT = 0xF8A2C000
WDT_RESET = [(WDT + 0xC00, 0x1ACCE551), (WDT, 256), (WDT + 8, 3)]


def board_env(plan: Plan) -> dict[str, str]:
    """Return the TF-A standby build variables for a resolved board."""
    return dict(item.split("=", 1) for item in standby(plan))


def board_reset(plan: Plan) -> list[tuple[int, int]]:
    """Return the expected MMIO writes triggered upon standby wake."""
    if plan.board["pmoc_led_mode"] == "gpio":
        wake = 1 << plan.board["pmoc_led_power"]
        return [(LED, wake), *WDT_RESET]
    return list(WDT_RESET)


def build_loader(work: Path, plan: Plan, has_cec: int) -> Path:
    """Compile the actual EL3 loader with an in-memory APB model."""
    for header in (
        "arch_helpers.h",
        "common/debug.h",
        "drivers/delay_timer.h",
        "lib/mmio.h",
        "platform_def.h",
    ):
        path = work / header
        path.parent.mkdir(exist_ok=True)
        path.touch()
    subprocess.run(
        [
            "python3",
            PLAT / "assemble.py",
            PLAT / "standby.asm",
            work / "pmoc.inc",
        ],
        env={**os.environ, **board_env(plan)},
        check=True,
    )
    subprocess.run(
        [
            "gcc",
            "-std=c11",
            "-Wall",
            "-Werror",
            f"-DGK6323_PMOC_HAS_CEC={has_cec}",
            "-I",
            work,
            "-I",
            PLAT,
            TOP / "tests/pmoc_host.c",
            "-o",
            work / "host",
        ],
        check=True,
    )
    return work / "host"


class Machine:
    """MCS-51 subset with separate SFR, stack, code and external RAM."""

    def __init__(self, code: bytes, keys: tuple[int, ...]) -> None:
        """Seed the BL31 parameter block and unrelated GPIO and clock bits."""
        self.code = code
        self.pc = 0
        self.direct = bytearray(256)
        self.xdata = bytearray(32768)
        struct.pack_into("<I", self.xdata, 0x7004, len(keys))
        for i, key in enumerate(keys):
            struct.pack_into("<I", self.xdata, 0x7008 + 4 * i, key)
        self.reg = {DIR: 0x82, GATE: 0x12340020, LED: 16}
        self.writes: list[tuple[int, int]] = []
        self.reads: list[int] = []
        self.stuck = False
        self.sticky = False
        self.dropped = 0

    def fetch(self) -> int:
        """Take one opcode or operand from code space."""
        value = self.code[self.pc]
        self.pc += 1
        return value

    def store(self, address: int, value: int) -> None:
        """Model the command strobe and its two distinct completion bits."""
        d = self.direct
        d[address] = value
        if address != 0x92:
            return
        d[0x91] = 1
        if not value or self.stuck:
            return
        target = int.from_bytes(d[0x93:0x97], "little")
        if target not in {LED, DIR, GATE, WDT, WDT + 8, WDT + 0xC00} and not (
            IR <= target <= IR + 0x34 and not target % 4
        ):
            raise AssertionError(f"unexpected bridge address {target:#x}")
        if value == 1:
            self.reads.append(target)
            d[0xA1:0xA5] = self.reg.get(target, 0).to_bytes(4, "little")
            d[0x91] = 2
        elif value == 3:
            word = int.from_bytes(d[0x9A:0x9E], "little")
            if target == WDT + 8 and self.dropped:
                self.dropped -= 1
                return
            self.writes.append((target, word))
            self.reg[target] = word
            if target == IR + 0x30 and not self.sticky:
                self.reg[IR + 0x2C] = self.reg.get(IR + 0x2C, 0) & ~(word << 16)
            d[0x91] = 0
        else:
            raise AssertionError(f"bad strobe {value}")

    def branch(self, condition: bool) -> None:
        """Apply a signed displacement relative to the next instruction."""
        delta = self.fetch()
        if condition:
            self.pc += delta - 256 if delta & 128 else delta

    def step(self) -> None:
        """Execute one actual opcode, failing closed on any other instruction."""
        op = self.fetch()
        d = self.direct
        a = d[0xE0]
        ptr = d[0x82] | (d[0x83] << 8)
        match op:
            case 0x75:
                self.store(self.fetch(), self.fetch())
            case 0x74:
                d[0xE0] = self.fetch()
            case 0xE5:
                d[0xE0] = d[self.fetch()]
            case 0xF5:
                self.store(self.fetch(), a)
            case 0x04:
                d[0xE0] = (a + 1) & 255
            case 0xC3:
                d[0xD0] &= 127
            case 0x95:
                delta = a - d[self.fetch()] - (d[0xD0] >> 7)
                d[0xD0] = (d[0xD0] & 127) | ((delta < 0) << 7)
                d[0xE0] = delta & 255
            case 0x40:
                self.branch(bool(d[0xD0] & 128))
            case 0x90:
                d[0x83], d[0x82] = self.fetch(), self.fetch()
            case 0xA3:
                d[0x82:0x84] = ((ptr + 1) & 65535).to_bytes(2, "little")
            case 0xE0:
                d[0xE0] = self.xdata[ptr]
            case 0xF0:
                self.xdata[ptr] = a
            case 0x44:
                d[0xE0] |= self.fetch()
            case 0x54:
                d[0xE0] &= self.fetch()
            case 0x64:
                d[0xE0] ^= self.fetch()
            case 0x02 | 0x12:
                target = self.fetch() * 256 + self.fetch()
                if op == 0x12:
                    sp = d[0x81]
                    if not 0x3F <= sp < 0x7E:
                        raise AssertionError("stack overflow")
                    d[sp + 1 : sp + 3] = self.pc.to_bytes(2, "little")
                    d[0x81] += 2
                self.pc = target
            case 0x22:
                sp = d[0x81]
                if sp < 0x41:
                    raise AssertionError("unmatched return")
                self.pc = d[sp - 1] + d[sp] * 256
                d[0x81] -= 2
            case 0x60 | 0x70 | 0x80:
                self.branch(op == 0x80 or (a == 0) == (op == 0x60))
            case 0xD5:
                index = self.fetch()
                d[index] = (d[index] - 1) & 255
                self.branch(d[index] != 0)
            case 0xB5:
                other = d[self.fetch()]
                d[0xD0] = (d[0xD0] & 127) | ((a < other) << 7)
                self.branch(a != other)
            case _:
                raise AssertionError(f"opcode {op:#x} at {self.pc - 1:#x}")

    def until(self, done: Callable[[], bool], budget: int = 20000) -> None:
        """Bound even negative tests by instructions, never wall time."""
        for _ in range(budget):
            self.step()
            if done():
                return
        raise AssertionError(f"no progress at {self.pc:#x}")

    def arm(self) -> None:
        """Wait for the actual firmware to signal readiness."""
        self.until(lambda: self.xdata[0x7000] == 0xA5)

    def frame(self, key: int, flags: int = 1) -> None:
        """Offer one hardware frame and wait for acknowledgement."""
        self.reg[IR + 0x24] = key
        self.reg[IR + 0x2C] = flags << 16
        self.until(lambda: not self.reg[IR + 0x2C])


@unittest.skipUnless(
    PLAT.exists() or (os.getenv("HISTB_BL31") or os.getenv("GK6323_BL31")),
    "run make prepare first",
)
class Standby(unittest.TestCase):
    """Check generated bytes, wire codes, spurious events and reset ordering."""

    @classmethod
    def setUpClass(cls) -> None:
        """Use the deterministic assembler even before the first full build."""
        mod = runpy.run_path(str(PLAT / "assemble.py"))
        cls.assemble = staticmethod(mod["assemble"])
        cls.board_config = staticmethod(mod["board_config"])
        cls.timings = mod["IR_TIMINGS"]
        cls.source = (PLAT / "standby.asm").read_text()
        cls.plan = current()
        cls.keys = tuple(cls.plan.board["pmoc_wake_keys"])
        cls.cfg = cls.board_config(board_env(cls.plan))
        cls.code = cls.assemble(cls.source, cls.cfg)

    def test_assembler(self) -> None:
        """Check known encodings and reject invalid assembly."""
        self.assertEqual(self.code, self.assemble(self.source, self.cfg))
        self.assertLessEqual((len(self.code) + 3) // 4, 1024)
        self.assertEqual(
            self.assemble("x:\nmov dptr,#0x7000\nsjmp x"),
            bytes.fromhex("90700080fb"),
        )
        for bad in (
            "bad",
            "ljmp missing",
            "djnz 256,x",
            "x:\nx:\nret",
            "data 0x100000000",
            "x:\n" + "ret\n" * 128 + "sjmp x",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.assemble(bad)

    def test_empty_keys(self) -> None:
        """An explicit empty list must never enable the assembler defaults."""
        for value in ("", "  "):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ValueError, "HISTB_PMOC_KEYS"),
            ):
                self.board_config({"HISTB_PMOC_KEYS": value})

    def test_input(self) -> None:
        """Match raw standby words and normalize only NEC for Linux keymaps."""
        self.check_input(self.plan, self.cfg)

    def check_input(
        self, plan: Plan, config: tuple[tuple[int, ...], dict[str, int], str]
    ) -> None:
        """Check the standby preset separately from the runtime power map."""
        keys, _, protocol = config
        self.assertEqual(keys, tuple(plan.board["pmoc_wake_keys"]))
        self.assertEqual(protocol, plan.board["pmoc_ir_protocol"])
        profiles = set()
        for path in (TOP / plan.directory / "ir").glob("*.toml"):
            for proto in tomllib.loads(path.read_text())["protocols"]:
                profiles.update(
                    int(k, 0) for k, v in proto["scancodes"].items() if v == "KEY_POWER"
                )
        if protocol == "nec":
            expected = set()
            for key in keys:
                first, second, cmd, inv = key.to_bytes(4, "little")
                self.assertEqual(cmd ^ inv, 255)
                addr = first if first ^ second == 255 else first * 256 + second
                expected.add(addr * 256 + cmd)
            self.assertEqual(profiles, expected)
        rule = TOP / plan.directory / "overlay/etc/udev/rules.d/71-histb-power.rules"
        self.assertIn(
            'ATTRS{name}=="hix5hd2-ir", TAG+="power-switch"', rule.read_text()
        )
        logind = (
            TOP
            / plan.directory
            / "overlay/etc/systemd/logind.conf.d/10-histb-power-key.conf"
        )
        if logind.exists():
            text = logind.read_text()
            self.assertIn("HandlePowerKey=suspend", text)
            self.assertIn("HandlePowerKeyLongPress=poweroff", text)
        if plan.board["rc_map"] and host_source("linux").is_dir():
            source = host_source("linux", "drivers/media/rc/keymaps") / (
                plan.board["rc_map"] + ".c"
            )
            self.assertEqual(
                {
                    int(k, 16)
                    for k in re.findall(r"(0x\w+), KEY_POWER", source.read_text())
                },
                profiles,
            )

    def test_setup(self) -> None:
        """Ignore stale data, preserve shared gates and obey LED mode."""
        self.check_setup(self.plan, self.code)

    def check_setup(self, plan: Plan, code: bytes) -> None:
        """Check the receiver registers against the selected timing preset."""
        keys = tuple(plan.board["pmoc_wake_keys"])
        m = Machine(code, keys)
        m.reg.update({IR + 0x24: keys[0], IR + 0x2C: 1 << 16})
        m.arm()
        expected_gpio = (
            (0x93, 1, 0x12340010)
            if plan.board["pmoc_led_mode"] == "gpio"
            else (0x82, 16, 0x12340010)
        )
        self.assertEqual((m.reg[DIR], m.reg[LED], m.reg[GATE]), expected_gpio)
        self.assertEqual(
            [m.reg[IR + i] for i in range(0, 28, 4)],
            [1, *self.timings[plan.board["pmoc_ir_protocol"]]],
        )
        self.assertEqual([m.reg[IR + i] for i in (40, 44, 48, 52)], [0x7000E, 0, 15, 1])
        self.assertNotIn(WDT, m.reg)
        self.assertIn(IR + 0x24, m.reads)

    def test_handoff(self) -> None:
        """Run CRG and SRAM setup, then execute the exact resulting RAM."""
        keys = self.keys
        reset = board_reset(self.plan)
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for has_cec in (1, 0):
                with self.subTest(has_cec=has_cec):
                    build_loader(work, self.plan, has_cec)
                    ram = subprocess.check_output([work / "host"])
                    self.assertEqual(ram[: len(self.code)], self.code)
                    self.assertEqual(
                        ram[0x7008 : 0x7008 + 4 * len(keys)],
                        struct.pack(f"<{len(keys)}I", *keys),
                    )
                    m = Machine(ram[: len(self.code)], keys)
                    m.xdata[:] = ram
                    m.arm()
                    m.frame(keys[0])
                    m.until(lambda m=m: m.reg.get(WDT + 8) == 3)
                    self.assertEqual(m.writes[-len(reset) :], reset)

    def test_wake(self) -> None:
        """Wake on all configured factory power keys."""
        reset = board_reset(self.plan)
        for key in self.keys:
            with self.subTest(key=hex(key)):
                m = Machine(self.code, self.keys)
                m.arm()
                m.frame(key)
                m.until(lambda m=m: m.reg.get(WDT + 8) == 3)
                self.assertEqual(
                    m.writes[-(len(reset) + 1) :], [(IR + 0x30, 15), *reset]
                )

    def test_ignore(self) -> None:
        """Exercise the selected protocol's key and status filters."""
        self.check_filter(self.plan, self.code)

    def check_filter(self, plan: Plan, code: bytes) -> None:
        """NEC drains mixed status. Alternate decoders read only on receive."""
        keys = tuple(plan.board["pmoc_wake_keys"])
        nec = plan.board["pmoc_ir_protocol"] == "nec"
        m = Machine(code, keys)
        m.arm()
        unknown = {0x639CFF00, 0xED12AA55, 0xFFFFFFFF}
        unknown.update(keys[0] ^ (1 << i) for i in range(32))
        frames = [(key, 1) for key in sorted(unknown.difference(keys))]
        frames.extend((keys[0], i) for i in range(2, 16, 1 if nec else 2))
        for key, flags in frames:
            before = len(m.reads)
            m.frame(key, flags)
            self.assertEqual(IR + 0x24 in m.reads[before:], nec or bool(flags & 1))
            # Wait for a fresh status read, even when no DATAL read intervened.
            after_ack = len(m.reads)
            m.until(lambda n=after_ack: len(m.reads) > n and m.reads[-1] == IR + 0x2C)
            self.assertNotIn(WDT, m.reg)
        for flags in (1,) if nec else range(1, 16, 2):
            with self.subTest(flags=flags):
                if flags != 1:
                    m = Machine(code, keys)
                    m.arm()
                m.frame(keys[-1], flags)
                m.until(lambda m=m: m.reg.get(WDT + 8) == 3)
                self.assertEqual(
                    struct.unpack_from("<II", m.xdata, 0x7FF0), (keys[-1], 0)
                )
                self.assertEqual(m.xdata[0x7FF8], 1)

    def test_alternate_presets(self) -> None:
        """Exercise the full DATAL word without requiring NEC complements."""
        for protocol in ("tc9012", "nec-2-header", "sony-12"):
            with self.subTest(protocol=protocol):
                board = self.plan.board.copy()
                board.update(pmoc_ir_protocol=protocol, pmoc_wake_keys=[0x1243])
                plan = replace(self.plan, board=board)
                cfg = self.board_config(board_env(plan))
                self.check_input(plan, cfg)
                code = self.assemble(self.source, cfg)
                self.check_setup(plan, code)
                self.check_filter(plan, code)

    def test_faults(self) -> None:
        """Force timeouts, sticky IRQ, a bad count and a lost watchdog write."""
        keys = self.keys
        reset = board_reset(self.plan)
        m = Machine(self.code, keys)
        m.stuck = True
        for _ in range(3100):
            m.step()
        m.stuck = False
        m.reg[IR + 28] = 1
        m.until(lambda: m.reads.count(IR + 28) > 260)
        self.assertFalse(m.xdata[0x7000])
        m.reg[IR + 28] = 0
        m.arm()
        m.sticky = True
        m.reg[IR + 44] = 2 << 16
        m.until(lambda: m.reads.count(IR + 44) > 270, 50000)
        m.sticky = False
        m.until(lambda: not m.reg[IR + 44])
        m.until(lambda: m.reads[-1] == IR + 44)
        m.xdata[0x7004] = len(keys) + 1
        m.frame(keys[0])
        m.until(lambda: m.reads[-1] == IR + 44)
        self.assertNotIn(WDT, m.reg)
        m.xdata[0x7004] = len(keys)
        m.dropped = 1
        m.frame(keys[0])
        m.until(lambda: m.reg.get(WDT + 8) == 3)
        self.assertEqual(m.writes[-len(reset) :], reset)
        m.until(lambda: m.writes.count(reset[-1]) == 2, 70000)

    @unittest.skipUnless(
        (os.getenv("HISTB_BL31") or os.getenv("GK6323_BL31")), "requires built BL31"
    )
    def test_linked(self) -> None:
        """Verify the PSCI callback, SRAM contents and the entire BL31 window."""
        keys = self.keys
        root = Path(os.getenv("HISTB_BL31") or os.environ["GK6323_BL31"])
        blob = (root / "bl31.bin").read_bytes()
        listing = subprocess.check_output(
            ["aarch64-linux-gnu-nm", "-S", root / "bl31/bl31.elf"], text=True
        )
        syms = {
            fields[-1]: fields
            for row in listing.splitlines()
            if (fields := row.split())
        }
        base = 0x8020000

        def data(name: str) -> bytes:
            addr, size = (int(v, 16) for v in syms[name][:2])
            self.assertTrue(base <= addr < addr + size <= base + len(blob))
            return blob[addr - base : addr - base + size]

        self.assertLessEqual(len(blob), 0x200000)
        self.assertLessEqual(int(syms["__BL31_END__"][0], 16), base + 0x200000)
        self.assertIn(
            struct.pack("<Q", int(syms["gk6323_system_off"][0], 16)),
            data("gk6323_psci_ops"),
        )
        self.assertEqual(data("power_keys"), struct.pack(f"<{len(keys)}I", *keys))
        self.assertEqual(data("standby_code"), self.code + bytes(-len(self.code) % 4))
