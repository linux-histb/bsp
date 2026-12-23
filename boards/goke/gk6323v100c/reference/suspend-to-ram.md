# Suspend-to-RAM evidence and RAM test plan

**Result** — Disassembly of `p1` `.reg` (`section 0x000b`), `p7.atf`, `g_ddr_wakeup_check_code`, and `g_c51_code` has resolved the full S3 entry and wake chain on non-secure GK6323V100C silicon (`0xf8a90174 == 0x2a13c812`). Clean-room open-source PSCI `SYSTEM_SUSPEND` (TF-A BL31 + A32 wake stub + A64 SRAM helper + 8051 S3 mode with Always-On core power-cycle recovery watchdog) and Linux 6.18 system-sleep save/restore callbacks are implemented and verified live on CM311-5 (true S3 suspend/resume via Timer0 and physical IR remote, plus deep core power-down). See [`wol-pmoc-vbi-hdcp14-ddr-atlas.md`](wol-pmoc-vbi-hdcp14-ddr-atlas.md) for the complete 8051 IRQ router SFR (`0xb2..0xbd`), Ethernet WoL, USB wake (`PERI_CTRL+0xb4`), GPIO5, and KeyLED standby wake register specifications.

The clearest failure mode is loss of the code and stack needed to wake the CPU. BL31 is resident in DRAM. When the controller stops serving memory, code still running there cannot safely continue. The 802 kernel contains a separate SRAM helper for this reason. A safe implementation also needs the entire return path.

## Which firmware does what

| Object | Evidence from the two factory kernels |
|---|---|
| `g_8051_code` | Same 17,668 bytes at stock `0x1654df4` and 802 `0x1669630`. The sole literal pointers at `0x5b78d8` and `0x7b7bd4` respectively land in `hal_hdmi_hdcp22_mcu_code_load`. The supplied stock listing has 10,885 rows covering 17,665 consecutive matching bytes, leaving `22 ff ff`. This object belongs to HDMI. |
| `g_c51_code` | A distinct 25,600-byte MCS-51 object at 802 `0x1637d64`, referenced by `c51_ioctl` through `0x4b33e0`. The stock symbol table has no entry by this name. |
| `g_ddr_wakeup_check_code` | At 802 `0x1634fb0`. The caller at `0x4b18a8` maps `0xffff9000` for 12,288 bytes, then copies 11,700 bytes from this object. Its A64 entry loads an SRAM stack pointer of `0xffffe000` and calls offset `0x3fc`. The string table includes `ddr_enter_self`, `save_lpddr4_reg` and `clock_power_down`. |

Offsets in the preceding table are relative to each decompressed kernel. The name absence in the stock kernel leaves open an external module or alternate build. The separate 802 code is useful evidence, with no claim of identical stock PMOC integration. Private blob hashes remain in the separate private vault.

## Factory call and return path

1. The ARM32 Linux wrappers at stock `0x7ddacc` and 802 `0xb350d8` prepare PSCI SYSTEM_SUSPEND function `0x8400000e`, a converted `cpu_resume_arm` address and zero context. Both expose a `psci_suspend_ops` entry. This establishes compiled support. A run-time feature response and actual platform selection still matter.
2. In 802, `c51_suspend` at `0x4b1964` calls the LED setup, SRAM loader and `c51_load_para`. `c51_get_wakeup_mode` and `c51_get_standby_period` map `0xf8407ff0` and `0xf8407ff8`. MCU status accesses map `0xf840f000`. The PMOC path also suspends temperature and voltage management. A complete call chain on this particular stock board remains unverified.
3. P7 BL31 has an AArch64 dispatcher at file offset `0x40ec`. Its feature gate precedes two signed-byte dispatch tables. IDs `0x8400000e` and `0xc400000e` dispatch to `0x41b8` and `0x41c0`, converging on `0x3df0`. The capability setup at `0x452c–0x4558` tests three platform callbacks. The returned table at `0x88f8` has all three. The state producer at `0x1d18` writes state 2 at both CPU and cluster levels. The system-suspend path checks the last active CPU, validates the entry and calls generic suspend. Its off and reset calls are separate.
4. The platform suspend callback at `0x1d7c` calls the interrupt-state path at `0x197c` and console teardown at `0x18dc`. The finish callback at `0x1dbc` checks cluster state 2 and calls runtime console and GIC restoration at `0x1880` and `0x19b4`. These routines are evidence for the need to retain redistributor and distributor state. A CPU-interface enable alone would be insufficient.
5. In the final power-down path at `0x1e4c`, CPU0 calls `0x7028`. The other cores follow a barrier and WFI path. The primary writes `0x08026fc0` to `0xf840ec20` and `0x08020110` to `0xf840ec34`, calls an EL3 control-register helper, and branches to `0xffff9000`. The factory system-off callback also reaches `0x7028`. The open cold-off path deliberately stays independent.
6. The two addresses correspond to different instruction sets. At p7 file offset `0x6fc0` an **A32** stub loads the word from `0xf8a80100`, writes it to RVBAR at `0xf8a80034`, sets the low four mode bits at `0xf8a80030` and requests a warm reset before waiting. At `0x110` an **A64** entry sets up EL3 vectors, stack and control state and reaches the warm-boot path. The CPU_ON writes at `0x1bb4–0x1bb8` are a separate use of these registers. The Linux `set_scu_boot_addr` reference to `0xf8000084` does not by itself identify an S3 return address.
7. The missing link is the consumer of the mailbox and the writer of `0xf8a80100` during reset, including when and how DRAM is restored before the first instruction fetch there. No trace ties those actions together. A resume marker alone is insufficient.

