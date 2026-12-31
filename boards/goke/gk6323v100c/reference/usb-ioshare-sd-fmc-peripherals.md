# GK6323V100C peripheral register reference

For CM311-5 and the 802 reference firmware. Addresses are physical byte addresses. Offsets under function names are file offsets in the decompressed ARM32 kernels. An SPI number here is the GIC device-tree index before the architectural offset of 32. Numeric clock selectors, pad encodings and FIFO depths are kept distinct from electrical specifications.

## Evidence and confidence

The stock kernel has 69,341 decoded kallsyms entries and the 802 kernel has 114,930. Their relative bases are `0xa0008000` and `0xc0008000`. Subtracting these bases maps a kernel virtual symbol address back into its source file. Stock kallsyms offsets, names and tokens start at `0x9a60a0`, `0x9e9c40` and `0xaba760`. The corresponding 802 offsets are `0x101ae40`, `0x108b230` and `0x11de520`.

- **Observed** means a DTS resource, code path or data word is present in the named input.
- **Derived** describes a conclusion from those observations. A board still needs to prove the electrical behavior.
- **Unknown** marks fields, connector mappings or functions that these binaries do not identify. In particular, the active mux settings cannot give a complete truth table for alternate functions.

| Block | Window | SPI | Evidence |
|---|---|---:|---|
| SYSCTRL | `0xf8000000` | | AON registers, stock `drv_sys_reg_init` |
| PERI | `0xf8a20000` | | USB role, SDIO present, SD0 supply |
| IOShare | `0xf8a21000` + `0x10c` | | Both system drivers map 268 bytes |
| CRG | `0xf8a22000` | | Clock and reset service, stock DT window `0x400` |
| OHCI / EHCI | `0xf9880000` / `0xf9890000`, each `0x10000` | 67 / 66 | Factory DTS and OTG match |
| DWC2 | `0xf98c0000` + `0x40000` | 68 | Both DTS files, 802 probe |
| SD0 / eMMC / SDIO1 | `0xf9820000` / `0xf9830000` / `0xf9c40000`, each `0x1000` | 34 / 35 / 86 | Both DTS files |
| FMC100 | `0xf9950000` + `0x100`, `0xfe200000` + `0x2176` | 54 | Both DTS files and stock probe |
| CT1642 KeyLED | `0xf8003000` + `0x1000` | 48 | 802 `keyled_init_ct1642` |
| SCI0 / SCI1 | Unknown | 36 / 37 | Virtual IRQ table in both DTS files |

## USB data mux and DWC2

The ports on the generic EHCI and OHCI controllers share one PHY power domain with the gadget. The stock `gkotg_probe` at `0x405070` reads OHCI, EHCI and PERI resources in that order. `set_usbhost_connect` at `0x404ed8` tests the controller base and accepts only zero-based port 0. EHCI at `0x6e6bf4` and OHCI at `0x6e9a58` and `0x6edcdc` supply the port index and connection bit. The two host flags are ORed. `set_usbdev_connect` at `0x404f44` accepts gadget 0. The 802 gadget interrupt path calls it at `0xa87f7c` and `0xa87f98`.

`usbotg_thread` at `0x404fe4` waits 3 seconds, then examines PERI `+0x12c` bit 28. In the set state the thread checks gadget activity after 1,000 ms and clears the bit if idle. In the clear state it checks host activity after 1,500 ms and sets the bit if idle. Thus **0 routes host port index 0, 1 routes DWC2**. The stock disconnect path at `0x7007f8` clears this bit as well. Neither DTS gives a J12/J13 label for this pair.

The unified driver uses the Linux USB role switch on the PHY (`phy-hi3798mv310-usb2.c`). A device request changes only bit 28; host and none return to the host. Board initialization requests host and installs periodic automatic role-polling (`gk6323_usb2_auto_role_work` with factory-matched `3000/1500/1000 ms` dwell via `automatic_role` and `role_activity` sysfs attributes, fed by `hub.c` host port 1 and DWC2 `GK6323_ACTIVITY_GADGET` lifecycle hooks), defaulting to manual (`automatic_role=0`) at boot and opt-in at runtime. The switch cannot control VBUS. The DWC2 node itself is peripheral-only because the separate host controllers provide host mode.

### Selecting remote wake ports

The PHY starts each system sleep transition with an empty bitmap.
After a USB device suspends with remote wake enabled, the USB core
reports its root port to the shared PHY. A device behind a hub uses
the port of the hub attached to the controller. EHCI and OHCI can
report concurrently. During `suspend_late` the PHY intersects this
bitmap with `goke,usb-wakeup-mask` and removes bit 0 in device mode.
The PHY wake switch must also be enabled. When the result is empty,
PMOC USB wake stays off and the normal power-down sequence applies.

An unoccupied port can assert the shared wake line immediately.
Record an undisturbed timer control, then a separately timed external
event with matching UART and RTC results. A zero-second USB resume
alone cannot identify the trigger.

### Shared power sequence

Stock `gkclk_enable_usb2` at `0x3ff078` uses a shared counter. The pre-existing Linux PHY implements this sequence and the gadget now joins its reference count. Only first-user startup and last-user shutdown touch the common controls.

| Register | Mask | Startup operation |
|---|---:|---|
| CRG `+0xb8` | `0x3f000` | Assert controller resets, later release after gates are on |
| CRG `+0xbc` | `0x750` | Assert port resets and both POR bits |
| PERI `+0x12c` | `0x201` | Clear interface-width and increment settings |
| CRG `+0xbc` | `0x5` | Enable references |
| CRG `+0xbc` | `0x18000` | Clear both test resets |
| CRG `+0xbc` | `0x50` | Release POR, then program the analog windows |
| CRG `+0xbc` | `0x700` | Release the three ports |
| CRG `+0xb8` | `0xff` | Enable shared gates, then clear `0x3f000` |

