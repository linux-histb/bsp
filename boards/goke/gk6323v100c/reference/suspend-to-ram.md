# Suspend-to-RAM evidence and RAM test plan

**Result** — Disassembly of `p1` `.reg` (`section 0x000b`), `p7.atf`, `g_ddr_wakeup_check_code`, and `g_c51_code` has resolved the full S3 entry and wake chain on non-secure GK6323V100C silicon (`0xf8a90174 == 0x2a13c812`). Clean-room open-source PSCI `SYSTEM_SUSPEND` (TF-A BL31 + A32 wake stub + A64 SRAM helper + 8051 S3 mode with Always-On core power-cycle recovery watchdog) and Linux 6.18 system-sleep save/restore callbacks were verified on an earlier CM311-5 build (true S3 suspend/resume via Timer0 and physical IR remote, plus deep core power-down). See [`wol-pmoc-vbi-hdcp14-ddr-atlas.md`](wol-pmoc-vbi-hdcp14-ddr-atlas.md) for the complete 8051 IRQ router SFR (`0xb2..0xbd`), Ethernet WoL, USB wake (`PERI_CTRL+0xb4`), GPIO5, and KeyLED standby wake register specifications.

The clearest failure mode is loss of the code and stack needed to wake the CPU. BL31 is resident in DRAM. When the controller stops serving memory, code still running there cannot safely continue. The 802 kernel contains a separate SRAM helper for this reason. A safe implementation also needs the entire return path.

## Which firmware does what

| Object | Evidence from the two factory kernels |
|---|---|
| `g_8051_code` | Same 17,668 bytes at stock `0x1654df4` and 802 `0x1669630`. The sole literal pointers at `0x5b78d8` and `0x7b7bd4` respectively land in `hal_hdmi_hdcp22_mcu_code_load`. The supplied stock listing has 10,885 rows covering 17,665 consecutive matching bytes, leaving `22 ff ff`. This object belongs to HDMI. |
| `g_c51_code` | A distinct 25,600-byte MCS-51 object at 802 `0x1637d64`, referenced by `c51_ioctl` through `0x4b33e0`. The stock symbol table has no entry by this name. |
| `g_ddr_wakeup_check_code` | At 802 `0x1634fb0`. The caller at `0x4b18a8` maps `0xffff9000` for 12,288 bytes, then copies 11,700 bytes from this object. Its A64 entry loads an SRAM stack pointer of `0xffffe000` and calls offset `0x3fc`. The string table includes `ddr_enter_self`, `save_lpddr4_reg` and `clock_power_down`. |

Offsets in the preceding table are relative to each decompressed kernel. The name absence in the stock kernel leaves open an external module or alternate build. The separate 802 code is useful evidence, with no claim of identical stock PMOC integration. The 17,668-byte HDMI `g_8051_code` microcode is tracked at `boards/goke/gk6323v100c/firmware/gk6323-hdcp22-mcu-8051.bin` (SHA-256 `529de43b7779c81a97abe23954fa84ef8b0a3713be99d9fc73705382625f9157`), while unshipped vendor PMOC/SRAM blob digests remain in the offline analysis archive.

## Factory call and return path