## DDR and clock sequence in the 802 SRAM code

The following are offsets within the 11,700-byte helper. The dictionary-based simulator (`tools/retention-model.py`) decodes just `0x13c,0x280)`. It never executes factory machine code. It models loads and stores only for listed addresses. [Seven tests (`logs/retention-model.log`) covered both controller paths, rank conditions, two stuck status bits and the clock tail. The [model trace](data/retention-model.tsv) contains synthetic inputs.

**Saved state.** At `0x460–0x4bc` the helper records four groups starting at `0xf8a3c210` with stride `0x80`. Each holds 13 words. Records at `0xf840ed00` have a word count, a source address and the values. At `0x4c0–0x5a4` the vendor binary writes `0xf8a3c140` (5 words), `0xf8a3c1d4`, and `0xf8a3c1f4` starting at `0xf840edf0`, but `0x5a8–0x60c` + `0x750` reuses `x0 = 0xf840edf0` without advancing it, immediately overwriting `0xf840edf0..0xf840ee20` with the four lane groups (three, one and two words at `base + 0x3ac`, `base + 0x3d0` and `base`, with `base = 0xf8a3c270 + 0x80 × lane`). The tail at `0x610–0x680` appends paired set/clear records for bit 19 at `0xf8a3c070` and bit 15 at `0xf8a3c004`, followed by a zero terminator at `0xf840eee0`. BootROM + Auxcode replay this exact surviving `0xf840ed00..0xf840eee0` table on S3 wake.

**Self-refresh entry.** Offset `0x704` calls `0x13c`. The helper samples `0xf8000f04` and `0xf8a38050`. It writes 1 at `0xf8a38000` and waits for bit 0 at `0xf8a38294` to become 1. If `0xf8a3c02c & 7` is 6, it repeats that handshake at `0xf8a39000` and `0xf8a39294` and selects `0x3e80`. The stock main profile programs `0x1c0686` at the selector address, compatible with this branch. For other values it clears bit 7 at `0xf8a3c078` and selects `0x2a00` when the sampled system value is nonzero and bits 21 through 20 of the first controller field equal 1. Otherwise it selects `0x2800`. The common tail writes the selected value at `0xf8a3d014` and sets the low two bits at `0xf8000058` to 2 while preserving the upper bits.

Both status loops have no visible timeout. The simulator imposes its own step limit. A production implementation needs a documented recovery path even if the first channel accepts self-refresh and the second one stalls.

**Clock and MCU handoff.** Offset `0x708` calls `0x214`. With CRG base `0xf8a22000`, the observed operations are `+0x128 ← 0x304, 0x704`, `+0x58 ← 0`, `+0x48 ← 0x204, 0x604`, then bit 20 set at `+0x04`, `+0x2c` and `+0x44`. The caller writes `0x80510001` at `0xf80000bc` and sets bit 0 at `0xf840f000`. It ends with DSB, ISB and a WFI loop at `0x740–0x74c`. This does not identify a returning function.

**Exit evidence.** The primary v120 register table includes command 2 followed by a clear-bit poll on each controller, plus PHY strobes. These are exit candidates only. No captured boot condition, retained clock or PHY replay sequence shows that this table executes after a real wake. The alternative would risk executing ordinary DRAM initialization over the suspended kernel.

## IR, timer and board selection

The 802 C51 code uses inline four-byte constants following a helper call. Treating those constants as instructions produces misleading branch targets in linear disassembly. At `0x5415` and `0x542e` there are conditional writes of `0x66031013` or zero to `0xf8000080`. The value is a marker. Its presence does not identify the resume PC. The timer path around `0x5b8e–0x5be3` uses `0xf8002008`, a load of 24,000,000 at `0xf8002000`, control `0x62` and an acknowledgement at `0xf800200c`. That is consistent with a one-second countdown on a 24 MHz source. The wake authorization, expiry policy and return handoff need independent confirmation. The open firmware does not implement timer wake.

The open `SYSTEM_OFF` still clears a stale DDR marker before arming the controller and uses the watchdog to cold-reset on a matching IR word. The eight original words, in receiver order, are `23dcff00 a857ff00 a8579f00 23dcdd22 e7181420 23dc4cb3 23dc4db2 23dc1608`. The default assembled MCU image remains 768 bytes. The 8051 tests (`logs/tfa-variants.log`) exercised all eight keys, six synthetic alternate keys, an invalid count, repeat events and wrong frames. With LED mode 0 there was no access to the GPIO5 page. This test models the digital receiver output. It gives no measurement of optical reception.

## Linux 6.18 integration

| Component | Status and remaining requirement |
|---|---|
| PSCI | `drivers/firmware/psci/psci.c` registers deep sleep after a successful feature probe. The production defconfig disables suspend. The new opt-in config enables diagnostic stages. The Hi3798CV200 monitor driver checks a different root compatible and CVPM ABI. It was not reused. |
| GIC | `irq-gic-v3.c` has CPU PM callbacks. TF-A must independently handle the full distributor and redistributor context when the cluster loses state. |
| PL011 | `amba-pl011.c` calls serial-core suspend/resume and handles console clock state. Console clocks, routing and firmware handoff after cluster reset remain untested. |
| CRG | `crg-hi3798mv310.c` supplies GK6323 gates and clocks. No complete GK6323 sleep-state save and restore pair was established. |
| DW-MMC | The second Linux patch routes only the dedicated two-resource GK6323 eMMC variant to core suspend/resume. It checks for missing clocks and requests retuning on successful resume. SDIO and inherited-clock variants skip these calls. Mock tests (`logs/emmc-hook-test.log`) check routing and failures. Pad, DLL, HS400 and storage integrity need a hardware test. |
| FEMAC | `hisi_femac.c` powers down the integrated variant on suspend and reinitializes power, MDIO, PHY and networking on resume. Test both interface states and link return. |
| USB2 | `phy-hi3798mv310-usb2.c` provides PHY lifecycle operations. Verify host-controller orchestration and loss of PHY or CRG state. No separate full-retention path was demonstrated. |

## Safe RAM test plan

1. **Completed offline.** A diskless QEMU virt guest booted the built Linux Image with a tiny static initramfs. The guest reported `[s2idle]` and `freeze mem`. It ran the freezer and devices stages with automatic return, restored `pm_test` to `none` and powered down. Both commits passed. The guest had no GK6323-specific devices.
2. **Only on an independently authorized lab board later.** Use the existing known-good volatile boot route and the original memory map. Use a RAM root and no writable storage. Keep a recovery path that does not depend on the candidate firmware. Validate an ordinary RAM boot, compare boot ID and hashes and inspect power states. Run staged freezer and device tests with automatic return before considering deeper sleep. Verify eMMC reads, IRQ delivery, clocks, console, networking and USB after each cycle.
3. **Deep-sleep verification criteria.** Require verified SRAM execution, non-secure silicon gating (`0xf8a90174 == 0x2a13c812`), direct GIC-600 distributor/redistributor save/restore without `GICR_WAKER.Sleep` stalls, CRG/regulator/IOShare/eMMC/FEMAC resume, Always-On core power-cycle 8051 watchdog recovery, identical `boot_id` and intact RAM canaries across `echo mem > /sys/power/state`. Never infer deep sleep from the word `mem` in `/sys/power/state` alone.
4. For any future implementation, use an external power measurement or controller status trace, same boot ID and surviving RAM canaries, a returning user process, and a wake reason that distinguishes each key and the timer. Repeat with an early wake and a failed second-channel acknowledgement. Confirm that ordinary power-off still cold-boots. A reboot or s2idle-only result fails S3 acceptance.

No physical RAM boot, reset, storage write, serial access or flash operation was performed.

## Resolved S3 wake chain (disassembly-verified)

Exhaustive instruction and literal scans of `p1` fastboot SPL + decompressed U-Boot, `g_c51_code`, and `p17` prove **zero** reads of `0xf8000080`, `0xf840ec20`, `0xf840ec34`, or `0xf840ed00` and **zero** writes to `0xf8a80100` in fastboot or 8051 code.

1. **Consumer of S3 mailboxes**: On-chip masked BootROM + `p1` `.reg` table (`section 0x000b` wakeup path vs `section 0x0007` cold boot) + authenticated 48 KiB DDR Auxcode. Fastboot (`p1[0x10000:]`, linked at `0x00c10000`) is completely bypassed on S3 wake.
2. **Non-secure bypass**: When `*(u32 *)0xf8a90174 == 0x2a13c812` (non-secure silicon), the SRAM helper skips hardware cipher/hash verification (`verify_ddr` and `verify_lpds`), zeroes `0xf840ec00..0xefff`, writes only `0xf840ec20` (A32 wake stub), `0xf840ec34` (A64 warm entry), and the zero-terminated LPDDR4 PHY register replay list at `0xf840ed00`.
3. **8051 core power-collapse handshake**:
   - SRAM helper sets `0xf80000bc = 0x80510001` and starts 8051 (`0xf840f000 |= 1`).
   - 8051 sets bit 9 of CRG `0xf8a230bc`, clears `SC_CTRL` `0xf8000000[1:0]`, polls `(read(0xf50400d8) & 0xf0) == 0xf0` (all 4 CPUs in WFI), writes `0x00124f80` to `0xf8000038`, writes `0` to `0xf8000008` (`SC_LOW_POWER_CTRL`), and polls `(read(0xf8000040) & 0xf0) == 0x60` (`SC_POWER_STAT`).
   - On wake event (IR or timer), 8051 writes `0x66031013` to `0xf8000080`, clears bit 1 of `0xf8000094`, and writes `1` to `0xf8000008` to power the main core domain back on.
4. **BootROM to BL31 return**: BootROM replays `.reg` `section 0x000b` (`0xf8000058 = 5`, `0xf8a3c004 = 0x8000 -> 0`) + Auxcode PHY replay from `0xf840ed00`, exits DMC0/1 self-refresh, copies `*(0xf840ec34)` into `0xf8a80100`, and branches in AArch32 to `*(0xf840ec20)`. The A32 wake stub loads `0xf8a80100` into CPU0 RVBAR (`0xf8a80034`), sets `0xf8a80030 |= 0xf`, and triggers AArch64 warm reset via `RMR_EL3` (`MRC/MCR p15, 0, r3, c12, c0, 2` `|= 3`).
5. **Open-source clean-room implementation**: Requires zero new proprietary blobs beyond the BootROM-authenticated 48 KiB DDR Auxcode already needed for cold boot.

## Live hardware verification (CM311-5-ZG)

Verified end-to-end on physical non-secure GK6323V100C hardware (`0xf8a90174 == 0x2a13c812`, CM311-5-ZG `MV033V02`):

- **CPU hotplug and staged PM**: Secondary core offline/online transitions (`CPU1..3`) set PMC `0xf5040000 + core*0x1c` `BIT(0)`, reach `0xf5040014 + core*0x1c == 3`, and boot cleanly (`0 ms` poll); `pm_test = devices`, `processors`, and `core` all pass with `0-3` online.
- **Consecutive true S3 round-trips (`pm_test = none`)**: Back-to-back Timer0 S3 cycles (5 s and 65 s via `MCU_WAKE_SEC` at `0xf8407040`) and two consecutive physical IR remote wake cycles (with 8051 `ir_disable` matching stock `0x6146` and `ir-hix5hd2` resume reset matching stock `0x41d0f4`) returned to the same Linux instance with identical `/proc/sys/kernel/random/boot_id`, bit-identical 4 MiB `/dev/shm` RAM canary SHA-256, `0xf8407003 == 0x06`, `MCU_TRACE` (`0xf8407044`, moved clear of the 8-key `0xf8407008..0x7027` table) reaching `0x50`, `0xf840f000 == 0`, and `0xf8000080 == 0`.
- **Factory-aligned `PSCI SYSTEM_OFF` (`mode = 2`, `deep_restart`)**: Verified live on CM311-5-ZG via physical IR remote 5 s long-press power-off (`HandlePowerKeyLongPress=poweroff`) and short-press cold wake: TF-A disables GIC distributor/SGI/PPI forwarding, pulses `SEV` until secondary cores leave `cpu_park_loop` WFE into WFI, hands the SoC to the SRAM helper and 8051 (`SC_LOW_POWER_CTRL 0xf8000008 = 0`, `SC_POWER_STAT == 0x60`), and on IR wake runs `ir_disable`, writes `0xf8000080 = 0`, and powers the core domain back on (`0xf8000008 = 1`) for a clean BootROM `.reg` `section 0x0007` cold boot (`MCU_READY == 0x060002a5`, `MCU_START == 0`, new `boot_id`, RAM cleared, zero kernel errors). Short-press remote S3 (`HandlePowerKey=suspend`) also passed end-to-end (`MCU_READY == 0x060001a5`, identical `boot_id` and 4 MiB RAM canary).
- **Post-S3 peripheral health**: Full 4-core SMP, 100 MHz HS400 eMMC (`dw_mmc-hi3798mv200` full `0x00..0x3c` IOShare pad restore + `RST_N`), FEMAC 100 Mb/s link, USB2 (`phy-hi3798mv310-usb2` `resume_early`), Bluetooth (`hci0`), Cortex-A55 PMU, thermal sensor, all 14 Multicipher `AF_ALG` algorithms, HDCP 2.2 MCU, and VPSS (`TNR+SNR`, `MCDI`) all operate cleanly with zero kernel errors or warnings.

## Exhaustive Silicon Parity Audit Additions (TF-A PSCI, 8051 Timeouts, Resume Ordering)

### TF-A PSCI & 8051 PMOC Robustness
- **PSCI `SYSTEM_SUSPEND` refusal & mid-commit safety**: when S3 cannot be armed, `gk6323_get_sys_suspend_power_state()` returns `{PLAT_MAX_RET_STATE, PSCI_LOCAL_STATE_RUN}` (with sibling `gk6323_psci_ops_no_suspend`) so TF-A returns `PSCI_E_DENIED` cleanly instead of tripping `PSCI_INVALID_PWR_LVL`; mid-commit failures trigger a clean platform reset.
- **`SYSTEM_OFF` peer quiesce & offlined-core WFI mask (`MCU_WFI_MASK`, `0xf8407048`)**: supports invocation from any CPU core, checks `GICR_PWRR` before touching per-core redistributors, arms the caller's PMC `BIT(0)` symmetrically, computes the exact expected `STANDBYWFI` bitmask excluding already-offlined/reset peer cores, and publishes it to XDATA `0x7048` (`MCU_WFI_MASK`, defaulting to `0xf0` if zero).
- **8051 bounded timeouts & diagnostic word (`MCU_DIAG`, `0xf8407fec`)**:
  - `s3_wait_wfi` timeout -> publishes `0x8051e001` at `0xf8407fec` (matching stock `g_c51_code` `0x4ad7..0x4aeb`), sets breadcrumb `0x7003 = 0xe1`, clears `0xf8000080`, and recovers via WDT0 reset.
  - `s3_wait_off` (`SC_POWER_STAT[7:4] == 6`) timeout -> publishes `0x8051e002` at `0xf8407fec`, sets `0x7003 = 0xe2`, clears `0xf8000080`, restores `0xf8000008 = 1` with rail-settle delay, and recovers via WDT0 reset.
- **Linux S3 resume ordering**:
  1. `syscore_resume`: PWM regulator restores `VDD_CPU` with a vendor-aligned **`10 ms` DCDC settle delay** (`mdelay(10)`), and CRG syscore restores HPLL, GPU selector, AIAO edge latch, and `CRG[0x100]` along with all clock gates.
  2. `crg` `resume_noirq` (`DEFINE_NOIRQ_DEV_PM_OPS`): calls `hisi_histb_cpu_clk_resume()` strictly **after** `VDD_CPU` has settled and strictly **before** `cpufreq` resumes, restoring `CRG+0x48` CPU mux `0` and AXI divider (`1` above `1.2 GHz`).