The existing Linux delays in sequence are 400-500, 400-500, 200-300, 600-700, 200-300 and 1000-1200 microseconds through POR release. Port release then waits 4000-4200 microseconds. Gate enable and controller reset release each wait 400-500 microseconds.

Each of `0xf9865000`, `0xf9866000` and `0xf9960000` receives the same masked changes. Set `+0x14[1:0]` to 3. Set `+0x00[3:0]` to 11, `+0x08[18:16]` to 6, `+0x00[11:8]` to 4 and `+0x10[6:4]` to 5. Set `+0x00[5]` and `+0x08[21:20]`. Stock disable at `0x3fefdc` clears only `0x79` at CRG `+0xb8` and sets `0x750` at `+0xbc`. These aggregate masks do not establish a safe independent device-only reset.

In `phy-hi3798mv310-usb2.c` the PHY mutex serializes power and role
changes. `role_lock` protects activity and disconnect reports from IRQ
context and schedules automatic role sampling. `suspend_late` defers
clock gating until the host controllers have suspended. `resume_early`
clears USB wake, restores power if needed and reapplies the saved role.
A failed role write unwinds a newly powered PHY. Even on an error the
driver discards pre-suspend samples and activity, restores the role mode
and reschedules detection if automatic mode is active.

### Synthesized controller parameters

The 802 `gk_udc_probe` at `0xa72300` gets IRQ 0 and resource 0. It checks `GSNPSID` at `+0x40` with mask `0xfffff000` against `0x4f542000` or `0x4f543000`. The code at `0xa72480..0xa724c4` sets OTG capability 2, DMA 1, descriptor DMA 0 and UTMI width 8. Capability 2 disables HNP and SRP. The chosen transfer mode is buffer DMA when hardware supports it. The descriptor enable software value does not prove the silicon lacks descriptor DMA.

| Parameter | 802 request | How the actual limit is determined |
|---|---:|---|
| Total FIFO | 8192 words | `GHWCFG3` at `+0x4c[31:16]` |
| Device receive | 1064 words | Upper limit from `GRXFSIZ` at `+0x24` |
| Device nonperiodic transmit | 1024 words | `GNPTXFSIZ` at `+0x28[31:16]` |
| Each periodic or dedicated IN FIFO | 256 words | `+0x104 + 4*(n-1)`, depth in high half for FIFO n starting at 1 |
| Transfer / packets | 65535 bytes / 511 | Hardware counter widths in `GHWCFG3` |
| Device endpoints / host channels | 6 / 12 requested | Actual counts from hardware configuration, host path unused |
| Descriptor capability | Unknown on this unit | `GHWCFG4` at `+0x50`, bit 30 |

These requests come from `dwc_otg_cil_init` at `0xa7b878..0xa7b998`. The setters at `0xa794ec`, `0xa795e4`, `0xa796ec` and `0xa7a8a0` bound the values using hardware. The two later override lists at 802 file offsets `0xfe4874` and `0xfe48ec` each have fourteen examined `0xffffffff` entries. The Linux callback uses the lesser of the hardware depth and the corresponding factory request. No live reset-register capture was supplied.

## IOShare and always-on pads

Stock `drv_sys_reg_init` at `0x40ba08` and 802 at `0x492210` map `0x10c` bytes starting at `0xf8a21000`. The table below covers every aligned word of this region, including words for which there is no boot entry. Both fastboot images contain identical copies of their own active table inside an LZMA payload starting at `0x11f30`. The extracted sizes are 882,096 bytes for stock and 879,712 bytes for 802.

Three big-endian table sections contain base `f8 a2 10 00`, a byte length and five-byte records consisting of an offset, two control bytes and a two-byte value. Section A at `0x10cc` holds 17 entries, B at `0x112c` holds 12 and C at `0x1174` holds 41. A and B overlap. Preserve them as separate configurations. A cell below gives the recorded control pair and raw value together. Blank entries are absent. A and B are identical across both images. The last word record at `0x1246` uses a different compact encoding for base `0xf8a21100`.