1. The ARM32 Linux wrappers at stock `0x7ddacc` and 802 `0xb350d8` prepare PSCI SYSTEM_SUSPEND function `0x8400000e`, a converted `cpu_resume_arm` address and zero context. Both expose a `psci_suspend_ops` entry. This establishes compiled support. A run-time feature response and actual platform selection still matter.
2. In 802, `c51_suspend` at `0x4b1964` calls the LED setup, SRAM loader and `c51_load_para`. `c51_get_wakeup_mode` and `c51_get_standby_period` map `0xf8407ff0` and `0xf8407ff8`. MCU status accesses map `0xf840f000`. The PMOC path also suspends temperature and voltage management. A complete call chain on this particular stock board remains unverified.
3. P7 BL31 has an AArch64 dispatcher at file offset `0x40ec`. Its feature gate precedes two signed-byte dispatch tables. IDs `0x8400000e` and `0xc400000e` dispatch to `0x41b8` and `0x41c0`, converging on `0x3df0`. The capability setup at `0x452c–0x4558` tests three platform callbacks. The returned table at `0x88f8` has all three. The state producer at `0x1d18` writes state 2 at both CPU and cluster levels. The system-suspend path checks the last active CPU, validates the entry and calls generic suspend. Its off and reset calls are separate.
4. The platform suspend callback at `0x1d7c` calls the interrupt-state path at `0x197c` and console teardown at `0x18dc`. The finish callback at `0x1dbc` checks cluster state 2 and calls runtime console and GIC restoration at `0x1880` and `0x19b4`. These routines are evidence for the need to retain redistributor and distributor state. A CPU-interface enable alone would be insufficient.
5. In the final power-down path at `0x1e4c`, CPU0 calls `0x7028`. The other cores follow a barrier and WFI path. The primary writes `0x08026fc0` to `0xf840ec20` and `0x08020110` to `0xf840ec34`, calls an EL3 control-register helper, and branches to `0xffff9000`. The factory system-off callback also reaches `0x7028`. The open cold-off path deliberately stays independent.
6. The two addresses correspond to different instruction sets. At p7 file offset `0x6fc0` an **A32** stub loads the word from `0xf8a80100`, writes it to RVBAR at `0xf8a80034`, sets the low four mode bits at `0xf8a80030` and requests a warm reset before waiting. At `0x110` an **A64** entry sets up EL3 vectors, stack and control state and reaches the warm-boot path. The CPU_ON writes at `0x1bb4–0x1bb8` are a separate use of these registers. The Linux `set_scu_boot_addr` reference to `0xf8000084` does not by itself identify an S3 return address.
7. **Resolved below (`Resolved S3 wake chain`)**: BootROM + `.reg` `section 0x000b` + authenticated 48 KiB DDR Auxcode consume `0xf840ec20`/`0xf840ec34`/`0xf840ed00`, restore LPDDR4 out of self-refresh, copy `*(0xf840ec34)` into `0xf8a80100`, and branch to the A32 wake stub `*(0xf840ec20)`.

## DDR and clock sequence in the 802 SRAM code

The following are offsets within the 11,700-byte helper. The dictionary-based simulator (`tools/retention-model.py`) decodes just `[0x13c,0x280)`. It never executes factory machine code. It models loads and stores only for listed addresses. Seven tests (`logs/retention-model.log`) covered both controller paths, rank conditions, two stuck status bits and the clock tail. The [model trace](data/retention-model.tsv) contains synthetic inputs.

**Saved state.** At `0x460–0x4bc` the helper records four groups starting at `0xf8a3c210` with stride `0x80`. Each holds 13 words. Records at `0xf840ed00` have a word count, a source address and the values. At `0x4c0–0x5a4` the vendor binary writes `0xf8a3c140` (5 words), `0xf8a3c1d4`, and `0xf8a3c1f4` starting at `0xf840edf0`, but `0x5a8–0x60c` + `0x750` reuses `x0 = 0xf840edf0` without advancing it, immediately overwriting `0xf840edf0..0xf840ee20` with the four lane groups (three, one and two words at `base + 0x3ac`, `base + 0x3d0` and `base`, with `base = 0xf8a3c270 + 0x80 × lane`). The tail at `0x610–0x680` appends paired set/clear records for bit 19 at `0xf8a3c070` and bit 15 at `0xf8a3c004`, followed by a zero terminator at `0xf840eee0`. BootROM + Auxcode replay this exact surviving `0xf840ed00..0xf840eee0` table on S3 wake.

