# GK6323V100C Ethernet, hardware ID and system timer follow-up

The changes are in linux-lane4.mbox (`linux-lane4.mbox`). The 802 kernel shows that the PHY calibration comes from two places. Boot code supplies the base values. A production field in a separate register selects a correction. Linux previously made that correction a constant.

## Ethernet PHY at MDIO address 2

The factory trees both describe internal MII at address 2. I found no `gketh` symbols, `gketh` string or `chiptrim0` string in the supplied stock 4.9.118 kernel, and none of the eight vendor modules is named for this driver. I could confirm the probe and resume sequence in `kernel802.bin` only. All offsets below are file offsets in that decompressed image.

| Offset | Observed behavior |
|---|---|
| `0x9f898c`, `0x9f8ab4–0x9f8b04` | Probe looks for `chiptrim` and reads `chiptrim0` on the first port. For a nonzero raw word, bits 15–11 supply LD, bits 10–8 supply the second field and bits 5–0 supply the third field. A property explicitly containing zero selects packed `0x16030e`. An absent property leaves the packed word zero. |
| `0x9f8b94`, `0x9f8be8`, `0x9f6bfc` | Probe resets the PHY and initializes the MDIO bus. The bus path calls `gketh_fix_internal_phy_trim`. |
| `0x9f8578`, `0x9f85b8`, `0x9f85fc`, `0x9f8618` | The resume path includes PHY reset, clock preparation, trim replay and `phy_init_hw`. |
| `0x9fa16c` | The helper checks the composite chip ID against `0x18c3010200` and tests the enabled/internal port flags. Linux already selects the dedicated internal path by the GK6323V100C compatible and PHY link. The constant is an observed factory comparison value, never injected into the reported ID. |
| `0x9f9db8` | A packed zero selects automatic hardware trim. Up to three waits of 250 ms precede tests of bit 0 in expansion register `0x3057`. |
| `0x9f9e2c`, `0x9f9e48–0x9f9e6c` | Only a nonzero packed trim causes the factory function to map and read **four bytes** at `0xf8ab0178`. The value supplies a selector. The original three settings remain in registers from the caller argument. |
| `0x9f9e70–0x9f9ef4`, `0x9fa140` | The decoded comparison selects an LD increment of three or five. Addition wraps within five bits. |
| `0x9f9ef8–0x9fa15c` | Clause 22 register `0x1e` selects an expansion address. Register `0x1d` accesses its data. Read-modify-write `0x3050/51/52` with masks `0x1f/0x07/0x3f`. Warn if `0x3053` bit 1 was already set, still request calibration with bit 0, then poll bit 1 up to 3,000 times at 100–150 µs intervals. The timeout path warns and falls through to read back all three settings. |

The selector has year-like bits 21–16, month-like bits 25–22 and day-like bits 30–26. The name of each field is inferred from the comparisons. The tests compare the raw bit fields, including values outside calendar ranges.

| First field | Condition on the other two fields | LD adjustment |
|---:|---|---:|
| 21 | Second greater than 10, or second equal to 10 and third at least 2 | +3 |
| 22 | Second less than 4, or second equal to 4 and third at most 13 | +3 |
| Any other case | Includes a missing selector cell on an older device tree | +5 |

The comparison test (`tools/check-drivers.py`) reads the local 802 instructions, interprets the arithmetic and conditional branches and compares the result to the actual changed Linux functions compiled with simulated I/O. All 32,768 possible combinations agree. Exactly 332 select three and 32,436 select five. This is a count of encodings. It gives no estimate of production dates or the fitted die.

### Linux integration

* The existing OTP driver maps the original `0x24`-byte command area. The new optional second resource covers only `[0xf8ab0178,0xf8ab017c)` on GK6323V100C. A four-byte NVMEM request at `0x178` returns the direct shadow word with only bits 30–16 retained. The indirect port accepts only a four-byte temperature read at `0x258`, one-byte HPM reads at `0x44c..0x44f` and a four-byte GK6323 trim read at `0x4fc`. It checks status bit 4 both before and after a read and returns `-EACCES` on an access error. The shadow selector does not support partial reads.
* The optional `fephy-trim` cell belongs to `ethernet-phy@2` on CM311-5. This keeps the Ethernet controller's MAC-address cell independent. Firmware with no selector link retains the legacy +5 policy for supplied packed values. When an explicitly linked cell cannot be read the driver returns that error, including deferred probe. No guessed trim values are substituted.
* FEMAC caches the immutable adjustment once and applies it to a fresh copy on each MDIO reset. The original packed value survives suspend cycles. The existing `hisi_femac_drv_resume` runs MDIO reset before `phy_init_hw`. The separate Festa driver introduced in `cf38f4bd0873` still applies its PHY-ID-specific patches and energy-detect setup. No second writer was added there.
* On CM311-5 (`gk6323v100c-cm311-5.dts`), `ethernet-phy@2` binds both `fephy-trim` (`SHADOW[0x178]`) and `fephy-otp` (`OTP[0x4fc]`, `chip_trim0`) so `gk6323_fephy_otp_trim()` reads the base FEPHY OTP trim directly and avoids the 750 ms FEPHY ATE auto-trim timeout even without a bootloader handoff (boards omitting `fephy-otp` still fall back to automatic trim).