| Offset | A | B | C stock | C 802 | Supported interpretation |
|---:|---|---|---|---|---|
| 0x000 | 400c / 1131 |  |  |  |  |
| 0x004 | 400c / 1131 |  |  |  |  |
| 0x008 | 4008 / 01e1 |  |  |  |  |
| 0x00c | 400d / 01f1 |  |  |  |  |
| 0x010 | 4008 / 01e1 | 4008 / 01e2 |  |  | eMMC timing group |
| 0x014 | 4008 / 01e1 | 4008 / 01e2 |  |  | eMMC timing group |
| 0x018 | 4008 / 01e1 | 4008 / 01e2 |  |  | eMMC timing group |
| 0x01c | 4008 / 01e1 | 4008 / 01e2 |  |  | eMMC timing group |
| 0x020 | 4008 / 01e1 | 4008 / 01e2 |  |  | eMMC timing group |
| 0x024 | 4008 / 01e1 | 4008 / 01e2 |  |  | eMMC timing group |
| 0x028 | 4008 / 01e1 | 4008 / 01e2 |  |  | eMMC timing group |
| 0x02c | 4008 / 01e1 | 4008 / 01e2 |  |  | eMMC timing group |
| 0x030 | 4008 / 01e1 | 400d / 01d2 |  |  | eMMC clock |
| 0x034 | 4008 / 0131 |  |  |  |  |
| 0x038 | 4008 / 01f1 | 4008 / 01e2 |  |  | eMMC timing group |
| 0x03c | 4008 / 01f1 | 4008 / 01f2 |  |  |  |
| 0x040 | 4008 / 01e1 | 400d / 21f2 |  |  |  |
| 0x044 |  |  | 4008 / 0130 | 4008 / 0130 |  |
| 0x048 |  |  | 4008 / 0130 | 4008 / 0130 |  |
| 0x04c |  |  | 4008 / 0130 | 4008 / 0130 |  |
| 0x050 |  |  | 4008 / 0130 | 4008 / 0130 |  |
| 0x054 |  |  | 4008 / 0130 | 4008 / 0130 |  |
| 0x058 |  |  | 4008 / 0130 | 4008 / 0130 |  |
| 0x05c |  |  | 4008 / 0130 | 4008 / 0130 | I2C2 pair, 802 override |
| 0x060 |  |  | 400d / 3020 | 400d / 3024 | I2C2 pair, 802 override |
| 0x064 |  |  | 400d / 3025 | 400d / 3025 |  |
| 0x068 |  |  | 400d / 3025 | 400d / 3025 |  |
| 0x06c |  |  | 400d / 3025 | 400d / 3025 |  |
| 0x070 |  |  | 400d / 3025 | 400d / 3025 |  |
| 0x074 |  |  | 4008 / 0130 | 4008 / 0130 |  |
| 0x078 |  |  | 4008 / 0130 | 4008 / 0130 |  |
| 0x07c |  |  | 4008 / 0130 | 4008 / 0130 |  |
| 0x080 |  |  | 4008 / 0130 | 4008 / 0130 |  |
| 0x084 |  |  | 4008 / 0130 | 4008 / 0130 |  |
| 0x088 |  |  | 4008 / 0130 | 4008 / 0130 |  |
| 0x08c |  |  | 4008 / 0130 | 4008 / 0130 |  |
| 0x090 |  |  | 4008 / 0171 | 4008 / 0171 | SDIO1 D1 |
| 0x094 |  |  | 4008 / 0171 | 4008 / 0171 | SDIO1 D0 |
| 0x098 |  |  | 4008 / 01d1 | 4008 / 01d1 | SDIO1 CLK |
| 0x09c |  |  | 4008 / 0171 | 4008 / 0171 | SDIO1 CMD |
| 0x0a0 |  |  | 4008 / 0171 | 4008 / 0171 | SDIO1 D3 |
| 0x0a4 |  |  | 4008 / 0171 | 4008 / 0171 | SDIO1 D2 |
| 0x0a8 |  |  | 4008 / 0132 | 4008 / 0132 |  |
| 0x0ac |  |  | 4008 / 0131 | 4008 / 0131 |  |
| 0x0b0 |  |  | 4008 / 0132 | 4008 / 0132 |  |
| 0x0b4 |  |  |  |  |  |
| 0x0b8 |  |  |  |  |  |
| 0x0bc |  |  |  |  |  |
| 0x0c0 |  |  |  |  |  |
| 0x0c4 |  |  | 4008 / 0173 | 4008 / 0170 | SD0 D1 |
| 0x0c8 |  |  | 4008 / 0173 | 4008 / 0170 | SD0 D0 |
| 0x0cc |  |  | 4008 / 01d3 | 4008 / 01f0 | SD0 CLK |
| 0x0d0 |  |  | 4008 / 0173 | 4008 / 0170 | SD0 CMD |
| 0x0d4 |  |  | 4008 / 0173 | 4008 / 0170 | SD0 D3 |
| 0x0d8 |  |  | 4008 / 0173 | 4008 / 0170 | SD0 D2 |
| 0x0dc |  |  | 4008 / 0130 | 4008 / 0130 |  |
| 0x0e0 |  |  | 4008 / 0130 | 4008 / 0130 |  |
| 0x0e4 |  |  | 4008 / 0133 | 4008 / 0130 | SD0 LDO mux qualification |
| 0x0e8 |  |  | 4008 / 0170 | 4008 / 0170 |  |
| 0x0ec |  |  |  |  |  |
| 0x0f0 |  |  |  |  |  |
| 0x0f4 |  |  | 4008 / 0170 | 4008 / 0170 |  |
| 0x0f8 |  |  | 4008 / 0173 | 4008 / 0174 |  |
| 0x0fc |  |  | 4008 / 0173 | 4008 / 0170 |  |
| 0x100 |  |  |  |  |  |
| 0x104 |  |  |  |  | Separate short record 04 00 00 |
| 0x108 |  |  |  |  |  |

### What can safely be selected

The pad owner at `0xf8a21040` uses `pinctrl-single`. Its `0xcc` bytes end at `0xf8a2110b`. Relative offsets are computed in `include/dt-bindings/pinctrl/goke-gk6323v100c.h`. Neither probing this provider nor defining a state writes the pads. The first `0x40` bytes stay with the existing eMMC driver. The two overlap tables are especially important here because `gkfmc100_set_sync_timing` at `0x6bc35c` also changes those pads on parallel NAND systems.

- The observed mode values occupy the low three bits, including code 5. The SD0 data path uses mode 3 and SDIO1 uses mode 1. The SD controller explicitly tests the low two bits of pad `0xe4` for value 3 before accessing its LDO.
- Stock `gkmciv300_set_ios` masks `0x1f0` when changing a complete pad timing word. Some paths mask `0xf0` and separately set bit 8. These are raw timing codes. No evidence assigns a calibrated mA value to a code or establishes the polarity of a Schmitt-enable bit.
- The 802 decompressed fastboot code at `0x18c74..0x18d1c` writes `0x2121` at `+0x60` and `0x1121` at `+0x5c`, then toggles CRG `+0x6c[13:12]` and programs `0xf8b12000`. This identifies the I2C2 pair. The upper bits differ and their electrical names are unresolved. The pinctrl mask `0x31f7` includes only these extra two bits, the timing field and the low mux code. The captured SD words have bits 13 and 12 clear.
- Stock and 802 differ at ten C offsets, including the SD0 group. The 802 table selects mode zero there. An optional SD0 board must supply the correct pin routing and enable the SD0 I/O regulator. CM311-5 leaves SD0 disabled.
- The binaries do not identify every alternative of the remaining pads, nor the complete GPIO-to-pad routing. There are no speculative mux states for the working console, UART2, Ethernet, IR, other UARTs, SPI0, SCI or I2C0/1. In particular, GPIO bank numbers cannot substitute for an IOShare function table.

