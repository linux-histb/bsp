# SPDX-License-Identifier: GPL-2.0-only
"""Exercise runtime standby modes using BL31 parameters and the actual 8051 code."""

import itertools
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_gk6323_pmoc_8051 import PLAT, board_env, build_loader, current


def distance(profile: int, key: int) -> list[int]:
    """Synthesize nominal FIFO pairs in units of 10 us."""
    bits, header, p0, p1 = {
        5: (12, (490, 510), (25, 50), (50, 100)),
        6: (32, (900, 450), (56, 56), (56, 169)),
        7: (48, (346, 173), (43, 43), (43, 130)),
        8: (40, (600, 200), (53, 53), (53, 106)),
    }[profile]
    symbols = [header] + [p1 if key & (1 << i) else p0 for i in range(bits)]
    if profile == 8:
        symbols.insert(21, (363, 363))
    return [pulse | (space << 16) for pulse, space in symbols]


def biphase(rc6: bool, key: int) -> list[int]:
    """Build Manchester edges from the nominal wire bits, then pair FIFO runs."""
    waveform = []
    for bit in range(36 if rc6 else 13, -1, -1):
        first = bool(key & (1 << bit)) == rc6
        n = 2 if rc6 and bit == 32 else 1
        waveform.extend([first] * n + [not first] * n)
    if not rc6:
        waveform = waveform[1:]
    clock = 444 if rc6 else 889
    runs = [
        round(len(list(run)) * clock / 10) for _, run in itertools.groupby(waveform)
    ]
    if len(runs) % 2:
        runs.append(0)
    runs[-1] += 1700
    if rc6:
        runs = [267, 89] + runs
    return [a | (b << 16) for a, b in zip(runs[::2], runs[1::2], strict=True)]


@unittest.skipUnless(PLAT.is_dir(), "run make prepare first")
class StandbyIR(unittest.TestCase):
    """Feed raw IR through the simulated register bridge in S3 and S5."""

    @classmethod
    def setUpClass(cls) -> None:
        """Load the platform-specific assembler and the sleep emulator."""
        sys.path.insert(0, str(PLAT))
        try:
            simulator = runpy.run_path(str(PLAT / "test_standby.py"))
        finally:
            sys.path.pop(0)
        cls.env = board_env(current())
        cls.sim = staticmethod(simulator["simulate_s3"])
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.loader = build_loader(Path(temp.name), current(), 1)

    def image(self, profile: int, key: int, mode: int) -> bytes:
        """Return the verified code and BL31-generated filter for this request."""
        ram = subprocess.check_output([self.loader, str(profile), hex(key), str(mode)])
        self.assertEqual(len(ram), 0x8000)
        return ram

    def test_decoded(self) -> None:
        """Override the board protocol and decode exactly the selected key."""
        for profile in range(1, 5):
            key = 0x13577231
            data = self.image(profile, key, 1)
            for test in (key, key + 1):
                with self.subTest(profile=profile, test=test):
                    apb, xram, _ = self.sim(
                        self.env, ir_config=data, frame=test, wake_sec=1, timer_ticks=1
                    )
                    self.assertEqual(xram[0x7FF8], 1 if test == key else 2)
                    self.assertEqual(
                        apb[0xF8001004], [0x1F17, 0x5F17, 0x9F17, 0xCB17][profile - 1]
                    )
                    if test == key:
                        self.assertEqual(
                            int.from_bytes(xram[0x7FF0:0x7FF8], "little"), key
                        )

    def test_raw(self) -> None:
        """Check split, overflowing, aborted and completed frames including toggles."""
        keys = {
            5: 0xC35,
            6: 0x23DCDD22,
            7: 0x2456ABCDEFFA,
            8: 0xCD546721AF,
            9: 0x300C,
            10: 0x1C800F040C,
        }
        for profile, key in keys.items():
            for mode in (1, 2):
                data = self.image(profile, key, mode)
                good = (
                    distance(profile, key)
                    if profile < 9
                    else biphase(profile == 10, key)
                )
                bad = (
                    distance(profile, key ^ 1)
                    if profile < 9
                    else biphase(profile == 10, key ^ 1)
                )
                packets = [
                    (1, good[:4]),
                    (2, []),
                    (5, good),
                    (1, bad),
                    (1, good[:10]),
                    (3, good[10:]),
                ]
                cases = [(packets, 1), (packets[:4], 2)]
                if profile >= 9:
                    toggle = 1 << (11 if profile == 9 else 15)
                    cases.append(([(3, biphase(profile == 10, key ^ toggle))], 1))
                for trial, (queue, reason) in enumerate(cases):
                    with self.subTest(mode=mode, profile=profile, trial=trial):
                        n = len(queue)
                        apb, xram, writes = self.sim(
                            self.env,
                            ir_config=data,
                            mode=mode,
                            ir_packets=queue,
                            wake_sec=n,
                            timer_ticks=n,
                        )
                        self.assertEqual(
                            (apb[0xF8001004], apb[0xF8001028]), (0x3E800197, 15)
                        )
                        self.assertEqual(xram[0x7FF8], reason)
                        self.assertEqual(
                            int.from_bytes(xram[0x7FF0:0x7FF8], "little"),
                            key if reason == 1 else 0,
                        )
                        self.assertEqual(writes.count((0xF8001030, 0x70000)), n + 1)