### FEMAC transmit queue

The port uses 12 TX FIFO slots and a 64-entry software ring with one
slot reserved. `ADDRQ_STAT[24]` reports whether hardware accepts a frame.
The count of outstanding mappings includes completed frames awaiting
reclaim, so it only bounds occupancy. Once it reaches 12, recheck FIFO
readiness and ring space after each submission. Reclaim holds the same TX
lock and wakes the queue only after freeing packets with both resources
available. Legacy ports arm the per-packet interrupt on stop. SFV300 and
GK6323 retain their FIFO-empty interrupt.

A busy return leaves the skb with the caller. Neither a drop nor a FIFO
underrun occurred. A DMA mapping failure consumes the skb and counts one
drop. The host test covers both paths, partial reclaim and ring wrap.

## Hardware chip ID

The low word comes from the existing SYSCTRL syscon at `+0xee0`. The high five bits come from PERICTRL `+0x840[20:16]`. The stock function starts at `0x3fea54` and the 802 function at `0x48424c`. Their combination is `((u64)((peri >> 16) & 31) << 32) | sys`.

The standard SoC bus keeps `soc_id` equal to `GK6323V100C` for existing consumers. The `revision` attribute now contains the complete ID as `0x` followed by ten hexadecimal digits. A missing syscon or failed read leaves the attribute absent. No value is inferred from the model. The code uses existing syscon compatibles and extents and needs no new DT binding. There is no claim that the numeric ID is a unique serial number or a decoded stepping; factory non-secure `drv_sys_get_die_id` / `drv_sys_get_die_id_64bit` (`stock` `0x407048..0x4072e0`) reads per-die wafer/lot/coordinate words from `OTP+0x170..0x17c, 0x1d0`, which unified `hi3798mv310-otp.c` and `histb-socinfo.c` intentionally omit (`serial_number = NULL`) to avoid exposing per-unit hardware identifiers.

## Five timer windows

Both images use load, value, control and interrupt-clear offsets `0x00/0x04/0x08/0x0c`. See stock `0x3fd418–0x3fd5dc` and 802 `0x481ea8–0x481fd4`. The control words are `0xc2` for the continuous source, `0xa3` for one-shot events and `0xe2` for periodic events. Both event modes select 32-bit control value 2 and write LOAD twice. The IRQ path writes 1 to INTCLR before dispatching the event.

The 32-bit ARM variant of `timer-sp804.c` has matching offsets, but it assumes an adjacent pair, a shared initialization model and a single event device. Its HiSilicon 64-bit variant uses different offsets. `timer-hi3798cv200.c` already implements one free-running source and four per-CPU channels with a double load and resume support. Lane 4 adds a dedicated Goke compatible and matches the observed Goke rearm sequence, keeping the existing CV200 rearm behavior.

| Role | Start | Length | GIC SPI |
|---|---|---|---:|
| Counter | `0xf8a29000` | `0x20` | None |
| CPU0 | `0xf8a2a000` | `0x20` | 26 |
| CPU1 | `0xf8a2a020` | `0x20` | 59 |
| CPU2 | `0xf8a2b000` | `0x20` | 27 |
| CPU3 | `0xf8a2b020` | `0x20` | 60 |

The binding describes these as one five-resource device at `timer@f8a29000` with a 24 MHz clock. The board inherits `status = "disabled"`. `timer_probe` skips disabled devices before invoking the driver. When `&gksp804` is explicitly enabled, `timer-hi3798cv200.c` registers a `rating = 499` 32-bit clocksource and 32-bit `sched_clock` (preempting the 56-bit `arch_sys_counter` rating `400`, matching `stock` `gksp804_timer_init`), while lowering GK6323 per-CPU clockevent rating to `400` with `CLOCK_EVT_FEAT_DYNIRQ | CLOCK_EVT_FEAT_DYNIRQ_STABLE_MASK` so `arch_sys_timer` (`450`) remains the primary clockevent provider. The architectural timer node is unchanged. The system timers do not implement PMOC wake.

## Verification and limits

Offline driver tests (`logs/driver-tests.log`), schema checks (`logs/driver-schemas.log`), and audit checks (`logs/audit.log`) validate the compiled DTBs, disabled timer resources, PHY links, syscon extents, module build, strict checks, and mailbox replay. Subsequent live CM311-5-ZG hardware verification confirmed 37-bit chip ID readback, OTP calibration, 10/100 Mbps FEMAC/FESTA link & WoL, and all 5 SP804 windows / 4 physical GIC SPIs (`26/59/27/60`) across CPU hotplug and S3 (see `cm311-5-parity.md` `#05`, `#10`, `#13`).

## Exhaustive Silicon Parity Audit Additions (OTP, Thermal/DDR Refresh, HPM Regulator, SP805)