### Always-on table

The section at `0x1254` has a big-endian `0xf8000000` base and length `0x30`. The raw records, in both images, are listed in order. The first byte in each group is an offset within SYSCTRL.

```text
5c 10 01   5c 12 01   44 02 00   44 03 01   44 05 01
44 07 00   44 08 00   44 09 00   44 2a 00 01
5c 25 00 01   5c 0f 00   5c 0e 00   5c 0d 00   5c 0c 00   5c 26 01 03
```

The compact format is consistent with single-bit writes to `0x44` and `0x5c` plus a two-bit field at `0x5c[7:6]`. It gives no unambiguous pad names. The following GPIO5 section starts at `0x1290`. The two load images differ in GPIO programming. The kernel leaves these SYSCTRL registers with their existing owners instead of claiming a second MMIO range over SYSCTRL. GPIO5 stays at `0xf8004000` and IR at `0xf8001000`.

## SD0, SDIO1 and eMMC

The clock tables are visible at stock file offsets `0x950b30` for SD0 and `0x950b88` for SDIO1. Stock `gkclk_set_rate_gk6323v100c` at `0x3feb10` branches on 156, 160 and 652 decimal. These are the byte offsets `0x9c`, `0xa0` and `0x28c`. Its SD paths mask `0x300` while the eMMC path masks `0x700`. The software preserves bit 19 when changing the selector.

| CRG port | Bit 19 | Selector 0 | Selector 1 | Selector 2 | Selector 3 | Sample DLL |
|---|---:|---:|---:|---:|---:|---|
| SD0 `+0x9c` | 0 | 100 MHz | 50 MHz | 150 MHz | 25 MHz | `+0x3a4` |
| SD0 `+0x9c` | 1 | 50 MHz | 25 MHz | 75 MHz | 12.5 MHz | `+0x3a4` |
| SDIO1 `+0x28c` | 0 | 100 MHz | 50 MHz | 150 MHz | 200 MHz | `+0x3ac` |
| SDIO1 `+0x28c` | 1 | 50 MHz | 25 MHz | 75 MHz | 100 MHz | `+0x3ac` |

Clock bit 0 gates BIU and bit 1 gates CIU (both `GK6323_CLK_EMMC_BIU` at `0xa0[0]` and `GK6323_CLK_EMMC_CIU` at `0xa0[1]` are gated in `crg-hi3798mv310.c`). Reset is bit 4. Bits 9 to 8 select the rate (`[10:8]` on eMMC `CRG+0xa0`), bits 14 to 12 the sample angle and bits 18 to 16 the drive angle. One tap is 45 degrees at the normal SDR interpretation. The factory clock table at `0x1634ec0` contains 60-byte records, SD mask `0x77703`, startup value `0x32103` and reset `0x10`. The phase write at `0x3fedd8` masks `0x77000`. Note that GK6323 has **no** separate `DRV_DLL` register: eMMC uses `CRG+0xa0` for clock/drive/sample phases, `CRG+0x39c` (`EMMC_SAP_DLL_CTRL`) for sample DLL control, and `CRG+0x3a0` (`EMMC_SAP_DLL_STATUS`: `BIT(8)` `SAP_DLL_LOCKED`, `[7:0]` master delay line taps). **Tuning and hardware reset parity vs factory `stock`**: disassembly of `stock` `gkmciv300_execute_tuning` (`0xa07e47dc`) shows that for eMMC (`f9830000.gkmciv200.MMC`) factory `stock` likewise directly restores bootloader-calibrated `(g_emmc_boot_tuning_phase, g_emmc_boot_dll_element)` without sending `CMD21` (running the 3-stage `mix -> edge -> dll` dynamic sweep only on `SD0`/`SDIO1`, whereas the unwired CM311-5 SD path `dw_mci_hi3798mv200_execute_tuning_mix_mode()` performs only an 8-phase coarse sweep without enabling `SDMMC_TUNING_CTRL(+0x118) BIT(0)` hardware edge detection or fine `SAP_DLL` element stepping); unified `gk6323_execute_tuning()` in `dw_mmc-hi3798mv200.c` inherits U-Boot's `(boot_phase, boot_element)` tap at probe and additionally validates it 3× with `CMD21` (cleanly falling back to 50 MHz High-Speed SDR if U-Boot did not hand off HS400 or if drift invalidates the inherited tap), and enables `cap-mmc-hw-reset` / `MMC_CAP_HW_RESET` with `gk6323_emmc_hw_reset()` (matching factory `gkmciv300_hw_reset @ 0xa07e1670`: `20 µs` low pulse + `300..1000 µs` settle) for runtime, kexec, and S3-drift `RST_N` recovery. On warm shutdown/halt/reboot (`SYSTEM_RESTART`, `SYSTEM_POWER_OFF`, `SYSTEM_HALT`), after MMC core `mmc_shutdown()` flushes cache and issues `EXT_CSD_POWER_OFF_LONG`, `gk6323_emmc_shutdown()` in `dw_mmc-hi3798mv200.c` asserts `EMMC_HARDWARE_RESET` (`0xf9830078[0]` `RST_N = 0`, when `EXT_CSD[162] == 1`) so the on-board eMMC wakes cleanly into BootROM 1-bit SDR mode across both warm reboot and PMOC standby WDT0 wake.