**Self-refresh entry.** Offset `0x704` calls `0x13c`. The helper samples `0xf8000f04` and `0xf8a38050`. It writes 1 at `0xf8a38000` and waits for bit 0 at `0xf8a38294` to become 1. If `0xf8a3c02c & 7` is 6, it repeats that handshake at `0xf8a39000` and `0xf8a39294` and selects `0x3e80`. The stock main profile programs `0x1c0686` at the selector address, compatible with this branch. For other values it clears bit 7 at `0xf8a3c078` and selects `0x2a00` when the sampled system value is nonzero and bits 21 through 20 of the first controller field equal 1. Otherwise it selects `0x2800`. The common tail writes the selected value at `0xf8a3d014` and sets the low two bits at `0xf8000058` to 2 while preserving the upper bits.

Both status loops have no visible timeout. The simulator imposes its own step limit. A production implementation needs a documented recovery path even if the first channel accepts self-refresh and the second one stalls.

**Clock and MCU handoff.** Offset `0x708` calls `0x214`. With CRG base `0xf8a22000`, the observed operations are `+0x128 ← 0x304, 0x704`, `+0x58 ← 0`, `+0x48 ← 0x204, 0x604`, then bit 20 set at `+0x04`, `+0x2c` and `+0x44`. The caller writes `0x80510001` at `0xf80000bc` and sets bit 0 at `0xf840f000`. It ends with DSB, ISB and a WFI loop at `0x740–0x74c`. This does not identify a returning function.

**Exit evidence.** The primary v120 register table includes command 2 followed by a clear-bit poll on each controller, plus PHY strobes. These are exit candidates only. No captured boot condition, retained clock or PHY replay sequence shows that this table executes after a real wake. The alternative would risk executing ordinary DRAM initialization over the suspended kernel.

## IR, timer and board selection

The 802 C51 code uses inline four-byte constants following a helper call. Treating those constants as instructions produces misleading branch targets in linear disassembly. At `0x5415` and `0x542e` there are conditional writes of `0x66031013` or zero to `0xf8000080`. The value is a marker. Its presence does not identify the resume PC. The timer path around `0x5b8e–0x5be3` uses `0xf8002008`, a load of 24,000,000 at `0xf8002000`, control `0x62` and an acknowledgement at `0xf800200c`. That is consistent with a one-second countdown on a 24 MHz source. Open-source `standby.asm` now implements `Timer0` standby wake (polling with `0xc2` `IE=0` and halting/clearing `Timer0` before core power-on so Linux `SPI 24` is not spuriously asserted) alongside IR, HDMI CEC, Ethernet WoL, USB, and GPIO5 standby wake, and `rtc-gk6323-pmoc.c` accounts for elapsed time on resume (`CONFIG_PM_SLEEP=y`, `# CONFIG_RTC_HCTOSYS is not set`, `/timer` `arm,no-tick-in-suspend;`).

Before arming the 8051 for mode 2 (`SYSTEM_OFF`), BL31 clears any stale DDR
resume marker. On an IR match, `standby.asm` records the wake source, clears
`0xf8000080` and writes `1` to the always-on power controller at `0xf8000008`.
The controller restores core power and BootROM starts an S5 cold boot.
The 8051 stage-7 watchdog allows up to 15 seconds before `WDT0` fallback,
with a bounded software loop if Timer0 stops ticking. U-Boot's `timer_init()`
clears `MCU_START` bit 0 before console initialization (`board_f.c:954–962`,
`gk6323-timer.c:26–35`), halting the 8051 and ending watchdog coverage.
This watchdog cannot recover a later U-Boot stall before BL31 loads.
BL31 calls `gk6323_pmoc_resume()` later for cold-boot cleanup (`platform.c:182`).
On S3 warm resume, `gk6323_pwr_domain_suspend_finish()` uses the same call
to halt the 8051 after restoring the GIC.