### Non-Secure OTP Read Alignment & `OTP[0x4fc]` Dual Trim Map
- **Word-aligned OTP reads** (`hi3798mv310-otp.c`): the OTP controller (`0xf8ab0000`) returns 32-bit aligned words; non-word-aligned byte reads must mask the address with `offset & ~3U` and extract `(word >> ((offset & 3U) * 8)) & 0xff`. The GK6323 NVMEM address space extends to `0x500` to cover `0x4fc`. The command registers occupy only `0x24` bytes.
- **Dual meaning of `OTP[0x4fc]`** (verified in retail `stock` and live silicon):
  - Bits `[19:16]`: per-chip HDMI PHY IO trim -> written to `SYSCTRL 0xf800005c[11:8]`.
  - Low bytes + wafer date in `SHADOW[0x178]`: FEPHY factory trim fallback (`fephy-otp` NVMEM cell in `hisi_femac`), avoiding the 750 ms FEPHY ATE auto-trim timeout.

### Thermal Sensor, `SC_GENM13`, LPDDR4 High-Temp Refresh & HPM Regulator
- **Continuous tsensor mode**: `0xf8a23028 = 0x72` enables continuous sampling across the 4 sensor data registers (`0xf8a23030..0x3c`).
- **Live thermal band register (`SC_GENM13`, `0xf80000b4`).** The driver preserves the reserved `0x66031013` marker. The cold flag enters at `<= 30 °C` and stays set through `39 °C`, clearing only above `39 °C`. Transitions notify the shared PWM regulator. The high flag enters at `>= 115 °C` and clears only below `100 °C`. At `>= 125 °C` the critical marker `0x11111111` takes precedence. Below that threshold the driver writes `0x22222222` while high is latched, `0x33333333` while cold is latched and `0` otherwise.
- **LPDDR4 high-temperature refresh rate doubling** (`802` `android` kernel `0x4b7d78`/`0x4b7f2c`; absent in retail `stock` 4.9 binary): when `DMC0_DDR_TYPE (0xf8a38050)[3:0] == 8` (LPDDR4) and `CRG DDRPLL >= 500 MHz`, `hisi_thermal` halves `tREFI` (`DMC0 0xf8a38108[10:0]` and `DMC1 0xf8a39108[10:0]`: `129 -> 65` at or above `95 °C`, restored `65 -> 129` at or below `90 °C`). BootROM resets both controllers during S3. On resume the sensor driver reapplies the selected refresh interval to both DMCs, retaining the previous band if the first sample is invalid.
- **Shared CPU/GPU HPM voltage calibration** (`hi3798mv310-regulator.c`):
  - Uses LPDDR4-aware CPU HPM curve (`SC_GENM6 0xf8000098`), mirrors OTP `0x44d` / HPM word into `SC_GENY7 (0xf8000f1c)`, enforces `GK6323_MIN_UV = 720000` (720 mV), and calibrates the 2-band GPU HPM curve synchronously via `gk6323_regulator_calibrate_gpu_opps()` called from `lima_devfreq_init()` prior to initial rate programming and EM registration, paired with `clk_notifier_register()` on `cpu_clk` and `gpu_clk`.
- **CPU clock (`clk-histb-cpu.c`).** For the GK6323V100C OPPs at `400 / 600 / 800 / 1200 MHz`, `gk6323_cpu_axi_div()` selects `axi_div` values `5 / 5 / 4 / 2` respectively. The generic divider `1` above `1.2 GHz` is unused here because the table omits Ref802's `1400 MHz` OPP. Integer-only APLL tuning (`HISTB_APLL_TUNE_FRAC = 0`) lands `400/800 MHz` requests at `396/792 MHz` within `±10 MHz`. `histb_cpu_apll_tune()` has a `100 ms` timeout (`HISTB_APLL_TUNE_TIMEOUT_US`).
  - `gk6323_cpu_update_axi()` makes up to 10,000 attempts to obtain the AXI divider acknowledgement. During [one-shot S3 rate restoration](suspend-to-ram.md#linux-s3-resume-ordering), `hisi_histb_cpu_clk_resume()` repairs a mismatched divider at an unchanged CPU rate with `atomic=true` and `udelay(2)`, about `20 ms` of delay in total.
  - Normal rate changes, including a different-rate resume through `clk_set_rate()`, and rollback use `atomic=false` and `usleep_range(2, 5)`. These retries can exceed `20 ms`. A timeout while lowering the divider before a ramp aborts the APLL ramp and latches `rate_fault`.
- **SP805 Watchdog (`0xf8a2c000`)**: uses `goke,gk6323v100c-sp805` with `GK6323_CLK_WDT0` (`CRG[0x178]`), reset line, and `restart_load = 0x100`.
  On GK6323 a locked `WDTVALUE` read returns the last unlocked sample.
  `wdt_timeleft()` holds the watchdog spinlock while it unlocks, reads
  `WDTVALUE` and relocks. It adds the second countdown only while the raw
  interrupt is clear. Reading time left does not reload the counter.
  This quirk is selected by the GK6323 compatible alone.