The SD timing decoder is at `0x7dab68..0x7dac90`. Pad words are relative to IOShare. The following clock and data values exclude the low function number, which is ORed in. SDIO1 shares its high-speed pads for SDR12. CLR and SET operations on bit 8 depend on timing and whether the pad is the clock.

| Mode | Sample | SD0 drive | SDIO1 drive | SD0 clock / data | SDIO1 clock / data |
|---|---:|---:|---:|---|---|
| Legacy | 0 | 90 | 90 | `1d0 / 170` | `1d0 / 160` |
| SD HS | 315 | 90 | 90 | `1d0 / 170` | `1d0 / 160` |
| SDR12 | 180 | 90 | 90 | `1d0 / 160` | `1d0 / 160` |
| SDR25 | 0 | 90 | 90 | `1d0 / 160` | `1d0 / 160` |
| SDR50 | 90 | 45 | 90 | `040 / 160` | `040 / 150` |
| SDR104 | 225 | 45 | 90 | `030 / 060` | `0a0 / 030` |
| DDR50 | 135 | 45 | 90 | `190 / 160` | `190 / 150` |

Source data are the six 56-byte tables from `0x1671ae0` for SD0 and five from `0x1671c30` for SDIO1. Each holds six offset/value pairs and a `0xff` sentinel. The driver uses DLL `[3:2]=1` for DDR50, zero for SDR. The unwired SD tuning path (`dw_mci_hi3798mv200_enable_tuning`) clears DLL bit 16 during its 8-phase coarse sweep and sets it again when done (it does not toggle `SDMMC_TUNING_CTRL(+0x118) BIT(0)` hardware edge-detect enable or run fine `SAP_DLL` element refinement as in stock `gkmciv300_edge_tuning_enable` / `gkmciv300_tuning_mix_mode`). Stock SDIO1 writes occur at `0x7d82d8` and `0x7d8550`. The two SD ports use a separate match from eMMC. They have a 50 MHz default ceiling and do not advertise untested high-speed board wiring.

For initialization the controller divides the parent by `2 * CLKDIV` with a zero divider bypassing division. The clock framework selects the best available source no faster than the target, or the minimum source when all are faster. The driver checks the eight-bit divider range before programming the parent. At 100 kHz the worst selected source is 50 MHz, giving 250. At 400 kHz the same source gives 63 and approximately 396.8 kHz. Keeping a 200 MHz source for 100 kHz would need 1000. No global DW MMC divider behavior was changed.

### Card presence, reset and supply

- SD0 uses the DW card-detect path. Stock `gkmciv300_card_detect` at `0x7dbe3c` inverts controller `+0x50[0]`. This differs from the writable SDIO1 presence signal.
- Stock vendor offset `0x257f000` contains 5,112 bytes identical to the 802 module `/lib/modules/gk_sdio_detect.ko`. SHA-256 is `15fe8a258171b0e75b4061c59abd430b61d10442af07d4d4c89cf591ba310766`. Module `+0xec` sets bit 0 and `+0x150` clears it, using the vendor virtual mapping at `0xf9a20008`. Stock `sdio_resume_reset_pin_ctrl` at `0x7dbc84` independently maps physical `0xf8a20008`.
- The module's `platform_wifi_power_on` at `+0x19c` calls a helper that first drives low and waits, then applies the requested value. The two calls and intervening wait give three low intervals and one high interval. The Linux provider asserts reset for at least 300 ms and waits 100 ms after release before setting presence. It clears presence before asserting reset. GPIO 35 in the vendor numbering corresponds to GPIO4 line 3. The CM311-5 does not attach the sequencer. CM311-5 GPIO4 line 2 remains the Bluetooth enable.
- Stock `gkmciv300_set_ldo` at `0x7d9b44` checks the SD0 pad window `+0x24[1:0]` for 3 and masks `PERI+0x11c[6:4]`. The observed written fields are `0x60` for 3.3 V, `0x20` for 1.8 V, `0x30` for signal-voltage enumeration 2, and zero in the default case. The Linux regulator only exposes 3.3 and 1.8 V. The unqualified third voltage is excluded. Stock voltage switches wait 5 to 8 ms. The supply uses 8 ms for enable and settling.

## FMC100 serial flash

The stock `gkfmc100_driver_probe` at `0x6be5bc` maps control and buffer windows and fetches IRQ 54 and clock ID `0x380`. The reference probe is at `0x9e9384`. The stock rate table at `0x163526c` gives the rate and selector pairs. The readback table at `0x950ba8` independently gives all five rates in selector order.

| CRG `+0x380[7:5]` | 0 | 1 | 2 | 3 | 4 | 5 through 7 |
|---|---:|---:|---:|---:|---:|---|
| Source | 200 MHz | 100 MHz | 75 MHz | 150 MHz | 12 MHz | Unassigned |

Bit 0 is the gate. Stock `0x3ffa90` clears the gate, changes the selector and restores the gate. The Linux mux uses `CLK_SET_RATE_GATE`. The controller driver gates off between operations and selects an available source no faster than the SPI memory limit.

