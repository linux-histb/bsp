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

* The existing OTP driver maps the original `0x24`-byte command area. The new optional second resource covers only `[0xf8ab0178,0xf8ab017c)` on GK6323V100C. A four-byte NVMEM request at `0x178` returns the direct shadow word with only bits 30–16 retained. The indirect OTP allowlist and transaction path are unchanged. Other offsets and partial reads of this word remain unsupported.
* The optional `fephy-trim` cell belongs to `ethernet-phy@2` on CM311-5 and CM311-5s. This keeps the Ethernet controller's MAC-address cell independent. Firmware with no selector link retains the legacy +5 policy for supplied packed values. When an explicitly linked cell cannot be read the driver returns that error, including deferred probe. No guessed trim values are substituted.
* FEMAC caches the immutable adjustment once and applies it to a fresh copy on each MDIO reset. The original packed value survives suspend cycles. The existing `hisi_femac_drv_resume` runs MDIO reset before `phy_init_hw`. The separate Festa driver introduced in `cf38f4bd0873` still applies its PHY-ID-specific patches and energy-detect setup. No second writer was added there.
* The supplied board trees do not supply a base `chiptrim0` value. With no bootloader handoff, the code continues to use automatic trim. The shadow word cannot replace that missing input. This is important for a later RAM test.

## Hardware chip ID

The low word comes from the existing SYSCTRL syscon at `+0xee0`. The high five bits come from PERICTRL `+0x840[20:16]`. The stock function starts at `0x3fea54` and the 802 function at `0x48424c`. Their combination is `((u64)((peri >> 16) & 31) << 32) | sys`.

The standard SoC bus keeps `soc_id` equal to `GK6323V100C` for existing consumers. The `revision` attribute now contains the complete ID as `0x` followed by ten hexadecimal digits. A missing syscon or failed read leaves the attribute absent. No value is inferred from the model. The code uses existing syscon compatibles and extents and needs no new DT binding. There is no claim that the numeric ID is a unique serial number or a decoded stepping.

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

The binding describes these as one five-resource device at `timer@f8a29000` with a 24 MHz clock. Both boards inherit `status = "disabled"`. `timer_probe` skips disabled devices before invoking the driver. The architectural timer node is unchanged. The system timers do not implement PMOC wake.

## Verification and limits

Driver tests (`logs/driver-tests.log`) use AArch64 QEMU user mode, masked synthetic register values and stubbed MDIO, NVMEM and timer accesses. Schema checks (`logs/driver-schemas.log`) cover all changed YAML files. The audit (`logs/audit.log`) validates both compiled DTBs, the disabled timer resources, PHY links, syscon extents, module build, strict checks and mailbox replay. Generic QEMU virt tests verify that the kernel boots and returns from the staged freezer and device tests. No real board was accessed, so analog link behavior, live ID values, independent clock rates and physical interrupt delivery need separate validation.

## Exhaustive Silicon Parity Audit Additions (OTP, Thermal/DDR Refresh, HPM Regulator, SP805)

### Non-Secure OTP Read Alignment & `OTP[0x4fc]` Dual Trim Map
- **Word-aligned OTP reads** (`hi3798mv310-otp.c`): the OTP controller (`0xf8ab0000`) returns 32-bit aligned words; non-word-aligned byte reads must mask the address with `offset & ~3U` and extract `(word >> ((offset & 3U) * 8)) & 0xff`. Mapped OTP range extends to `0x500` to cover `0x4fc`.
- **Dual meaning of `OTP[0x4fc]`** (verified in retail `stock` and live silicon):
  - Bits `[19:16]`: per-chip HDMI PHY IO trim -> written to `SYSCTRL 0xf800005c[11:8]`.
  - Low bytes + wafer date in `SHADOW[0x178]`: FEPHY factory trim fallback (`fephy-otp` NVMEM cell in `hisi_femac`), avoiding the 750 ms FEPHY ATE auto-trim timeout.

### Thermal Sensor, `SC_GENM13`, LPDDR4 High-Temp Refresh & HPM Regulator
- **Continuous tsensor mode**: `0xf8a23028 = 0x72` enables continuous sampling across the 4 sensor data registers (`0xf8a23030..0x3c`).
- **Live thermal band register (`SC_GENM13`, `0xf80000b4`)**: updated on temperature reads (preserving reserved `0x66031013`): `0x33333333` (`<= 30 °C` cold band), `0x00000000` (normal `> 39 °C`), `0x22222222` (`>= 115 °C` high), `0x11111111` (`>= 125 °C` critical), with callback notification to the shared PWM regulator for low-temperature voltage compensation.
- **LPDDR4 high-temperature refresh rate doubling** (`802` `android` kernel `0x4b7d78`/`0x4b7f2c`; absent in retail `stock` 4.9 binary): when `DMC0_DDR_TYPE (0xf8a38050)[3:0] == 8` (LPDDR4) and `CRG DDRPLL >= 500 MHz`, `hisi_thermal` halves `tREFI` (`DMC0 0xf8a38108[10:0]` and `DMC1 0xf8a39108[10:0]`: `129 -> 65` above `95 °C`, restored `65 -> 129` at or below `90 °C`).
- **Shared CPU/GPU HPM voltage calibration** (`hi3798mv310-regulator.c`):
  - Uses LPDDR4-aware CPU HPM curve (`SC_GENM6 0xf8000098`), mirrors OTP `0x44d` / HPM word into `SC_GENY7 (0xf8000f1c)`, enforces `GK6323_MIN_UV = 720000` (720 mV), and applies the 2-band GPU HPM curve via a `BUS_NOTIFY_BOUND_DRIVER` notifier on `lima` (`dev_pm_opp_adjust_voltage()`, avoiding AB-BA lock inversion with `clk_prepare_lock`).
- **CPU clock (`clk-histb-cpu.c`)**: uses AXI divider `1` above `1.2 GHz`, 20 ms retry-in-loop on PLL switch, and explicit S3 resume restoration via `hisi_histb_cpu_clk_resume()`.
- **SP805 Watchdog (`0xf8a2c000`)**: uses `goke,gk6323v100c-sp805` with `GK6323_CLK_WDT0` (`CRG[0x178]`), reset line, and `restart_load = 0x100`.