The eight original words, in receiver order, are `23dcff00 a857ff00 a8579f00 23dcdd22 e7181420 23dc4cb3 23dc4db2 23dc1608`.
The BSP budgets 4 KiB (1,024 32-bit words) of 8051 IRAM for the standby image.
At build time, `tests/test_gk6323_pmoc_8051.py` checks the word count of the
selected board's `standby.asm` image generated by `assemble.py`. The assembler
also rejects code that would extend beyond `0xf8400000..0xf8406fff` into
the parameter block at offset `0x7000`. The current CM311-5 image is
4,025 bytes. BL31 expands only the selected raw IR word into windows in
parameter SRAM. The RTC attribute and upper key word require the versioned
[standby mailbox](wol-pmoc-vbi-hdcp14-ddr-atlas.md#raw-mode-and-verification).
Without an override the compiled power table remains in use.

The 8051 tests (`logs/tfa-variants.log`) exercised all eight keys, six synthetic alternate keys, an invalid count, repeat events and wrong frames. With LED mode 0 there was no access to the GPIO5 page. This test models the digital receiver output. It gives no measurement of optical reception.

## Linux 6.18 integration

| Component | Status and remaining requirement |
|---|---|
| PSCI | `drivers/firmware/psci/psci.c` registers deep sleep after a successful feature probe. `cm311_5_defconfig` enables `CONFIG_SUSPEND=y` with `# CONFIG_RTC_HCTOSYS is not set` (sleep duration is injected directly by `rtc-gk6323-pmoc.c` via `timekeeping_inject_sleeptime64()`). The Hi3798CV200 monitor driver checks a different root compatible and CVPM ABI and is not used. |
| GIC | `irq-gic-v3.c` has CPU PM callbacks. TF-A must independently handle the full distributor and redistributor context when the cluster loses state. |
| PL011 | `amba-pl011.c` calls serial-core suspend/resume and handles console clock state; console resume and live UART0 output across S3/S5 have been verified on CM311-5 hardware. |
| CRG | `crg-hi3798mv310.c` implements full GK6323 S3 sleep-state save/restore via `gk6323_crg_syscore_ops` (invoking `gk6323_regulator_syscore_early_resume()` before restoring HPLL, GPU clock mux, AIAO skip-divider latch, and all 36 `gk6323_crg_pm_regs[]`) plus `gk6323_crg_pm_ops` (`resume_noirq` consumes a valid CPU `saved_rate` once). |
| DW-MMC | `dw_mmc-hi3798mv200.c` saves/restores the dedicated two-resource GK6323 eMMC variant across S3, restores full `0x00..0x3c` IOShare pads, `CDTHRCTL`, `DTO_FIX`, and `RST_N`, and retunes 100 MHz HS400 (live-verified across 9 consecutive S3 cycles and 50 MHz fallback recovery). |
| FEMAC | `hisi_femac.c` powers down the integrated variant or arms MAC PMT `WAKE_MAGIC`/`WAKE_UCAST`, then restores power, MDIO, PHY and networking on resume. With no saved link, the post-audit code polls `phy_read_status()` up to 60 times at 50 ms intervals to synchronize `MAC_PORTSET` with negotiated speed and duplex. See [the board ledger](cm311-5-parity.md) `#13` for tested link states and wake filters. |
| USB2 | `phy-hi3798mv310-usb2.c` defers PHY clock gating to `suspend_late` unless USB wake needs the active PHY. For `pwr_state != GK6323_USB2_PWR_OFF`, `resume_early` restores clocks and analog state before OHCI/EHCI/DWC2 resume. The headless run traced both callbacks across two RTC wakes. See [the board ledger](cm311-5-parity.md) `#14` for device and wake coverage. |

### RTC alarm ownership

Linux schedules an absolute `CLOCK_REALTIME` hrtimer while awake. For deep
sleep, `suspend_noirq` hands the countdown to the 8051 and cancels the
hrtimer. The final syscore check recomputes the countdown after CPU
offlining. An alarm that has become due aborts suspend with `-EBUSY`.
In s2idle Linux keeps ownership. A wake alarm blocks s2idle if the timer
would stop.

Resume reads the wake reason, key and elapsed seconds and clears the result
at `0xf8407ff0..0xf8407ffc` before injecting nonzero elapsed time through
`timekeeping_inject_sleeptime64(&sleep_ts)`. The driver clears the countdown,
returns ownership to Linux, reports any expiry and rearms a future alarm.
An aborted suspend has no new MCU elapsed time to inject.

## Safe RAM test plan

1. **Completed offline.** A diskless QEMU virt guest booted the built Linux Image with a tiny static initramfs. The guest reported `[s2idle]` and `freeze mem`. It ran the freezer and devices stages with automatic return, restored `pm_test` to `none` and powered down. Both commits passed. The guest had no GK6323-specific devices.
2. **Only on an independently authorized lab board later.** Use the existing known-good volatile boot route and the original memory map. Use a RAM root and no writable storage. Keep a recovery path that does not depend on the candidate firmware. Validate an ordinary RAM boot, compare boot ID and hashes and inspect power states. Run staged freezer and device tests with automatic return before considering deeper sleep. Verify eMMC reads, IRQ delivery, clocks, console, networking and USB after each cycle.
3. **Deep-sleep verification criteria.** Require verified SRAM execution, non-secure silicon gating (`0xf8a90174 == 0x2a13c812`), direct GIC-600 distributor/redistributor save/restore without `GICR_WAKER.Sleep` stalls, CRG/regulator/IOShare/eMMC/FEMAC resume, Always-On core power-cycle 8051 watchdog recovery, identical `boot_id` and intact RAM canaries across `echo mem > /sys/power/state`. Never infer deep sleep from the word `mem` in `/sys/power/state` alone.
4. For any future implementation, use an external power measurement or controller status trace, same boot ID and surviving RAM canaries, a returning user process, and a wake reason that distinguishes each key and the timer. Repeat with an early wake and a failed second-channel acknowledgement. Confirm that ordinary power-off still cold-boots. A reboot or s2idle-only result fails S3 acceptance.

*(The four numbered steps above document the initial offline pre-hardware validation plan; end-to-end live CM311-5-ZG S3/S5 verification results are recorded in the sections below.)*

## Resolved S3 wake chain (disassembly-verified)

Exhaustive instruction and literal scans of `p1` fastboot SPL + decompressed U-Boot, `g_c51_code`, and `p17` prove **zero** reads of `0xf8000080`, `0xf840ec20`, `0xf840ec34`, or `0xf840ed00` and **zero** writes to `0xf8a80100` in fastboot or 8051 code.

1. **Consumer of S3 mailboxes**: On-chip masked BootROM + `p1` `.reg` table (`section 0x000b` wakeup path vs `section 0x0007` cold boot) + authenticated 48 KiB DDR Auxcode. Fastboot (`p1[0x10000:]`, linked at `0x00c10000`) is completely bypassed on S3 wake.
2. **Non-secure bypass**: When `*(u32 *)0xf8a90174 == 0x2a13c812` (non-secure silicon), the SRAM helper skips hardware cipher/hash verification (`verify_ddr` and `verify_lpds`), zeroes `0xf840ec00..0xefff`, writes only `0xf840ec20` (A32 wake stub), `0xf840ec34` (A64 warm entry), and the zero-terminated LPDDR4 PHY register replay list at `0xf840ed00`.
3. **8051 core power-collapse handshake**:
   - SRAM helper sets `0xf80000bc = 0x80510001` and starts 8051 (`0xf840f000 |= 1`).
   - 8051 sets bit 9 of PMC `0xf8a230bc` and polls `(read(0xf50400d8) & wfimsk) == wfimsk` (where `wfimsk = read8(0xf8407048) & 0xf0`, defaulting to `0xf0` if zero, covering all online CPUs in WFI), then enters the always-on-only phase and clears `SC_CTRL` `0xf8000000[1:0]`; when `coreoff != 0` (S5 or standard IR/Timer/CEC/GPIO5 S3 standby) it writes `0x00124f80` to `0xf8000038`, writes `0` to `0xf8000008` (`SC_LOW_POWER_CTRL`), and polls `(read(0xf8000040) & 0xf0) == 0x60` (`SC_POWER_STAT`); when ETH WoL or USB wake is armed in S3 (`coreoff == 0`), 8051 keeps the main core rail powered (`0xf8000008` stays `1`) and defers writing `0x00124f80` to `0xf8000038` until the `s3_wake` power-cycle pulse so FEMAC/USB2 wake logic remains live.
   - On wake event (IR, timer, CEC, GPIO5, ETH WoL, or USB), 8051 writes `0x66031013` to `0xf8000080` (or `0` in S5 cold-boot `mode == 2`) and clears bit 1 of `0xf8000094`; if `coreoff == 0` (ETH/USB wake) it then writes `0x00124f80` to `0xf8000038`, pulses `0xf8000008 = 0`, polls `SC_POWER_STAT[7:4] == 6`, and writes `1` to `0xf8000008` so BootROM runs the S3 warm-reset wake path; if `coreoff != 0` it directly writes `1` to `0xf8000008` to power the main core domain back on.
4. **BootROM to BL31 return**: BootROM replays `.reg` `section 0x000b` (`0xf8000058 = 5`, `0xf8a3c004 = 0x8000 -> 0`) + Auxcode PHY replay from `0xf840ed00`, exits DMC0/1 self-refresh, copies `*(0xf840ec34)` into `0xf8a80100`, and branches in AArch32 to `*(0xf840ec20)`. The A32 wake stub loads `0xf8a80100` into CPU0 RVBAR (`0xf8a80034`), sets `0xf8a80030 |= 0xf`, and triggers AArch64 warm reset via `RMR_EL3` (`MRC/MCR p15, 0, r3, c12, c0, 2` `|= 3`).
5. **Open-source clean-room implementation**: Requires zero new proprietary blobs beyond the BootROM-authenticated 48 KiB DDR Auxcode already needed for cold boot.

## Live hardware verification (CM311-5-ZG)

These historical measurements came from an earlier build on physical
non-secure GK6323V100C hardware (`0xf8a90174 == 0x2a13c812`, CM311-5-ZG
`MV033V02`). The [board ledger](cm311-5-parity.md) records later results
for each firmware and Linux build.

- **CPU hotplug and staged PM**: Secondary core offline/online transitions (`CPU1..3`) set PMC `0xf5040000 + core*0x1c` `BIT(0)`, reach `0xf5040014 + core*0x1c == 3`, and boot cleanly (`0 ms` poll); `pm_test = devices`, `processors`, and `core` all pass with `0-3` online.
- **Consecutive true S3 round-trips (`pm_test = none`)**: Back-to-back Timer0 S3 cycles (5 s and 65 s via `MCU_WAKE_SEC` at `0xf8407040`) and two consecutive physical IR remote wake cycles (with 8051 `ir_disable` matching stock `0x6146` and `ir-hix5hd2` resume reset matching stock `0x41d0f4`) returned to the same Linux instance with identical `/proc/sys/kernel/random/boot_id`, bit-identical 4 MiB `/dev/shm` RAM canary SHA-256, `0xf8407003 == 0x06`, `MCU_TRACE` (`0xf8407044`, moved clear of the 8-key `0xf8407008..0x7027` table) reaching `0x50`, `0xf840f000 == 0`, and `0xf8000080 == 0`.
- **Factory-aligned `PSCI SYSTEM_OFF` (`mode = 2`, `deep_restart`)**: Verified live on CM311-5-ZG via physical IR remote 5 s long-press power-off (`HandlePowerKeyLongPress=poweroff`) and short-press cold wake: TF-A disables GIC distributor/SGI/PPI forwarding, pulses `SEV` until secondary cores leave `cpu_park_loop` WFE into WFI, hands the SoC to the SRAM helper and 8051 (`SC_LOW_POWER_CTRL 0xf8000008 = 0`, `SC_POWER_STAT == 0x60`), and on IR wake runs `ir_disable`, writes `0xf8000080 = 0`, and powers the core domain back on (`0xf8000008 = 1`) for a clean BootROM `.reg` `section 0x0007` cold boot (`MCU_READY == 0x060002a5`, `MCU_START == 0`, new `boot_id`, RAM cleared, zero kernel errors). Short-press remote S3 (`HandlePowerKey=suspend`) also passed end-to-end (`MCU_READY == 0x060001a5`, identical `boot_id` and 4 MiB RAM canary).
- **Post-S3 peripheral health**: Full 4-core SMP, 100 MHz HS400 eMMC (`dw_mmc-hi3798mv200` full `0x00..0x3c` IOShare pad restore + `RST_N`), FEMAC 100 Mb/s link, USB2, Bluetooth (`hci0`), Cortex-A55 PMU, thermal sensor, all 18 Multicipher `AF_ALG` algorithms, HDCP 2.2 MCU, and VPSS (`TNR+SNR`, `MCDI`) all operated cleanly with zero kernel errors or warnings.
- **Earlier wake tests.** `31-step18-femac-10m-wol-spi.log` recorded three S3 cycles covering `WAKE_MAGIC`, `WAKE_UCAST` and `WOL_OFF`. `37-step17-18-uart-s3-latency-gpio5-usb-ohci.log` recorded concurrent EHCI and OHCI traffic and a USB wake code (`0xf8407ff8=0x5`) with zero seconds in standby. The log verifies 25 OHCI descriptor reads after resume. It does not establish the physical trigger. Track WoL with the interface down separately from ordinary link recovery. See [the board ledger](cm311-5-parity.md), rows #13 and #14.

### Peer CPU and wake checks on 2026-12-29

With BL31 `c139566fe86b` and Linux `ccb9fabf5cb0`, the timer woke the board
after 9 s in S3 with CPU3 offline. The boot ID stayed unchanged and a pinned
task ran on CPU3 after it came back online. This exercised normal S3 entry.
A later RAM test used a diagnostic BL31 based on `4645f7590b87`.
A 30 ms delay after CPU1 published `AFF_STATE_OFF` left CPU1 pending
(mask `0x20`) at the `SYSTEM_SUSPEND` timeout. Linux returned `EPERM`
without entering S3. The boot ID stayed unchanged and all four CPUs
ran tasks afterward.

During a separate `SYSTEM_OFF` test, CPU3 began a 2.5 s spin outside WFI.
Linux reported `SMP: failed to stop secondary CPUs 3`. The board stayed
down until an AC cycle. This agrees with the cold standby fallback below.
The release console captured neither the BL31 branch nor its pending mask.

The IR emitter trial yielded no receiver interrupts while awake. S3 ended
on the timer with the 4 MiB RAM canary intact. S5 required an AC cycle.
The original handset then woke S3 after 13 s and S5 after 20 s with
`0x23dcdd22` on the same build. Delivery from the separate emitter
remains unverified. The [field tests](cm311-5-parity.md#310-handset-projector-and-usb-tests-on-2026-12-29)
also distinguish immediate USB wake from the delayed mouse triggers
on the later kernel.

### CEC input selection in S3

Before invalidating the CEC adapter for suspend, the GK6323 HDMI bridge
takes a snapshot under the adapter lock. A configured playback device
passes its physical address to the RTC driver. Disconnected and
unconfigured devices and other logical address types pass zero. The
[mailbox](wol-pmoc-vbi-hdcp14-ddr-atlas.md) at `0xf8407058` is separate
from the 15-bit logical address mask at `0xf8407054`. BL31 clears the
path on fallback to the default logical address, on resume and for S5.

With CEC wake enabled, the 8051 accepts a TV broadcast of Set Stream Path
(`0f:86:high:low`) only if its two operands match the local path in wire
order. The root and disconnected paths never match. The controller drops
frames with an RX error. A power status query, an Active Source broadcast
and selection of another HDMI input leave the receiver waiting. The
existing Image View On, Text View On and power key rules are unchanged.

## Exhaustive Silicon Parity Audit Additions (TF-A PSCI, 8051 Timeouts, Resume Ordering)

### TF-A PSCI & 8051 PMOC Robustness

CPU0 owns the SRAM suspend entry and cannot be restarted by `CPU_ON`.
With `SPD_none` and no EL3 SPMC, `gk6323_migrate_info()` advertises CPU0
as resident and non-migratable. The early `CPU_OFF` check denies offlining
CPU0 and permits secondary CPU hotplug.

BL31 polls peers up to 100 times at 100 µs intervals, issuing `SEV` after
each failed check. It omits an `AFF_STATE_OFF` peer only after confirming
reset or power-down. Other peers must reach `STANDBYWFI`. After PMOC
preparation BL31 writes the caller and waiting peers to `MCU_WFI_MASK`
(`0xf8407048`). The 8051 defaults to `0xf0` if the mask is zero.

- **`SYSTEM_SUSPEND`.** BL31 omits the capability at setup if the SRAM
  helper does not fit or PMOC is unavailable. At runtime, a peer timeout
  makes `gk6323_get_sys_suspend_power_state()` select CPU retention and
  cluster RUN. TF-A returns `PSCI_E_DENIED` before PMOC preparation.
  A failure during preparation triggers a platform reset.
- **`SYSTEM_OFF`.** Any core can initiate shutdown. BL31 checks
  `GICR_PWRR` before clearing interrupts on powered redistributors.
  On success it arms the caller's PMC `BIT(0)` before entering SRAM.
  A peer timeout selects `gk6323_pmoc_cold_standby()`, which leaves
  the bus and DRAM running.

The 8051 bounds APB transfer retries. Failure of optional CEC access stops
polling but leaves teardown armed. The diagnostic word at `0xf8407fec`
and the stage byte at `0xf8407003` distinguish these recovery paths.

- `0x8051e001` / `0xe1` covers handoff or pre-power-request APB faults and
  a WFI timeout. The 8051 clears `0xf8000080` and falls back to WDT0.
  The diagnostic matches stock `g_c51_code` at `0x4ad7..0x4aeb`.
- `0x8051e002` / `0xe2` covers a missing `SC_POWER_STAT[7:4] == 6`
  acknowledgement or mandatory power or wake-source I/O failure after WFI.
  The 8051 clears the resume marker, writes `1` to `0xf8000008` and waits
  for the rail to settle before accessing WDT0 in the main power domain.
- `0xee` marks warm-resume watchdog recovery. If BL31 fails to halt the
  8051 within 15 seconds or the time base fails, the always-on controller
  power-cycles the core for a cold boot.

### Linux S3 resume ordering

1. The CRG syscore callback runs before the PWM1 regulator callback.
   It calls `gk6323_regulator_syscore_early_resume()` first. Fixed supplies
   need no restore. PWM1 must cover the calibrated target and remain within
   the rail limits. Only a voltage increase incurs `mdelay(10)` before
   readback. A fault blocks rate changes and leaves the GPU gated.
2. The CRG restores HPLL, the GPU selector, the AIAO divider latch and
   the saved gates. A GPU selector change requires a rising edge on
   `CRG+0x124[10]` with all three GPU gates enabled. Failed readback
   latches `rate_fault` and closes the gates.
3. Before cpufreq resumes, `hisi_histb_cpu_clk_resume()` consumes the valid
   APLL rate saved by syscore suspend. `clk_get_rate()` refreshes the clock
   framework after BootROM selects 800 MHz (`CRG+0x48 = 0x700`, divider 4).
   If the rate differs, `clk_set_rate()` lets the PWM1 `PRE_RATE_CHANGE`
   notifier veto a ramp. The normal rate path selects `CRG+0x48[8:6]`
   divider 2 before raising the APLL to 1.2 GHz, keeping FCM at or below
   533 MHz. The driver checks the AXI divider even when the rate matches.

Two S3 trials restored the selected 1200 and 400 MHz CPU settings. All four
CPU and six GPU operating points and 72/72 loaded transitions passed after
wake (see [the board ledger](cm311-5-parity.md), row #06).