| Offset | Register or operation | Evidence and Linux use |
|---:|---|---|
| `00` | Configuration | Normal mode bit 0. Flash selector `[2:1]` equals 0 for serial NOR, 1 for serial NAND, 2 for parallel NAND. ECC `[7:5]` cleared for raw PIO. NOR four-byte addressing uses bit 10 in `hisi-sfc`. |
| `04` | Global config | Stock register transfers clear bit 2 temporarily and restore the word. Mainline calls bit 6 WP-enable. |
| `08` | Serial timing | Factory controller initialization writes `0x6f`. |
| `0c` | Other timing | Factory value `0xaaa`, left alone by the serial driver. |
| `18 / 1c / 20` | Interrupt status, enable and clear | Completion bit 0. Stock masks nine sources and clears `0x1ff`. PIO waits for the command-start bit to clear. |
| `24` | Command | Opcode in byte zero for a single SPI instruction. |
| `28 / 2c` | Address high and low | The driver supports up to four address bytes and clears the high word. |
| `30` | Operation configuration | Bit 11 selects CS. `[9:7]` is the interface type, `[6:4]` address byte count, `[3:0]` dummy count. Single data line only. |
| `38` | Data count | Fourteen bits. The PIO window also bounds each operation to `0x2176` bytes. |
| `3c` | Command engine | Bit 0 starts the operation, bit 2 reads data, bit 5 writes data, bit 6 includes address, bit 7 includes command, bit 8 enables dummy, bit 10 is set in the vendor NAND register path. |
| `40 / 4c..5c / 68` | DMA controls | Length, DMA source/OOB addresses (`0x4c..0x5c`), and DMA opcode/control (`0x68`). No DMA submission in this driver. |
| `48` | Low-power control (`FMC_LP_CTRL`) | Factory `gkfmc100_controller_init` (`0x6be39c`) and `spi-gk6323-fmc.c` write `0x0f` on init and resume. |
| `70` | Auxiliary NAND register | Cleared by the vendor before raw register operations. Its complete field layout is unresolved. |

The mode branches in `gkfmc100_set_ifmode` at `0x6bea58` distinguish the three flash types. The `spinand` branch of `gkfmc100_xnand_probe` at `0x6c193c` uses interface 3, which maps to bit 1 in CFG. Stock register paths at `0x6beb48` and `0x6bed2c` use the separate memory window and wait at `0x6be8e8` for `OP[0]` to clear. The interrupt handler at `0x6be98c` handles a separate completion path.

The legacy Linux `drivers/mtd/spi-nor/controllers/hisi-sfc.c` agrees on the common command layout and provides an NOR-specific MTD interface. The new SPI memory driver supports Linux SPI NOR and SPI NAND through the same PIO transport. It stops issuing operations after a timeout. No flash chip or partition is declared on CM311-5. This does not implement factory DMA, parallel NAND, vendor ECC layouts, multi-line transfers or a guarantee of compatibility with old NAND images. On-die ECC, timing, write protection and the wiring still need independent validation on a populated board.

## KeyLED front panel

802 `keyled_init_ct1642` at `0x8f2bbc` constructs `0xf8003000` from immediate halves at `0x8f2c00` and `0x8f2c08`. It maps `0x1000` bytes and requests IRQ 80 using the vendor OS layer. The virtual device lists CT1642 and standard KeyLED on the same SPI 48. They cannot be treated as two independent devices. The standard protocol has no separate implementation proven by the named binaries.

| Offset | Observed behavior |
|---:|---|
| `00` | CTRL bits 1 and 0 mask key events, bit 3 enables scanning, bit 8 enables display output and bit 9 enables the block. LED open ORs `0x300`. Key open ORs `0x308` and `3`. Stop clears scan and display, waits 1 ms, then clears enable. |
| `04` | Mode word `0x34` after divider programming. |
| `08` | Status bits 1 and 0 represent press and release respectively. Acknowledge observed bits by writing ones. |
| `0c` | Key bitmap. The vendor accepts individual bits and certain combinations. The Linux input device reports the wired bits specified by `linux,keycodes`. |
| `10 / 14 / 1c` | Shift clock, frame and key timing fields. Computed 24 MHz values are 1, 2 and 0. |
| `20 / 24 / 28 / 2c` | Four byte-wide segment patterns in word registers, low byte of the vendor packed word first. Blank via CTRL bit 8 during the four writes and restore CTRL. |
| `34` | Prescaler 5 gives a divide by six before the shift-clock divider. |

The divider helpers at `0x8f2b4c`, `0x8f2acc` and `0x8f2a00` successively divide 24 MHz by 6, then 2, then 3. The underlying requests are 2 MHz for shift and 640 kHz in the later divider calculations. The digit table at file offset `0xfc0bb4` contains `fc 60 da f2 66 b6 be e0 fe f6` in ten words. The adjacent dotted table adds bit 0. These values match bit-reversed Linux seven-segment digits. The update path is `0x8f213c`, key read `0x8f207c` and interrupt handler `0x8f24c0`. The board node remains disabled and has no invented key map.

## SCI0 and SCI1

Observed resources are the `sci0` and `sci1` interrupt names and SPIs 36 and 37 in the two factory DTS files. The literal `/dev/gk_sci` in both vendor images at `0x2c15451` is an Android permissions entry. It supplies no register definition. The recovered symbol tables contain no SCI smart-card driver and the vendor module directory does not provide one. No matching register or clock definition was confirmed by scanning the direct addresses and ARM immediate constructions. The available inputs leave the silicon implementation unresolved.

For comparison, the **Hi3798CV200** controller uses the following register groups in `drivers/tty/serial/hi3798cv200-sci.c`. These offsets have **not** been established on GK6323V100C.

| CV200 offsets | CV200 purpose |
|---|---|
| `00 / 04 / 08 / 0c` | DATA, CR0, CR1, CR2. CR2 controls startup, finish and warm reset. |
| `10 / 14 / 18 / 1c / 20` | Card clock, ETU, baud, FIFO threshold, DMA controls |
| `24..40` | Stable, activation, deactivation, ATR, stop, start and retry timers |
| `44..5c` | Character, block, guard and receive timing |
| `64 / 68` | TX and RX FIFO counts |
| `6c / 70 / 74 / 78 / 7c` | Interrupt mask, raw status, masked status, clear and synchronous activation |

The CV200 DTS maps a single controller at bus offset `0x08b18000`, clocked from 60 MHz through CRG `+0x74[0]` with reset bit 1. Mapping a second port by adding a page or shifting the clock bits would be an assumption. The serial patch removes the fixed ttySCI0 allocation and supports two independent lines. It can be built on Goke, but deliberately retains the existing compatible list. A GK-specific match and DTS register, clock, reset and pad definitions require a matching driver, register manual or equivalent evidence.

## AMBA and other buses

All the following nodes were present in the branch before this series. The DTB checks cover physical addresses and IRQ numbers in `gk6323v100c-cm311-5.dtb`. The Linux tree uses the native PrimeCell drivers and the existing Goke I2C variant. The stock DTS supplies PrimeCell IDs `0x41061`, `0x41022` and `0x241011` respectively for GPIO, SSP and UART. The Linux board keeps its existing hardware ID discovery and working serial aliases.

| Unit | Physical base | SPI | Notes |
|---|---|---:|---|
| UART0 / 2 / 3 | `f8b00000 / f8b02000 / f8b03000` | 49 / 51 / 52 | PL011, 75 MHz. UART0 console and UART2 Bluetooth on CM311-5. |
| I2C0 / 1 / 2 | `f8b10000 / f8b11000 / f8b12000` | 38 / 39 / 40 | 100 MHz sources. CRG `+0x6c` gate/reset pairs 4/5, 8/9, 12/13. Factory bus target 400 kHz. |
| SPI0 | `f8b1a000` | 45 | PL022, two chip selects, 100 MHz. CRG `+0x70` gate 0 and reset 1. |
| GPIO0 / 1 / 2 / 3 | `f8b20000 / f8b21000 / f8b22000 / f8b23000` | 108 / 109 / 110 / 111 | Eight lines per PL061 bank |
| GPIO4 | `f8b24000` | 112 | Line 2 Bluetooth |
| GPIO5 | `f8004000` | 113 | AON bank. Line 4 green, line 0 red. Vendor trigger flags zero, existing Linux level-high retained. |
| GPIO6 / 7 / 8 | `f8b26000 / f8b27000 / f8b28000` | 114 / 115 / 116 | Eight lines per bank |
| IR | `f8001000` | 47 | Existing receiver and SYSCTRL `+0x48` power path retained. |
| FEMAC | `f9c30000` | 72 | Existing internal MII path at MDIO address 2 retained. |

### Bus register details

Stock `gk_i2c_init` at `0x3fe3c8` disables the block, masks global interrupts while calculating the dividers, writes `0x7f` to the interrupt-clear register and programs control `0x187`. `gk_i2c_irq_isr` tests status bit 1 for arbitration loss and returns a retryable error. The Linux change adds this mask bit only to the GK6323 variant and preserves the existing policy of waiting until a transfer is installed before unmasking. The two HiSilicon variants still use `0x185` when interrupt-driven. Polling clears bit 7 on all three variants.

| I2C offset | Meaning |
|---:|---|
| `00` | Enable bit 8, overall interrupt enable bit 7, ACK error bit 2, arbitration bit 1, completion bit 0 |
| `04` | Command bits 4 to 0 select NACK, start, read, write and stop |
| `08 / 0c` | Interrupt clear and status. Status bit 7 is busy. The low seven sources are start, end, send, receive, ACK, arbitration and complete, in descending bit order. |
| `10 / 14` | High and low SCL divider values. Factory arithmetic truncates `source / (2 * target)` then halves and subtracts one. At 100 MHz and a 400 kHz target both fields are 61. |
| `18 / 1c` | Transmit and receive data |

The stock clock entry for IR uses logical ID `0x384`. The actual code at `0x3ffb90` maps `0xf8000048`, sets bit 4, pulses bit 5 high and then low, and leaves bit 4 set. Disable at `0x3ffc04` clears only bit 4. This confirms the always-on clock path without establishing the physical pad mux.

## Input SHA-256 digests

| File | SHA-256 |
|---|---|
| vmlinux_4.9.bin | `2452f4cf6ff67da160508b499230715ca2763b8d58ca24d76703ff11e1f55cd1` |
| stock-vendor.img | `706eb0ad8cf90679af14f6d2e8c7da0bb6ec9ce85915a8c14e1ef3c9c095b08d` |
| vendor802.img | `bc3f7811a93e11a30d04beafa5a35ddf6a721292d14c6f4ad460d0e97424c1d4` |
| kernel802.bin | `faf6c705c176dc9bd09fc1078e6a502beaa8e8262b03859c1fe7a0c11b515707` |
| stock.dts | `0dcdda02f681ccd6c14e744f6babe5ef831b8972a0c686de1fe0776f6af11732` |
| ref802.dts | `66665e19f723ea2bcf1079d44a86fe644d737283321f1e125dae070e8f5ca137` |
| android-802-fastboot.bin | `56d977b32a7b716039a2e7c2d11d58fb1eb368b026dc3e93dda10ceccf4ada6f` |
| p1-original-fastboot.img | `48cef037624faaf00ff414fed7433f00785ae9cd6fcb53c8081c2a97c88012a6` |

## CPU PMU and Thermal IPA parameters

- **Cortex-A55 PMU**: Four per-CPU level-high GIC SPIs: `<GIC_SPI 8 IRQ_TYPE_LEVEL_HIGH>`, `<GIC_SPI 9 IRQ_TYPE_LEVEL_HIGH>`, `<GIC_SPI 10 IRQ_TYPE_LEVEL_HIGH>`, `<GIC_SPI 11 IRQ_TYPE_LEVEL_HIGH>`, with `interrupt-affinity = <&cpu0>, <&cpu1>, <&cpu2>, <&cpu3>`.
- **Thermal IPA parameters**: Stock `soc-thermal` defines a 95 °C passive threshold, a 105 °C IPA passive target with `sustainable-power = <2500>` (mW), and a 120 °C critical shutdown trip.

## Exhaustive Silicon Parity Audit Additions (DWC2, IR, AIAO, FMC, IPA)

- **DWC2 USB gadget S3/reset recovery & GK6323 params** (`drivers/usb/dwc2/{core.h,core_intr.c,params.c,gadget.c,platform.c}`): `dwc2_set_gk6323_params()` explicitly disables PPD/hibernation (`power_down = DWC2_POWER_DOWN_PARAM_NONE`), LPM (`lpm = false`), and `PCGCTL` clock gating (`no_clock_gating = true`) because shared `CRG+0xb8[17:12]` resets DWC2 on every S3 resume and always-on Type-A VBUS triggers `USBSUSP` on idle/unplug; in `core_intr.c`, `dwc2_handle_wakeup_detected_intr()` handles `DWC2_POWER_DOWN_PARAM_NONE && no_clock_gating` L2 exits (`lx_state = DWC2_L0` before `call_gadget(hsotg, resume)`) and invokes `gk6323_usb2_gadget_activity(hsotg->phy, true)` on L1/L2 wakeup (while `dwc2_handle_otg_intr()` invokes `gk6323_usb2_gadget_activity(hsotg->phy, false)` on `GOTGINT_SES_END_DET`, and `gadget.c:3744-3747` invokes it with `true` on `USBRST`/`RESETDET` and `false` on `ERLYSUSP`), whereas `dwc2_handle_session_req_intr()` handles `DWC2_POWER_DOWN_PARAM_NONE && no_clock_gating` L2 exits (`lx_state = DWC2_L0`) while preserving `DWC2_L3` on `SESSREQINT` so subsequent `USBRST` runs full re-init (without calling `gk6323_usb2_gadget_activity()`); in `gadget.c:3744-3792`, `dwc2_hsotg_irq()` captures `was_inactive = hsotg->lx_state != DWC2_L0` before `RESETDET` so `USBRST` runs `dwc2_hsotg_core_init_disconnected()` cleanly even after `SES_END_DET`/`SESSREQINT`; `dwc2_hsotg_udc_start()` restores `dwc2_force_dr_mode()` after `dwc2_lowlevel_hw_enable()` when `!role_sw`; `dwc2_hsotg_pullup()`/`dwc2_hsotg_vbus_session()` exit clock gating (when enabled) and clear `bus_suspended`/`lx_state` back to `DWC2_L0`; `dwc2_hsotg_suspend()` tears down `DWC2_L1` as well as `DWC2_L0`; and after full controller power loss across S3, `dwc2_resume()` skips stale `PCGCTL` restoration and runs `dwc2_hsotg_power_loss_recover()` for `DWC2_L1`/`DWC2_L2`/`in_ppd`/`hibernated` (clearing `in_ppd`/`hibernated`/`bus_suspended`/`*_backup.valid`, disconnecting/disabling non-EP0 endpoints, and resetting `lx_state = DWC2_L0`) so `dwc2_hsotg_resume()` cleanly re-initializes gadget state.
- **IR controller (`ir-hix5hd2.c`)**: clears stale hardware-decode interrupt bits `IR_INTS[19:16]` cleanly without permanently masking `IR_INTM = ~0U`, and asserts a full IR reset pulse on S3 resume.
- **AIAO HDMI audio (`hi3798cv200-aiao-{core,hw}.c`)**: `GK6323V100C` routes HDMI TX audio exclusively via internal AIAO S/PDIF TX0 (`DAI 2`, 2-ch LPCM & IEC 61937 compressed pass-through; `hdmi_multichannel = false`, `DAI 1` I2S disabled and analog I2S capped to `TX0..1` `Bits [17:16]` so it never collides with S/PDIF `TX0..2` top IRQs `Bits [20:18]`), whereas `Hi3798CV200` enables `hdmi_multichannel = true` on `DAI 1` I2S.
- **FMC100 SPI controller (`spi-gk6323-fmc.c`)**: implements system S3 PM and programs `FMC_LP_CTRL (0x48) = 0x0f`.
- **Thermal IPA (`power_allocator`).** Linux 6.18 uses `CONFIG_ENERGY_MODEL=y`, `CONFIG_THERMAL_GOV_POWER_ALLOCATOR=y` and `CONFIG_THERMAL_DEFAULT_GOV_POWER_ALLOCATOR=y`. The stock DTB bound only `cluster0` to IPA and relied on `mali_adp_get_temp_ctrl` polling `SC_GENM13` for GPU control. The unified driver reports temperature bands in `SC_GENM13` and uses IPA for both CPU and GPU cooling.
  - **Allocation.** In `gk6323v100c.dtsi`, `cooling-maps/map0` gives `&cpu0` and `&gpu` equal weights of `1024` each. The dynamic power coefficients are `200` for each CPU and `300` for the GPU. `gov_power_allocator.c` apportions the budget in proportion to weighted requested power, caps each grant at the actor's maximum and redistributes surplus according to remaining headroom. Equal weights allow unequal grants when demand differs.
  - **Trips.** All three trips use `5000 m°C` hysteresis. The first passive trip switches IPA on at `95 °C`. Below it the governor allows maximum power. The second passive trip sets the `105 °C` control target with `sustainable-power = <2500>` mW. The critical trip triggers shutdown at `120 °C`.
  - **Cooling.** The normal poll interval is `200 ms` (stock `1000 ms`). Passive polling uses `100 ms` on both. After crossing the first passive trip, `thermal_core.c` keeps passive polling at exactly `90 °C` (`90000 m°C`) and resumes normal polling only below `90 °C`. Independently, `hisi_thermal.c` doubles the LPDDR4 refresh rate at `>= 95 °C` and restores normal refresh at `<= 90 °C`. A cooling sample of exactly `90 °C` therefore combines normal refresh with `100 ms` polling.
