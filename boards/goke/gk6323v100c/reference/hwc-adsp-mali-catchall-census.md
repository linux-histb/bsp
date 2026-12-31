# GK6323V100C / CM311-5 RE Gap 3 Audit: GFX2D/HWC, ADSP/AOE, AI/AIAO RX, Mali-450 Platform Hooks, and Factory Firmware Census

**Audit Scope & Methodology**: Strictly read-only ARMv7 disassembly (`libLLVM.so.18.1` / `llvm-mc --triple=armv7-none-eabi`), symbol/initcall/call-graph enumeration, `ioremap`/`of_iomap` caller sweep, `movw`/`movt` + literal-pool MMIO scan, and Linux 6.18 driver/DTS cross-check across:
- Retail `stock` kernel (`MV033V02`): `stock` (23,629,824 B, VA base `0xa0008000`, 69,341 kallsyms entries, 84 `ioremap`/`of_iomap` callers)
- Reference `802` Android kernel: `android` (23,842,816 B, VA base `0xc0008000`, 114,930 kallsyms entries, 129 `ioremap`/`of_iomap` callers)
- Factory DTS (`stock.dts`, `ref802.dts`), IOShare tables (`pads.csv`), all 8 vendor `.ko` modules, reference ledger (`boards/goke/gk6323v100c/reference/`), and current Linux 6.18 tree (`src/linux`).

---

## Executive Summary & Newly Discovered Findings

1. **`GFX2D / HWC` (`0xf8c14000`, `0xf8c104fc`) is NOT a separate hardware block**: Disassembly of `802` `GFX2D_HAL_HWC_*` proves `HWC` and `TDE` drive the **exact same silicon block at `0xf8c10000`** (same GIC SPI 91, same SMMU `0xf8c1f000`, same CRG `0x330`/`0x094` clocks/resets, same `0x000..0x4fc` descriptor RAM layout). `0xf8c104fc` (28 B) is the list-head/start/status/ack/ctrl register window (`TDE_HEAD..TDE_LIST_CTRL`) and `0xf8c14000` (164 B) is the busy/cycle-counter debug window (`TDE_BUSY` bit 0 + `+0xa0` cycle counter). The `0xf8c10000` block physically supports 7 layers (`G0..G5` + `VHD`), VHD-only ZME (up to `< 16×` with 256 px stripe splitting), ICSC/OCSC, 7-layer CBM alpha compositing, and HiSilicon proprietary AR+GB split-stream output compression (ARGB8888 only; **no AFBC/HFBC**, compressed inputs rejected). `stock` omits `GFX2D_HAL_HWC_*` and routes `DRV_GFBG_GFX2D_*` to TDE. Unified Linux 6.18 `gk-tde-{core,2d,hwc,v4l2}.c` (`gk-tde-hwc.h`) drives both standard 2-surface TDE (`TDE_LIST_CTRL = 0x03006466`, including chained 256 px horizontal slices) and opt-in (`diag_hwc=1`) 7-layer HWC (`GKCP`/`GKPL` v1–v5) + AR+GB output compression (`GKCM` / `gk_tde_compress_scanout()`, `TDE_LIST_CTRL = 0x0300647f`) serialized under a shared `hw_lock` with runtime + S3 PM.
2. **`ADSP / AOE` (`0x62e100`) is 100% pure ARM CPU software (`SW_ONLY_NO_HW`)**: Zero DSP silicon, zero DSP MMIO, zero DSP SRAM, zero DSP clock/reset/IRQ. `802` allocates a 4,608-byte DRAM MMZ buffer (`"AOE_SHARED_RAM"`), spawns kernel thread `ao_engine_task` driven by a 5 ms Linux `timer_list`, and executes software mixing/resampling/Sonic DSP on ARM Cortex-A55 using kernel NEON. `adsp_ioremap` has **zero callers** in the entire kernel, and the entire `0x62e100..0x63dce4` ADSP/AOE region contains **zero `0xf8xx`/`0xf9xx` MMIO loads**. Absent in `stock`.
3. **`AI` / `AIAO` RX (`0x678280`, `0xf8cd0000`) is real silicon inside AIAO, restricted to `I2S0` (`RX0`), and `UNWIRED_ON_CM311_5`**: `0xf8cd0000` contains 8 RX I2S DMA banks (`+0x1000..0x1700`, RX CRG `+0x0100..0x013f`, top IRQ bits `[7:0]` on SPI 84). However, `802` `ai_check_param` (`0x6766c8`) explicitly rejects every port except `AI_PORT_I2S0` (`port == 0`, mapped to `AIAO_PORT_RX0` at `0xf8cd1000`) — internal ADC, SIF, HDMI RX, and I2S1 are unsupported on GK6323V100C. Linux `hi3798cv200-aiao-{core,hw}.c` and `hi3798cv200-tianlai.c` are TX/DAC-only, and CM311-5 PCB/IOShare wires **no audio input** (no microphone, no line-in, no external I2S RX, no HDMI ARC/RX; voice remotes use BT/USB).
4. **`Mali-450` Utgard (`0xf9200000`) has full Linux 6.18 parity (`IMPLEMENTED_FULL`)**:
   - **GPU clock latch.** `mv310_gpu_set_rate()` calls `mv310_gpu_latch_mux()` in `drivers/clk/hisilicon/crg-hi3798mv310.c` (lines 519–557). The helper enables `CRG+0xd4` gates (`BIT(0)|BIT(8)|BIT(9)`) while latching `CRG+0x124`, including during suspended IPA/devfreq updates. It restores the saved gates after successful readback and leaves them closed on a sticky `gpu->rate_fault`.
   - **GK6323 two-domain PMU mask.** `lima_pmu.c` (lines 40–57) combines `LIMA_PMU_POWER_GP0_MASK` (`0x01` for `GP0+L2_0`) with `LIMA450_PMU_POWER_PP0_MASK` (`0x02` for `PP0+PP1+L2_1`), giving `0x03` on `goke,gk6323v100c-mali`. The definitions are in `lima_regs.h` (lines 16 and 25). The mask matches vendor `pmu_domain_config = <0x1 0x2 0x2 ...>` and is independent of `lima_ip_pmu` probing before `lima_ip_pp0/1`.
   - **Minor Hygiene Note (non-bug on cold U-Boot/S3)**: `gk_gpu_clk_enable` (`stock`/`802`) explicitly pulses `CRG+0xd4` bit 4 (`gpu_srst_req`) for `2 µs` (`const_udelay(0x0020c49b)` at `CONFIG_HZ=1000`, `UDELAY_MULT=0x10624d`) on enable, whereas `lima_clk_init` -> `lima_clk_enable` waits `udelay(2)` and calls `reset_control_deassert()`. On cold U-Boot boot (`BIT(4)` defaults asserted) and runtime/S3 cycles (`lima_clk_disable` asserts `BIT(4)`), reset is already asserted before deassert; only kexec from a live GPU state would skip the reset pulse.
   - All other Mali-450 GK6323 quirks (675 MHz cap, 7-entry selector table, `BIT(9)`+rising `BIT(10)` latch, `SC_GENM13 == 0x33333333` +50 mV low-temp, dual-band `<=540 MHz` HPM + OTP `gpu@44f` trim, 2 PP cores, 8 shared SPI 94 IRQs, `0x20000` MMIO extent, PMU switch delay, L2 `MAX_READS=0x1c`, dead `0xf9230200` secure window, IPA thermal cooling) are **already implemented** in Linux 6.18.
5. **Firmware census.** The review accounts for all enumerated `ioremap`/`of_iomap` callers (84 in `stock` and 129 in `802`), 37 `virtdev` SPIs, 47 high-address resources per factory DT and 8 vendor `.ko` modules. [Silicon coverage remains open](mmio-100pct-census.md). Hardware that these images never reference may exist.

---

## Section 1: `GFX2D / HWC` (`0xf8c10000`, `0xf8c104fc`, `0xf8c14000`, `0xf8c1f000`)

### 1.1 Definitive Proof: Single Silicon Block Shared by TDE and GFX2D/HWC

Disassembly of `802` `GFX2D_HAL_HWC_*` proves beyond doubt that `GFX2D/HWC` and `TDE` are two vendor software drivers targeting the **identical hardware controller at physical base `0xf8c10000`**:

| Property | `802` `GFX2D / HWC` Disassembly Proof | `stock`/`802` `TDE` & Linux 6.18 `gk-tde-{core,2d,hwc,v4l2}.c` | Verdict |
|---|---|---|---|
| **Base PA** | `GFX2D_HAL_HWC_GetBaseAddr` (`0x8c1328`) returns `0xf8c10000` | `0xf8c10000`, size `0x10000` (`gk6323v100c.dtsi`) | **Identical** |
| **GIC IRQ** | `GFX2D_HAL_HWC_GetIsrNum` (`0x8c1320`) returns `123` (`123 - 32 = SPI 91`); `stock.dts`/`ref802.dts` `virtdev` maps both `"tde"` and `"gfx2d"` to `<0x00 0x5b 0x04>` (SPI 91) | `<GIC_SPI 91 IRQ_TYPE_LEVEL_HIGH>` | **Identical** |
| **Core Window** | `GFX2D_HAL_HWC_Init` (`0x8c02d4..0x8c02e0`) calls `ioremap(0xf8c104fc, 0x1c)` (28 B) -> `g_pst_hwc_reg`: `+0x00` `0xf8c104fc` (`u32AqListHeadAddr`), `+0x04` `0xf8c10500` (Start = `1`), `+0x08` `0xf8c10504` (IntStatus), `+0x0c` `0xf8c10508` (IntAck), `+0x18` `0xf8c10514` (ListCtrl = `0x0300647f` at `0x8bb348`) | `TDE_HEAD 0x04fc`, `TDE_START 0x0500`, `TDE_STATUS 0x0504`, `TDE_ACK 0x0508`, `TDE_LIST_CTRL 0x0514` (`0x03006466`), `TDE_BUS_CTRL 0x0600` (`0x66`) | **Identical registers** |
| **Debug/Busy Window** | `GFX2D_HAL_HWC_Init` (`0x8c0258..0x8c0264`) calls `ioremap(0xf8c14000, 0xa4)` (164 B) -> `g_pst_hwc_debug_reg`: `+0x00` `0xf8c14000` (busy bit 0 read in `GFX2D_HAL_HWC_ReadProc@0x8c135c`), `+0xa0` `0xf8c140a0` (HW cycle counter, converted to ms in `ReadProc`) | `TDE_BUSY 0x4000` (`BIT(0)` polled in `tde_execute()` in `gk-tde-core.c`) | **Identical sub-window inside `0xf8c10000`** |
| **SMMU Base** | `GFX2D_HAL_HWC_SubNode` (`0x8bb190`) & `GFX2D_LIST_Resume` (`0x8b57d0`) compute `GFX2D_HAL_GetBaseAddr() + 0xf000` = **`0xf8c1f000`** (`ioremap` size `0x364` = 868 B) | `TDE_SMMU 0xf000` (`0xf8c1f000`, `TDE_SMMU_BYPASS BIT(0)`) | **Identical** |
| **CRG Clocks & Resets** | `GFX2D_HAL_HWC_SubNode` (`0x8bb208..0x8bb32c`): `CRG + 0x330` (`816`) bit 0 (SMMU clk) & bit 4 (SMMU rst), then `CRG + 0x094` (`148`) bit 0 (core clk) & bit 4 (core rst) | `GK6323_CLK_TDE_SMMU` (`0x330[0]`), `GK6323_CLK_TDE_CORE` (`0x094[0]`), resets `0x094[4]` & `0x330[4]`, status `0x174[5]` | **Identical** |
| **Stock Kernel Status** | `stock` does **NOT** compile `GFX2D_HAL_HWC_*` at all. `DRV_GFBG_GFX2D_Open` (`0x539d94`) calls `drv_module_get_function(48)` (TDE module exports); `DRV_GFBG_HwcGetLayerInfo` (`0x52bba4`) unconditionally returns `0`. | `stock` compiles TDE only (`tde_hal_init`, `tde_hal_ctl_int_status@0x54af00`) | **HWC is an optional Android-only SW frontend to TDE** |

### 1.2 Full Hardware Capability & 1,288-Byte Descriptor (`HWC_NODE_S`) Register Map

Extracted from `802` `g_gfx2d_capability_info` (`0x16730e0`), `GFX2D_HAL_HWC_PrintNodeInfo.part.6` (`0x8ba41c`), `CreateNode` (`0x8bd0e4`), `SetZme` (`0x8b8c78`), and `CheckSurface` (`0x8b9314`):

**Hardware Capability (`g_gfx2d_capability_info @ 0x16730e0`)**:
- `u8MaxLayerNum = 7` (**6 graphic layers `G0..G5` + 1 video layer `VHD`**)
- `u8MaxGLayerNum = 6`, `u8MaxVLayerNum = 1`
- Dimensions: `MaxWidth = 4096 (0x1000)`, `MaxHeight = 2160 (0x0870)`, `MinWidth = 1`, `MinHeight = 1`, `MinVWidth = 32`, `MinVHeight = 32`
- Stride: `MinStride = 1`, `MaxStride = 65535`, `StrideAlign = 16`
- Scaling (ZME): **`bGZmeSupport = 0`, `u8GraphicZmeLayerNum = 0`**, **`u8VideoZmeLayerNum = 1`** (VHD layer only), `MaxHZmeRatio = 16`, `MaxVZmeRatio = 16`, `u8ZmeAlign = 1`. When ZME or output compression is active on wide surfaces, `GFX2D_HAL_HWC_SplitNode` stripes horizontally into 256-pixel slices (up to 60 chained nodes).
- Clipping: `bClipSupport = 1`
- Compression (`CheckSurfaceCompress @ 0x8b997c..0x8b9e14`):
  - Only `compress_type == 0` (NONE) and `compress_type == 1` (HiSilicon proprietary AR+GB split-stream graphic compression) are permitted (`cmp r2, #1; bhi err` at `0x8b9a88`).
  - **Input surfaces MUST be uncompressed**: `bInputSurface != 0` branches to `0x8b9c98` (`cmp r2, #0; bne -EINVAL`). **No AFBC, no HFBC, and no compressed-input decode exist in hardware.**
  - **Output compression** (`bInputSurface == 0 && compress_type == 1` at `0x8b9d7c`): checked against `au32CmpFmtBitmap[0] = 0x00400000` (format index 22 = `ARGB8888` only) and `width % u32CmpWidthAlign (2) == 0`. Outputs split AR and GB streams to `HWC_OUTARADDR` (`0x1e8`) and `HWC_OUTGBADDR` (`0x1ec`).

**Complete `HWC_NODE_S` Descriptor Layout (`sizeof = 1288 B = 0x508`, aligned `g_u32NodeSize = 0x510`)**:

| Descriptor Offset | Register Group | Hardware Function & Comparison vs `gk-tde-{core,2d,hwc,v4l2}.c` |
|---|---|---|
| `0x000..0x03c` | `HWC_G0CTRL..G0PIXOFFSET` | Graphic Layer 0 (`TDE_SRC1` in `gk-tde-{core,2d,hwc,v4l2}.c`). RGB/ARGB formats. |
| `0x040..0x07c` | `HWC_VHDCTRL..VHDPIXOFFSET` | Video Layer (`TDE_SRC2` in `gk-tde-{core,2d,hwc,v4l2}.c`). Supports RGB + YUV planar/semi-planar/packed (`g_gfx2d_video_layer_format@0xfbea10`), ZME, ICSC. |
| `0x080..0x0bc` | `HWC_G1CTRL..G1PIXOFFSET` | Graphic Layer 1 (`SRC3`, 0x40 stride, RGB/ARGB only). Driven by `gk-tde-hwc.h` (`diag_hwc=1` `GKCP`/`GKCM`/`GKPL`). |
| `0x0c0..0x0fc` | `HWC_G2CTRL..G2PIXOFFSET` | Graphic Layer 2 (`SRC4`). Driven by `gk-tde-hwc.h` (`diag_hwc=1`). |
| `0x100..0x13c` | `HWC_G3CTRL..G3PIXOFFSET` | Graphic Layer 3 (`SRC5`). Driven by `gk-tde-hwc.h` (`diag_hwc=1`). |
| `0x140..0x17c` | `HWC_G4CTRL..G4PIXOFFSET` | Graphic Layer 4 (`SRC6`). Driven by `gk-tde-hwc.h` (`diag_hwc=1`). |
| `0x180..0x1bc` | `HWC_G5CTRL..G5PIXOFFSET` | Graphic Layer 5 (`SRC7`). Driven by `gk-tde-hwc.h` (`diag_hwc=1`). |
| `0x1c0..0x1ef` | `HWC_OUTCTRL..OUTGBADDR` | Output surface (`TDE_DST` in `gk-tde-{core,2d,hwc,v4l2}.c`): `OUTCTRL` (`0x1c0`), `OUTADDR` (`0x1c4`), `OUTADDR_C` (`0x1c8`), `OUTSTRIDE` (`0x1cc`), `OUTSTRIDE_C` (`0x1d0`), `OUTRESO` (`0x1d4`), `OUTALPHA` (`0x1d8`), `OUTCROPSTART` (`0x1dc`), `OUTCROPEND` (`0x1e0`), `OUTPIXOFFSET` (`0x1e4`), `OUTARADDR` (`0x1e8`), `OUTGBADDR` (`0x1ec`). |
| `0x1fc` | `HWC_MMUCTRL` (`TDE_BYPASS`) | Per-channel SMMU bypass control (`CreateNode@0x8bdfdc` initializes `0x1fff0000`, clearing bit per active SMMU channel; `gk-tde-{core,2d,hwc,v4l2}.c` sets global `TDE_SMMU_BYPASS` at `0xf000` plus per-channel `TDE_BYPASS`). |
| `0x200..0x22c` | `HWC_G0HSP..G0HPZMERES` | G0 ZME registers (struct-present, disabled on GK6323 silicon: `bGZmeSupport = 0`). |
| `0x230..0x250` | `HWC_VHDCSCIDC0..P4` | VHD Input CSC (3×3 signed 15-bit coefficients + 11-bit IDC/ODC offsets, bit 31 at `+0x233` enables). |
| `0x280..0x2ac` | `HWC_VHDHSP..VHDHPZMERES` | VHD ZME (`TDE_HSCALE 0x280`, `TDE_VSCALE 0x28c` in `gk-tde-{core,2d,hwc,v4l2}.c`). |
| `0x2b0..0x2dc` | `HWC_CSCMUX`, `OUTCSCIDC0..P4`, `OUTDSWM` | Output CSC (`0x2b0[0]` mux, `0x2b4..0x2d4` OCSC coefficients/offsets with bit 31 at `+0x2b7` enable, `0x2dc` YUV422/420 chroma downsample mode). |
| `0x300..0x304` | `HWC_CBMMIX`, `HWC_CBMBKGV` | Multi-layer compositor mixer (`TDE_ALU 0x300` in `gk-tde-{core,2d,hwc,v4l2}.c`): bit 31 (`+0x303 \|= 0x80`) enables CBM; 7×3-bit layer priority fields `[20:0]`; `+0x304` background ARGB. |
| `0x320..0x354` | `HWC_CBMPARA` + `OUTPOS` (×7) | Per-layer blend control & `(x, y)` output position (8 B per layer: G0 `0x320`, VHD `0x328`, G1..G5 `0x330..0x350`). Matches `TDE_BLEND1 0x320` / `TDE_BLEND2 0x328` in `gk-tde-{core,2d,hwc,v4l2}.c`. |
| `0x3c0..0x3f0` | `HWC_CMPGLBINFO..CMPMAXLOWREN` | Named in `PrintNodeInfo`, but `802` `CreateNode` leaves `0x3c0..0x3f0` zeroed and drives AR+GB compression solely via `OUTCTRL (0x1c0) = 0x81800000` + `0x1c8/0x1d0/0x1e8/0x1ec` (verified word-for-word on silicon in `gk-tde-hwc.h`). |
| `0x480..0x49c` | `G0` & `VHD` ZME coef PAs | `0x480..0x48c` G0 H/V coef addrs (unused); `0x490..0x49c` VHD H/V coef addrs (`TDE_HCOEF 0x490`, `TDE_VCOEF 0x494` in `gk-tde-{core,2d,hwc,v4l2}.c`). |
| `0x4f0..0x4fc` | `AXIID`, `NODEID`, `INTMASK`, `NextNodePhyaddr` | `0x4f8` (`TDE_INT_EN`): `CreateNode` & `gk-tde-hwc.h` (`TDE_LIST_CTRL = 0x0300647f`) set `0x0e` (bits `[3:1]` = list_complete / error / timeout), whereas `stock` TDE & `gk-tde-{core,2d,hwc,v4l2}.c` (`TDE_LIST_CTRL = 0x03006466`) set `0x06` (`TIMEOUT\|ERROR`) on intermediate 256px slice nodes and `0x07` (`DONE\|TIMEOUT\|ERROR`) on the final node. `0x4fc` chains to next node PA. |

### 1.3 Comparison vs Linux 6.18 `gk-tde-{core,2d,hwc,v4l2}.c`
- `gk-tde-{core,2d,clut,hwc,v4l2}.c` + `gk-tde-hwc.h` drive the complete `0xf8c10000` (`0x10000`) MMIO block, SPI 91, CRG `0x330`/`0x094` + `0x174[5]` reset-ready poll, SMMU bypass (`+0xf000=0x1`, `+0xf020/+0xf02c=0xf`), both `TDE_LIST_CTRL = 0x03006466` (standard 2-surface TDE + 16-node 256px slice chaining + 11 `GK2D` ops) and `TDE_LIST_CTRL = 0x0300647f` (`diag_hwc=1` 7-layer `GKCP`/`GKPL` v1–v5 + `GKCM` / `gk_tde_compress_scanout()` AR+GB output compression for VDP `G0`), serialized under `tde->hw_lock` with runtime autosuspend and full S3 system PM.
- **Disposition**: `0xf8c10000` silicon block (both TDE and 7-layer HWC / AR+GB CMP modes) is **`IMPLEMENTED_FULL`** in `gk-tde-{core,2d,hwc,v4l2}.c`.

---

## Section 2: `ADSP / AOE` (`0x62e100`) & `AI` Audio Input (`0x678280`, `0xf8cd0000`)

### 2.1 Definitive Proof: `ADSP / AOE` is 100% Pure ARM CPU Software (`SW_ONLY_NO_HW`)

Disassembly across the entire `802` ADSP/AOE code region (`0x62e100..0x63dce4`; absent in `stock` with 0 symbols) proves GK6323V100C contains **no hardware audio DSP core, no DSP MMIO, no DSP SRAM, and no DSP interrupt**:

1. **Firmware loading (`adsp_load_firmware @ 0x62e414`)**: Only accepts `dsp_code == 1` (`AOE`) and calls `hal_adsp_init` -> `adsp_proc_init` -> `aoe_sw_engine_create` (`0x6364cc`). No ELF/binary DSP firmware image is loaded to any co-processor memory.
2. **"Shared RAM" is ordinary DRAM (`hal_adsp_init @ 0x62e858`)**: Allocates a 4,608-byte normal DRAM MMZ buffer named `"AOE_SHARED_RAM"` containing a 256-byte head guard (`0xad`), a 4,096-byte zeroed virtual register block, and a 256-byte tail guard (`0xad`). `adsp_get_aoe_fwm_info` (`0x62e28c`) returns the physical/virtual pointers to this DRAM struct.
3. **Execution engine is an ARM kernel thread + 5 ms Linux timer (`aoe_sw_engine_create @ 0x6364cc`)**: Calls `adsp_create_task` (`0x630894` -> Linux `kthread_create_on_node`) to spawn `ao_engine_task` (`0x6363a0`) and registers a Linux `timer_list` (`timer_sw_func @ 0x636188` -> `adsp_mod_timer(0, 5)` ms).
4. **Audio processing runs on ARM Cortex-A55 (`aoe_proc_thread_sw @ 0x63c068`)**: Loops calling `aoe_proc_cmd`, `aip_process`, `aop_process`, and `engine_process` directly on the ARM CPU, bracketed by `adsp_kneon_begin`/`end` (Linux kernel NEON) for Q15 volume/mixing, polyphase SRC, and Sonic pitch/speed scaling.
5. **Zero hardware I/O scan**:
   - `adsp_ioremap` (`0x6306a4`) has **ZERO callers** anywhere in `802` (or `stock`).
   - Exhaustive `movt` + literal-pool scan across `0x62e100..0x63dce4` found **ZERO `0xf8xx`/`0xf9xx` physical MMIO addresses** (only `0xffff` sign-extension masks in `util_dre_16_bit_process`).
- **Disposition**: **`SW_ONLY_NO_HW`**.

### 2.2 `AI` Audio Input (`0x678280`) & `AIAO` RX Hardware Map (`0xf8cd0000`)

Disassembly of `802` `aiao_hw_init` (`0x645138`), `aiao_hw_power_on` (`0x644f30`), `hal_aiao_init` (`0x64010c`), `aiao_isr` (`0x63fadc`), `ai_check_param` (`0x6766c8`), `ai_create_chn` (`0x6754a0`), `ai_set_port_if_attr` (`0x675398`), and `hal_aiao_get_board_rx_i2s_df_attr` (`0x642150`) reveals the full AIAO RX silicon interface inside `0xf8cd0000` (GIC SPI 84 = Linux IRQ 116):

**AIAO (`0xf8cd0000`, 64 KiB) Register Windows**:
- **Clock/Reset (`aiao_hw_power_on @ 0x644f30`)**: `CRG + 0x118` (`280`): bit 0 bus clock, bit 4 reset (polled via `AIAO_STATUS +0x0030` bit 0), bits `[16:12]`, `17`, `22` MCLK/skip-divider latch. Top AXI config: `+0x0034[2:0] = 2` (outstanding transactions).
- **Top Interrupts (`+0x0000` ENA, `+0x0004` STATUS, `+0x0008` RAW; decoded in `aiao_isr @ 0x63fadc` vs GK6323V100C silicon wiring)**:
  - Bits `[7:0]`: **RX I2S DMA channels 0..7** (`I2S0` bit 0 only on GK6323V100C)
  - Bits `[17:16]` on GK6323V100C (vs `[23:16]` on CV200): TX I2S DMA channels `0..1`
  - Bits `[20:18]` on GK6323V100C (vs `[26:24]` on CV200): S/PDIF TX DMA channels `0..2`
  - Bits `[28:27]`: AIAO internal timers 0..1
- **Sub-block Register Offsets**:
  - `+0x0100 + 8*ch` (`0x0100..0x013f`): **RX I2S CRG** (`ch = 0..7`, `CRG_CFG0`/`CRG_CFG1`, programmed by `aiao_hw_set_i2s_master_clk` / `slave_clk`)
  - `+0x0140 + 8*ch` (`0x0140..0x017f`): TX I2S CRG (`ch = 0..7`)
  - `+0x0180 + 8*ch` (`0x0180..0x019f`): S/PDIF TX CRG (`ch = 0..3`)
  - `+0x1000 + 0x100*ch` (`0x1000..0x17ff`): **8 RX I2S DMA channels** (same per-channel layout as TX: `+0x00` `IF_ATTR`, `+0x04` `DSP_CTRL` bit 28 start, `+0x80` `BUF_START`, `+0x84` `BUF_SIZE`, `+0x88` `BUF_WPTR`, `+0x8c` `BUF_RPTR`, `+0x90` `BUF_ALEMPTY/PERIOD`, `+0x94` `BUF_TRANS_SIZE`, `+0xa0` `INT_ENA`, `+0xa4` `INT_RAW`, `+0xa8` `INT_STATUS`, `+0xac` `INT_CLR`)
  - `+0x2000 + 0x100*ch`: 8 TX I2S DMA channels; `+0x3000 + 0x100*ch`: 4 S/PDIF TX DMA; `+0x4000..0x7fff`: 4 SPDIFER encoders.

**GK6323V100C Silicon & CM311-5 Board Constraints**:
- **`AI_PORT_I2S0` ONLY**: `autil_ai_port_to_name` (`0xfa26f0`) lists 12 vendor port enums (`0x00` `I2S0`, `0x01` `I2S1`, `0x10..0x14` `ADC0..4`, `0x20` `SIF0`, `0x30..0x33` `HDMI0..3`), **but `ai_check_param` (`0x6766c8`, insn `0x6766e4`) hard-rejects every port except `0` (`I2S0`)** with log `"just support I2S0 port!\n"`. `hal_aiao_init` (`0x6401e4`) initializes `g_aiao_rm` board table `board_i2s[0].rx_port = 0` (`AIAO_PORT_RX0` -> `0xf8cd1000`, top IRQ bit 0). No internal audio ADC, no SIF demodulator, no HDMI RX, and no I2S1 RX exist on GK6323V100C.
- **Linux 6.18 Driver Audit**:
  - `sound/soc/hisilicon/hi3798cv200-aiao-{core,hw}.c` implements playback and a separate GK6323 I2S0 capture DAI (DAI 0 I2S/Tianlai `TX0..1` and DAI 2 S/PDIF TX `TX0..2` on GK6323V100C; DAI 1 HDMI multichannel I2S is disabled on GK6323V100C where HDMI TX is fed exclusively by S/PDIF TX0 and `BIT(18)` belongs to S/PDIF TX0. DAI 3 owns RX0). Its TX power-on sequence (`aiao_power_on()`: `CRG+0x118`, reset poll on `+0x0030[0]`, `AIAO_OUTSTANDING +0x0034[2:0] = 2`, plus `gk6323_crg_syscore_resume` `BIT(17)` skip-divider latch) matches `802` `aiao_hw_power_on` (`0x644f30`) completely.
  - `sound/soc/codecs/hi3798cv200-tianlai.c` is playback DAC-only (`0xf8a20110`), matching silicon (no ADC).
- **CM311-5 PCB / IOShare Audit**: `gk6323v100c-cm311-5.dts` only routes HDMI S/PDIF TX (`aiao 2`) and internal Tianlai stereo audio DAC (`aiao 0`). Neither `pads.csv` (`0xf8a21000..0x10c`) nor stock/802 fastboot mux tables configure any external I2S0 RX or PDM microphone pads. CM311-5 has no microphone, no audio line-in jack, and no HDMI RX/ARC (voice remotes connect via RTL8761B Bluetooth or USB).
- A temporary ASoC link verified RX0 pointer movement, interrupts, `arecord`, mmap, concurrent playback, pause/resume and ALSA overrun recovery. The receiver supports one, two or eight channels. The temporary link supplies no external microphone signal. The production sound card keeps the two physical playback links.
- **Disposition**: AIAO TX (`0xf8cd0000` playback + Tianlai DAC) is **`IMPLEMENTED_FULL`**; AIAO RX (`AI` / `I2S0` capture) is **`UNWIRED_ON_CM311_5`** (real optional silicon IP inside `0xf8cd0000`, absent on CM311-5 PCB; `stock` does not even compile `ai_drv_*`).

### 2.3 Linux AIAO playback and drain

`hi3798cv200-aiao-core.c` publishes TX `WPTR` at most one ring minus
`AIAO_DMA_GAP` (32 bytes) ahead of ALSA's cached `hw_ptr`. The gap keeps
DMA progress below one ring between pointer updates. A full ALSA buffer
can therefore leave a short tail to publish after the consumer advances.
TX consumes whole 32-byte bursts relative to the live `RPTR`. RESET can
move that origin to a frame boundary inside a burst. During ordinary
playback the driver holds back an incomplete burst until more frames arrive.
EMPTY is level-triggered with fewer than 32 unread bytes. The IRQ handler
masks it before clearing the latch. Only a forward `WPTR` update exposing
at least one full burst can rearm it.

DRAIN republishes the tail even when EMPTY fired earlier. Once the last
frames fit within the gap limit, the driver zero-fills up to 31 bytes
after them in the active DMA ring, wrapping at the ring end. For six
channels this is the expanded eight-slot ring. At the padded endpoint
the PCM pointer subtracts those bytes so ALSA sees `hw_ptr == appl_ptr`.
During DRAINING the driver rejects application pointer updates through
`SYNC_PTR` with `-EBADFD` to preserve the padded endpoint.

Under the PCM stream lock, the IRQ handler normally accounts for PERIOD
before EMPTY. If both arrive at a padded endpoint with `RPTR == WPTR`,
the handler suppresses PERIOD so ALSA cannot infer a full ring wrap.
EMPTY rechecks the pointer and can publish the gap-held tail.

Free-running playback uses `stop_threshold >= boundary` outside DRAINING,
including streams with a fixed application pointer. In PREPARED, queued
frames bound the initial DMA window because a drain can start TX without
a separate DRAIN trigger. Once running, DMA can advance past a partial
burst at `appl_ptr`. The independent `silence_size >= boundary` setting
controls silence filling. On DRAIN, the PCM trigger handles an empty
queue synchronously. For free-running playback it also compares queued
frames with live `RPTR` progress so a late commit already consumed by
DMA can finish without another IRQ.
The stop retires only the affected PCM in a linked group.

The Tianlai codec serializes power sequencing and mute state under one
mutex. Stream mute and user mute both silence the DAC. Shutdown powers
down the codec and sets `TIANLAI_SHUTDOWN` under that lock, so a late
DAPM power-up returns `-ESHUTDOWN`.

[The AIAO host tests](../../../../tests/test_audio.py) model burst consumption and level-triggered EMPTY.
See [the board ledger](cm311-5-parity.md) `#24` for CM311-5 playback, drain and S3 checks and remaining receiver tests.

---

## Section 3: `Mali-450` Utgard (`0xf9200000`) Vendor Platform Hooks vs Linux 6.18 `lima`

`stock` omits the Mali kernel driver (retaining only `gk_gpu_clk_*` and `gk_gpu_regulator_*`), while `802` builds the full Utgard stack (`639` `mali_*` symbols, platform layer `mali_adp_*` at `0x8e51cc..0x8e70b0`). Every GK6323-specific hook was disassembled and checked against Linux 6.18:

| Subsystem / Quirk | `stock` & `802` Vendor Disassembly | Linux 6.18 Implementation | Parity Status |
|---|---|---|---|
| **MMIO Range & Cores** | `stock.dts`/`ref802.dts`: `0xf9200000` size `0x10000` (truncated; Utgard hardcodes offsets), 2 PP cores (`PP0`, `PP1`), all 8 IRQs shared on SPI 94 (`0x5e`) | `gk6323v100c.dtsi`: `reg = <0 0xf9200000 0 0x20000>` (properly covers L2_0 `0x10000`, BCAST `0x13000`, DLBU `0x14000`, PPMMU_BCAST `0x15000`, PP_BCAST `0x16000`), 8 shared SPI 94 IRQs + `lima_pp.c` shared-IRQ fix (`910a52d4`) | **Implemented (superior in 6.18)** |
| **CRG Gate & Reset (`CRG+0xd4`)** | `gk_gpu_clk_enable` (`stock@0x3ff87c`, `802@0x485154`): sets `CRG[0xd4] \|= BIT(0)\|BIT(8)\|BIT(9)` (`0x301`), then asserts `BIT(4)` (`gpu_srst_req`) -> `2 µs` delay (`const_udelay(0x0020c49b)` at `CONFIG_HZ=1000`, `UDELAY_MULT=0x10624d`) -> clears `BIT(4)`. `gk_gpu_clk_disable` clears `BIT(0)\|BIT(8)\|BIT(9)`. | `mv310_gpu_enable()` sets `BIT(0)\|BIT(8)\|BIT(9)` with posted readback; `lima_clk_disable()` asserts `CRG[0xd4] BIT(4)` and disables clocks; `lima_clk_enable()` enables clocks, waits `udelay(2)`, then deasserts `BIT(4)`. *(Note: `lima_clk_init` only calls deassert on cold probe; safe on U-Boot cold boot & S3, minor kexec hygiene note.)* | **Implemented** |
| **CRG Freq Mux (`CRG+0x124`)** | `gk_gpu_clk_set_rate` (`stock@0x3ff554`, `802@0x484d8c`): writes `[2:0]` selector + `BIT(9)` (`0x200`) with `BIT(10)=0`, then rising edge `BIT(10)=1`. 7-entry `g_gpu_pll_table`: `200M(7), 300M(4), 400M(1), 480M(6), 540M(0), 675M(5), 860M(2)`. DTS caps `max-frequency = 675 MHz`, `default = 540 MHz`, `min = 200 MHz`. | `crg-hi3798mv310.c` `gk6323_gpu_rates[]` + `histb_gpu_selectable()` (`<=675 MHz`) + `mv310_gpu_set_rate()` exact `BIT(9)` + rising `BIT(10)` latch with temporary `CRG+0xd4` `BIT(0)\|BIT(8)\|BIT(9)` gate guard when runtime-suspended; `gpu_opp_table` lists `200/300/400/480/540/675 MHz`. | **Implemented (`IMPLEMENTED_FULL`)** |
| **S3 Suspend / Resume** | `mali_adp_suspend` / `resume` calls `mali_pm_os_suspend` / `resume`, disables/enables GPU clk & resets PMU. | `lima_pm_ops` wraps `pm_runtime_force_suspend/resume` in `lima_system_suspend`/`lima_system_resume` (`lima_drv.c`), stopping/draining both GP/PP `drm_sched` pipelines and serializing `work_tdr` under `pipe->pm_lock` before suspending (`lima_device_suspend/resume` + `lima_pmu_resume`) and restarting pipelines on resume/abort; `gk6323_crg_syscore_resume()` (lines 1161–1209, GPU restore 1194–1202) calls `mv310_gpu_latch_mux()` if the selector changed, temporarily enabling `CRG+0xd4` gates for the `CRG+0x124` latch. A sticky fault keeps the gates closed. | **Implemented** |
| **Voltage, HPM & Low-Temp (`PWM1 0xf8a2301c`, `SC_GENM13 0xf80000b4`)** | `gk_gpu_regulator_set_voltage` (`stock@0x4057d0`): dual HPM curve switching at `540 MHz`, OTP `gpu@44f` trim, adds `+50 mV` when `SC_GENM13 == 0x33333333`, clamps `[720, 1270]` mV. | `hi3798mv310-regulator.c` `gk6323_load_gpu_floor()` + `gk6323_gpu_opp_uv_temp()`: exact `GK6323_GPU_LOW_BAND_HZ (540 MHz)`, OTP `gpu@44f` trim, `GK6323_SC_GENM13_LOW_TEMP (0x33333333)` `+50 mV`, open-loop margin, `[720, 1185]` mV PWM clamp (`1270 mV` table ceiling). | **Implemented** |
| **Thermal Throttling** | `mali_adp_get_temp_ctrl` (`0x8e5f80`) polls `SC_GENM13 == 0x22222222` to cap GPU freq. | `hisi_thermal.c` updates `SC_GENM13` (`0x33333333` / `0x22222222` / `0x11111111`), and thermal IPA (`power_allocator` + `devfreq_cooling_em_register` + `dynamic-power-coefficient = <300>`) throttles `&gpu` at 95 °C / 105 °C. | **Implemented (superior in 6.18)** |
| **PMU & L2 Cache** | `mali_gpu_device_data`: `pmu_domain_config = <1 2 2 0 ... 1 2 0>`, `pmu_switch_delay = 0x1ff`, `mali_l2_max_reads = 0xffffffff` (uses default `0x1c`). | `lima_pmu.c` writes `LIMA_PMU_SW_DELAY = 0xffff` (more conservative than `0x1ff`) and unconditionally uses `0x03` (`GP+L2_0` and `PP0+PP1+L2_1`) on `goke,gk6323v100c-mali`; `lima_l2_cache.c` writes `MAX_READS = 0x1c`. | **Implemented** |
| **Secure MMIO (`0xf9230200`)** | `mali_adp_platform_hw_core_create` (`0x8e5730`) calls `ioremap(0xf9230200, 0x100)` into `mali_dvfs_max_frequency+76`, **never read or written anywhere**; all 5 `mali_adp_secure_*` hooks are no-op stubs. | Not mapped (dead vendor stub). | **Dead / Not Needed** |

**Scheduler VM lifetime.** Each GP and PP scheduler pipe owns one
reference to its most recent VM. Closing a DRM client releases the
file reference. A subsequent job replaces the reference on each pipe.
Timeout recovery drops and clears it before restarting the scheduler.
At normal driver removal `lima_sched_pipe_fini()` drops the remaining
reference after `drm_sched_fini()`. The device owns `empty_vm` separately.

On the Mali-450 test workload the last client left one 4 KiB directory
and three 32 KiB tables resident while idle. Only the tables used CMA.
Compare DMA addresses, sizes and allocation lifetimes across unload.
Totals across consecutive clients can balance through address reuse.

### 3.1 Resolved Runtime-Suspended Mux Latch Guard (`IMPLEMENTED_FULL`)

In `drivers/clk/hisilicon/crg-hi3798mv310.c`, `mv310_gpu_set_rate()`
takes `hisi_clk_lock`. The rate path and syscore restore share
`mv310_gpu_latch_mux()`. It opens the three `CRG+0xd4` gates (bits 0, 8
and 9), sets `CRG+0x124` bit 9, pulses bit 10 and checks the selector
before restoring the requested gates. A mismatch latches `rate_fault`
and closes the GPU gates. The earlier 60 suspended rate transitions passed
without faults. The installed stack also passed 72/72 loaded transitions
after S3 across four CPU and six GPU operating points. See row #06 in
[the board ledger](cm311-5-parity.md).

---

## Section 4: 100% Catch-All Sweep of Vendor Modules, `ioremap` Callers, Initcalls & MMIO

### 4.1 Exhaustive `ioremap` / `of_iomap` Caller Audit (`84` in `stock`, `129` in `802`)

Every non-generic caller of `ioremap`, `__arm_ioremap_caller`, `ioremap_wc`, `devm_ioremap*`, and `of_iomap` across both kernels was extracted and mapped to its physical address:

- **Static System/SoC Registration (`drv_sys_reg_init` at `stock@0x40b994`, `802@0x4921d4`)**: Maps exactly 5 blocks:
  1. `0xf8000000` (`0xf80` B) — `SYSCTRL` (`goke_sys`)
  2. `0xf8a20000` (`0x998` B) — `PERI_CTRL` (`goke_peri`, includes Tianlai `0xf8a20110`, SD0 LDO `0xf8a2011c`, USB2 PHY/OTG `0xf8a2012c`, SDIO detect `0xf8a20008`)
  3. `0xf8a21000` (`0x10c` B) — `IOShare` (`pinctrl@f8a21040` + eMMC `0xf8a21000..0x3f`)
  4. `0xf8a22000` (`0x48c` B) — `CRG` (`goke_crg`)
  5. `0xf8ab0000` (`0x1000` B, copies first 2048 B to RAM and `iounmap`s) — `OTP` (`otp@f8ab0000`)
- **Non-obvious `ioremap` callers individually verified by disassembly**:
  - `ao_drv_mmap` (`0x654fc0`): Does **not** call `ioremap`; its constants (`0xf8001000`, `0xf8a1ffff`, `0xf8a21000`, `0xf8aaffff`, `0xf8ab1000`, PFN `0xf8cd0..0xf8cd7`) form a security **address whitelist** restricting `/dev/gk_ao` `remap_pfn_range()` to `SYSCTRL`, `PERI_CTRL`, `OTP`, and `AIAO` (32 KiB).
  - `drv_gpio_i2c_init` (`0x4af4f4`): Software bit-banged I2C over standard PL061 GPIO banks (`g_gpio_i2c_phy_addr`: `0xf8b20000..0xf8b24000`, `0xf8004000`, `0xf8b26000..0xf8b28000`, plus an unused legacy table entry `0xf8b29000` for non-existent GPIO9).
  - `hal_debug_vsync_oe` (`0x7ab4c0`): Maps `0xf8ccc2a0` (4 B, VDP vsync status inside `0xf8cc0000`) before toggling HDMI PHY OE.
  - `usb_gadget_disconnect` (`0xa70fc8`): Maps `0xf8a2012c` (4 B, `PERI_USB_OTG`, clears bit 28) — already owned by `phy-hi3798mv310-usb2.c`.
  - `sdio_resume_reset_pin_ctrl` (`stock@0x7dbc84`, `802@0xb2fc28`): Maps `0xf8a20008` (SDIO card-detect/reset ctrl in `PERI_CTRL`) — already owned by `pwrseq-gk6323.c`.
  - `get_advca_support` (`0x4b0670`): Reads OTP `0xf8ab0128` (4 B, checks `0x6edbe953` / `0x2a13c812`).
  - `c51_suspend` (`0x4b1964`) / `c51_resume` (`0x4b1304`): Only when `get_advca_support() != 0`, reads `0xf8a90144` (`get_lpc_disable`, ADVCA block) and restores MCU lock on resume.
  - `sram_init` (`0x151282c`) & `load_pm_code_to_ram` (`0x4b18a8`): Map on-chip SRAM `0xffff2800` (10 KiB `gen_pool`) and `0xffff9000` (12 KiB DDR-wakeup check blob for vendor S3; Linux uses TF-A BL31 + PMOC 8051 S3 flow).
  - `temp_init` (`0x4b81a4`): Reads `CRG+0x10/0x14`, `DMC0+0x50` (`0xf8a38050`), `DMC1+0x108` (`0xf8a39108`), and maps `0xf8a23000` (PMC/TSENSOR) — all already integrated in `hisi_thermal.c` & `hi3798mv310-regulator.c`.
  - `gk_reset_init` / `gk_reset_probe`: Generic DT reset controller over `CRG` (`0xf8a22000`).
  - `set_scu_boot_addr` / `slave_cores_power_up`: Secondary CPU SMP bringup (`SYSCTRL` / `CRG` in 32-bit vendor kernel; Linux arm64 uses PSCI `smc` to BL31).
  - `adsp_ioremap`: **Zero callers** (dead helper).
  - **All 8 vendor `.ko` modules** (`ehci-platform.ko`, `ohci-platform.ko`, `gk_sdio_detect.ko`, `rtk_btusb.ko`, `rtl8822cs.ko`, `uwe5621_{bsp,bt,wifi}_sdio.ko`): Only standard EHCI/OHCI, `gk_sdio_detect.ko` (`0xf9a20008` -> physical `0xf8a20008` SDIO detect, handled by `pwrseq-gk6323.c`), and external USB/SDIO wireless dongle drivers. Zero hidden SoC MMIO.

### 4.2 Detailed Catch-All Subsystem Verifications

| Subsystem | Disassembly / Binary Evidence (`stock` & `802`) | Hardware Reality & Mainline Status |
|---|---|---|
| **`VBI` (`drv_vbi_*`, `sdate_vbi_*`)** | `802` `sdate_vbi_*` (`0x59d4b4..0x59d9a0`) accesses `get_vdp_reg() + 0xc000` = **`0xf8ccc000`** (VDP SDATE): `0xf8ccce20/24` TTX start/end PA, `0xf8ccce28` TTX mode (`[9:8]`) & ready (`[31]`), `0xf8ccce2c` CC line cfg, `0xf8ccce30` CC data, `0xf8ccce3c` WSS cfg (`[13:0]`/`[14]`), `0xf8ccce80/84/88` TTX IRQ mask/clr/status. | Real analog CVBS Teletext / Closed-Caption / WSS sub-feature inside VDP SDATE (`0xf8cc0000`). A routed connector exposes standard V4L2 sliced output through `histb-vdp-vbi.c`. |
| **`KeyLED` (`0xf8003000`, SPI 48)** | Absent in `stock` (0 syms); `802` `keyled_init_ct1642` (`0x8f2bbc`) maps `0xf8003000` (`0x1000`), IRQ 80 (SPI 48), 24 MHz clock. Both `keyled_ct1642` and `keyled_std` share SPI 48 in `virtdev`. | Linux 6.18 already implements `drivers/auxdisplay/gk6323-keyled.c` and DT node `keyled: display@f8003000`. CM311-5 only has 2 GPIO LEDs (GPIO5 lines 0 & 4), no 7-seg front panel -> `UNWIRED_ON_CM311_5`. |
| **`DDR Watchzone / Watchpoint`** | `0xf8a35000` & `0xf8a36000` (shared SPI 31) in `stock.dts`/`ref802.dts`, **0 driver symbols** in both `stock` and `802`. | Unused SoC DDR debug/watchpoint monitor IP -> `DOCUMENTED_OPTIONAL_IP`. |
| **`SD0` (`0xf9820000`, SPI 34) & `SDIO1` (`0xf9c40000`, SPI 86)** | Both in `stock.dts`/`ref802.dts` (`gkmciv300_*`, `CRG+0x9c`/`0x28c`, SD0 LDO `PERI+0x11c`, IOShare `0xf8a210c0`/`0xf8a21090`). | Both fully implemented in `gk6323v100c.dtsi` (`sdmmc0`, `sdio`, `sd0_io`, `pinctrl@f8a21040`, `dw_mmc-hi3798mv200.c`, `pwrseq-gk6323.c`). CM311-5 PCB has neither SD card slot nor SDIO Wi-Fi -> `UNWIRED_ON_CM311_5`. |
| **`FMC100` (`0xf9950000`, `0xfe200000`, SPI 54)** | `gkfmc100_*` (72 syms in both), `CRG+0x380[7:5]` mux + bit 0 gate. | Implemented in `spi-gk6323-fmc.c` + `gk6323v100c.dtsi` (`fmc: spi@f9950000`). CM311-5 boots from eMMC (`0xf9830000`) with no SPI/NAND flash populated -> `UNWIRED_ON_CM311_5`. |
| **`PDM` / `MCE` / `SYNC` / `ADEC` / `AENC` / `gkdbe` / `devfreq_gk` / `crtimer`** | Disassembled in `802`: `pdm_drv_mod_init` (boot param partition reader), `mce_drv_mod_init` (bootlogo/fastplay SW wrapper), `sync_drv_mod_init` (A/V PTS sync), `adec`/`aenc_drv_mod_init` (SW audio codec ioctl managers), `gkdbe_init` (DMA-BUF exporter), `devfreq_gk_init` (SW devfreq governor), `crtimer_probe` (`0x48d518`: `"copy,crtimer"` pure SW RTC using `current_kernel_time64` + `delayed_work`, zero HW registers). | All 8 are pure software kernel modules with zero dedicated silicon -> `SW_ONLY_NO_HW`. |
| **`JPGE` (SPI 102 in `virtdev`)** | `JPGE_DRV_Suspend`/`Resume` in both `stock` (`0x56226c`) and `802` (`0x5f2948`) call `DRV_JPEG_ResetReg`/`OffClock` on **JPGD** (`CRG+0x7c`). Zero `0xf8c9xxxx` references in either binary. | Hardware JPEG encoder is **absent on GK6323V100C** (`SW_ONLY_NO_HW` / absent IP). |
| **`SCI0 / SCI1` (SPI 36/37 in `virtdev`)** | **0 driver symbols** in both `stock` & `802`; no MMIO base or clock confirmed in either binary. Only `/dev/gk_sci` Android sepolicy string exists. | SmartCard interfaces absent/unconfigured in vendor images and unwired on CM311-5 (no SmartCard slot) -> `UNWIRED_ON_CM311_5` (`DOCUMENTED_OPTIONAL_IP`). |
| **`SPI0 / SSP` (`0xf8b1a000`, SPI 45)** | Standard ARM PL022 (`arm,pl022`, `CRG+0x70` gate 0 / reset 1, 100 MHz, 2 CS); 0 vendor PL022 symbols in `stock`/`802`. | DT node `spi0: spi@f8b1a000` already in `gk6323v100c.dtsi` (`disabled`, `CONFIG_SPI_PL022` off on CM311-5 because no SPI slave is wired) -> `UNWIRED_ON_CM311_5`. |
| **`UART0/2/3`, `I2C0/1/2`, `GPIO0..8`, `SP804`, `SP805`, `PWM1`, `TSENSOR`** | `UART1` (`0xf8b01000`) is absent in silicon/DTS; `UART0` (console) & `UART2` (RTL8761B BT) enabled; `UART3`, `I2C0..2`, `GPIO0..3,6..8`, `SP804` present in DTSI and built in Linux 6.18. `GPIO4` (BT en), `GPIO5` (AON red/green LEDs), `SP805 WDT`, `PWM1` (`0xf8a2301c`), `TSENSOR` (`0xf8a23028`) enabled and active. | Active CM311-5 peripherals are `IMPLEMENTED_FULL`; unwired `UART3`, `I2C0..2`, `GPIO0..3/6..8` are `UNWIRED_ON_CM311_5` (drivers built & DT nodes ready); `SP804` is `DOCUMENTED_OPTIONAL_IP` (driver built, ARMv8 arch timer active). |
| **`Crypto Table` (`stock@0x1653c08`, `802@0x16598e4`), `CA/KLAD`, `OTP`, `TRNG`, `RSA`, `SM2`** | Exact 20-slot HW table identical in `stock` & `802`:<br>• `[0,2 SEC]` `cipher` (`0xf9a00000`, SPI 126)<br>• `[3 SEC]` `rsa` (`0xf9a30000`, `0x1000`, CRG `0xf8a80060` gate=16 rst=15, SPI 79, ver `0x90:0x20160907`) — **SEC-only**; NS Linux `rsa_no_padding@0x601a6c` uses SW `mbedtls_rsa_private`/`public`<br>• `[5 SEC]` `trng` (`0xf8005200`, `0x100`, NS-readable via `histb-rng.c`)<br>• `[6 SEC]` `sm2` (`0xf9a38000`, `0x1000`, CRG `0xf8a80060` gate=12 rst=9, SPI 157, ver `0x88:0x9`) — **SEC-only**<br>• `[10,12 NS]` `multicipher` (`0xf9a00000`, `0x4000`, CRG `0xf8a223c0` gate=0 rst=4, SPI 75) — **NS Linux** (`gk6323-multicipher-{core,symc,hash}.c`: AES/3DES/SM4 + SHA1..512/SM3; single DES opt-in, DMAengine copy available)<br>• `ADVCA / KLAD` (`0xf8a90000`, CRG `0xf8a220c0`) & `OTP` write/CA fuses (`0xf8ab0000`) & `SecInvokeirq` (SPI 146) & `vdec_*_safe` / `mmu_vdh_safe` (SPIs 105, 106, 136, 138, 148): TrustZone/OP-TEE secure world. | `Multicipher`, `TRNG`, and non-secure `OTP` reads (`hi3798mv310-otp.c`) are **`IMPLEMENTED_FULL`**. `RSA` (`0xf9a30000`), `SM2` (`0xf9a38000`), `ADVCA/KLAD` (`0xf8a90000`), `cipher` secure channels (SPI 126), `SecInvokeirq` (SPI 146), and secure VDH/SCD/SMMU channels are **`TRUSTZONE_LOCKED`**. |
| **`gsf0` (SPI 71) & `pastc` (SPI 150)** | Listed only in `virtdev` `interrupt-names`. **ZERO driver symbols** and **ZERO MMIO bases** in either `stock` or `802`. | Absent / unused SoC interrupt lines -> `DOCUMENTED_OPTIONAL_IP`. |

---

## Section 5. GK6323V100C blocks identified in the reviewed firmware

The table classifies blocks, MMIO ranges, `virtdev` SPIs and vendor subsystems identified in `stock`, `802` and `gk6323v100c.dtsi` using six dispositions (with `PARTIAL` noted in row 40 for the unused non-MCU HDCP 1.4 sub-block inside HDMI TX).
- `IMPLEMENTED_FULL`
- `REAL_GAP_TO_FIX`
- `DOCUMENTED_OPTIONAL_IP`
- `SW_ONLY_NO_HW`
- `UNWIRED_ON_CM311_5`
- `TRUSTZONE_LOCKED`

| # | Hardware Block / Subsystem | Physical MMIO Base (Size) | GIC SPI / IRQ | Linux 6.18 Driver / DTS Node | Disposition | Evidence / Notes |
|---|---|---|---|---|---|---|
| 1 | **ARM Cortex-A55 Quad + PSCI + Arch Timer + PMU** | CPU sysregs | PPI 13/14, SPI 8–11 | `psci`, `armv8-timer`, `arm,cortex-a55-pmu`, `cpufreq-dt` | `IMPLEMENTED_FULL` | 400–1200 MHz CPU OPPs + IPA cooling active |
| 2 | **GICv3 Interrupt Controller** | `0xf1000000` (`0x10000`), `0xf1040000` (`0x80000`) | — | `drivers/irqchip/irq-gic-v3.c` | `IMPLEMENTED_FULL` | Full distributor + redistributor |
| 3 | **SYSCTRL (Always-On Syscon)** | `0xf8000000` (`0x1000`) | — | `goke_sys` (`syscon`), `hi3798mv310-regulator.c`, `hisi_thermal.c` | `IMPLEMENTED_FULL` | Includes `SC_GENM*`, `SC_GENY*`, IR power `+0x48` |
| 4 | **IR Receiver (`ir_std`/`ir_s2`)** | `0xf8001000` (`0x1000`) | SPI 47 | `drivers/media/rc/ir-hix5hd2.c` (`ir@f8001000`) | `IMPLEMENTED_FULL` | S3 reset + `rc-cm311` keymap active |
| 5 | **KeyLED Front Panel (`ct1642`/`std`)** | `0xf8003000` (`0x1000`) | SPI 48 | `drivers/auxdisplay/gk6323-keyled.c` (`display@f8003000`) | `UNWIRED_ON_CM311_5` | Driver + DTSI complete; CM311-5 has only 2 GPIO LEDs |
| 6 | **GPIO5 (Always-On PL061)** | `0xf8004000` (`0x1000`) | SPI 113 | `drivers/gpio/gpio-pl061.c` (`gpio@f8004000`) | `IMPLEMENTED_FULL` | Line 0 red LED, line 4 green LED |
| 7 | **Hardware TRNG** | `0xf8005200` (`0x100`) | — | `drivers/char/hw_random/histb-rng.c` (`rng@f8005200`) | `IMPLEMENTED_FULL` | S3 resume + 0/`0xffffffff` retry guard |
| 8 | **PMOC 8051 MCU + RTC Mailbox** | `0xf8400000` (`0x8000`), `0xf8407000` (`0x1000`), `0xf840f000` | — | `rtc-gk6323-pmoc.c` (`rtc@f8407000`) + BL31 S3 firmware | `IMPLEMENTED_FULL` | True S3 standby, IR/CEC/alarm wakeup active |
| 9 | **PERI_CTRL Syscon** | `0xf8a20000` (`0x1000`) | — | `goke_peri` (`syscon`) | `IMPLEMENTED_FULL` | Houses Tianlai (`+0x110`), SD0 LDO (`+0x11c`), USB OTG (`+0x12c`), SDIO det (`+0x008`) |
| 10 | **Tianlai V730 Internal Audio DAC** | `0xf8a20110` (in `PERI_CTRL`) | — | `sound/soc/codecs/hi3798cv200-tianlai.c` (`tianlai`) | `IMPLEMENTED_FULL` | Analog AV DAC playback active (no HW ADC in silicon) |
| 11 | **IOShare Pin Controller** | `0xf8a21000` (`0x40` eMMC) + `0xf8a21040` (`0xcc` pinctrl) | — | `pinctrl-single` + `dw_mmc-hi3798mv200.c` | `IMPLEMENTED_FULL` | Full S3 save/restore for eMMC & IOShare pads |
| 12 | **CRG Clock & Reset Controller** | `0xf8a22000` (`0x400`) | — | `drivers/clk/hisilicon/crg-hi3798mv310.c` (`goke_crg`) | `IMPLEMENTED_FULL` | Includes `CRG+0xd4` gate guard in `mv310_gpu_set_rate()` when Lima is runtime-suspended (see §3.1) |
| 13 | **PWM1 Shared CPU/GPU/Core Regulator** | `0xf8a2301c` (`0x4`) | — | `drivers/regulator/hi3798mv310-regulator.c` | `IMPLEMENTED_FULL` | Dual-band HPM, OTP trims, `SC_GENM13` low-temp `+50 mV`, LPDDR4 rules |
| 14 | **TSENSOR Thermal Sensor & IPA** | `0xf8a23028` (`0x18`) | — | `drivers/thermal/hisi_thermal.c` (`thermal-sensor@f8a23028`) | `IMPLEMENTED_FULL` | 95/105/120 °C IPA trips, `SC_GENM13` updates, DMC0/1 thermal hooks |
| 15 | **SP804 5-Channel Vendor Timer** | `0xf8a29000`–`0xf8a2b020` (5×`0x20`) | SPI 26, 59, 27, 60 | `drivers/clocksource/timer-hi3798cv200.c` (`disabled`) | `DOCUMENTED_OPTIONAL_IP` | Driver built & DTSI present; ARMv8 arch timer is active |
| 16 | **SP805 Watchdog** | `0xf8a2c000` (`0x1000`) | — | `drivers/watchdog/sp805_wdt.c` (`watchdog@f8a2c000`) | `IMPLEMENTED_FULL` | Enabled with `GK6323_CLK_WDT0` & `CRG+0x178[4]` reset |
| 17 | **DDR Watchzone & Watchpoint** | `0xf8a35000` (`0x1000`), `0xf8a36000` (`0x1000`) | SPI 31 (shared) | None | `DOCUMENTED_OPTIONAL_IP` | Zero driver symbols in both `stock` & `802`; unused DDR debug monitor |
| 18 | **DMC0 / DMC1 DDR Controllers** | `0xf8a38000` (`0x200`), `0xf8a39000` (`0x200`) | — | `dmc0`/`dmc1` (`syscon`) | `IMPLEMENTED_FULL` | Read by `hi3798mv310-regulator.c` (`+0x50`) & `hisi_thermal.c` (`+0x108`); init in BL2/boot |
| 19 | **Secure Crypto CRG (`0xf8a80060`)** | `0xf8a80060` | — | Secure World only | `TRUSTZONE_LOCKED` | Gates/resets SEC-only RSA (`[16,15]`) and SM2 (`[12,9]`) |
| 20 | **ADVCA / KLAD Keyladder** | `0xf8a90000` (`0x1000`) | — | Secure World / CA only | `TRUSTZONE_LOCKED` | Conditional-access keyladder (`CRG+0xc0`); `0xf8a90144` only used on ADVCA-fused boards |
| 21 | **OTP eFuse Controller (NS Read)** | `0xf8ab0000` (`0x24`, `+0x178`) | — | `drivers/nvmem/hi3798mv310-otp.c` (`efuse@f8ab0000`) | `IMPLEMENTED_FULL` | Non-secure calibration/trim reads implemented; fuse programming is `TRUSTZONE_LOCKED` |
| 22 | **UART0 (Console) & UART2 (BT)** | `0xf8b00000`, `0xf8b02000` (`0x1000`) | SPI 49, 51 | `drivers/tty/serial/amba-pl011.c` | `IMPLEMENTED_FULL` | Console (`serial0`) & RTL8761B Bluetooth (`serial1`) active |
| 23 | **UART3** | `0xf8b03000` (`0x1000`) | SPI 52 | `amba-pl011.c` (`serial@f8b03000`, `disabled`) | `UNWIRED_ON_CM311_5` | Driver built & DTSI ready; UART1 (`0xf8b01000`) does not exist in silicon |
| 24 | **I2C0 / I2C1 / I2C2** | `0xf8b10000`–`0xf8b12000` (3×`0x1000`) | SPI 38, 39, 40 | `drivers/i2c/busses/i2c-hix5hd2.c` (`disabled`) | `UNWIRED_ON_CM311_5` | Driver built with GK6323 arb-loss bit 1 fix & DTSI ready; no I2C peripherals on CM311-5 |
| 25 | **SCI0 / SCI1 SmartCard** | Unconfirmed (CV200 ref `0xf8b18000`) | SPI 36, 37 | None for GK6323 | `UNWIRED_ON_CM311_5` | Zero driver symbols in `stock`/`802`; no SmartCard slot on CM311-5 (`DOCUMENTED_OPTIONAL_IP`) |
| 26 | **SPI0 / SSP (ARM PL022)** | `0xf8b1a000` (`0x1000`) | SPI 45 | `drivers/spi/spi-pl022.c` (`spi@f8b1a000`, `disabled`) | `UNWIRED_ON_CM311_5` | DTSI node present (`CRG+0x70`); `CONFIG_SPI_PL022` off as no SPI device on CM311-5 |
| 27 | **GPIO4 (PL061)** | `0xf8b24000` (`0x1000`) | SPI 112 | `gpio-pl061.c` (`gpio@f8b24000`) | `IMPLEMENTED_FULL` | Line 2 RTL8761B BT enable |
| 28 | **GPIO0–3, GPIO6–8 (PL061)** | `0xf8b20000`–`0xf8b23000`, `0xf8b26000`–`0xf8b28000` | SPI 108–111, 114–116 | `gpio-pl061.c` (`disabled`) | `UNWIRED_ON_CM311_5` | Driver built & all 7 DTSI nodes ready; unused on CM311-5 |
| 29 | **TDE / GFX2D / HWC 2D Engine + SMMU** | `0xf8c10000` (`0x10000`, incl. `0x04fc`, `0x4000`, `0xf000`) | SPI 91 (`tde`/`gfx2d`) | `drivers/media/platform/hisilicon/gk-tde-{core,2d,clut,hwc,v4l2}.c` (`blitter@f8c10000`) | `IMPLEMENTED_FULL` | Single shared silicon block; V4L2 M2M + 256px slice chaining + 11 `GK2D` ops + opt-in 7-layer HWC (`GKCP`/`GKCM`/`GKPL` v1–v5) + runtime/S3 PM implemented |
| 30 | **VDEC (VDH/PXP/BPD/SCD/MDMA0/SMMU)** | `0xf8c30000`, `0xf8c3a000`, `0xf8c3d000` | SPI 95, 104, 137, 139, 149 | `gk-vdec` (`video-decoder@f8c30000`) | `IMPLEMENTED_FULL` | Full S3 PM + SMMU + VDH glue; secure VDH/SCD/BPD/SMMU SPIs (105, 106, 136, 138, 148) are `TRUSTZONE_LOCKED` |
| 31 | **JPGD JPEG Decoder + SMMU** | `0xf8c40000` (`0x10000`, SMMU `0xf8c4f000`) | SPI 97 | `histb-jpgd` (`jpeg-decoder@f8c40000`) | `IMPLEMENTED_FULL` | Enabled on CM311-5 |
| 32 | **PNG Decoder + SMMU** | `0xf8c70000` (`0x10000`, SMMU `0xf8c7f000`) | SPI 96 | `histb-png` (`png-decoder@f8c70000`) | `IMPLEMENTED_FULL` | Enabled on CM311-5 |
| 33 | **VENC Video Encoder + SMMU** | `0xf8c80000` (`0x10000`, SMMU `0xf8c8f000`) | SPI 101 | `histb-venc` (`video-codec@f8c80000`) | `IMPLEMENTED_FULL` | Enabled on CM311-5 (240 MHz core) |
| 34 | **JPGE JPEG Encoder** | None (`0xf8c9xxxx` absent) | SPI 102 (`virtdev`) | None | `SW_ONLY_NO_HW` | Absent in GK6323V100C silicon (`JPGE_DRV_Suspend/Resume` actually operate on JPGD `CRG+0x7c`) |
| 35 | **VPSS Video Post-Processor + SMMU** | `0xf8cb0000` (`0x10000`, SMMU `0xf8cbf000`) | SPI 93 | `histb-vpss` (`video-post-processing@f8cb0000`) | `IMPLEMENTED_FULL` | Split-MCDI, active 1..4-record strip IFMD (5-slot trace window), 2-node 90°/270° rotation, solo DMA, SMMU fault, S3 PM |
| 36 | **VDP Display + SDATE/CVBS + VDAC + SMMU** | `0xf8cc0000` (`0x10000`, SMMU `0xf8cce000`) | SPI 90 | `histb-vdp` (`display-controller@f8cc0000`) | `IMPLEMENTED_FULL` | HDMI + CVBS DRM pipeline, HDR, S3 PM |
| 37 | **VBI (CVBS Teletext / CC / WSS)** | `0xf8ccce20`–`0xf8ccce88` (inside VDP SDATE) | SPI 90 (shared) | `histb-vdp-vbi.c` | `IMPLEMENTED_FULL` | Digital SDATE exercised in RAM. Board endpoint and analog waveform remain unverified. |
| 38 | **AIAO Audio TX (I2S + S/PDIF -> HDMI)** | `0xf8cd0000` (`0x10000`: `+0x140/180`, `+0x2000..7fff`) | SPI 84 | `sound/soc/hisilicon/hi3798cv200-aiao-{core,hw}.c` | `IMPLEMENTED_FULL` | GK6323 playback DAI 0 (Tianlai I2S) & DAI 2 (2-ch S/PDIF TX0 -> HDMI/IEC61937), S3 PM; DAI 1 multichannel HDMI I2S is disabled (`hdmi_multichannel=false`, `-ENODEV`, matching `cm311-5-parity.md` `#24`) |
| 39 | **AIAO Audio RX (`AI` / `I2S0` Capture)** | `0xf8cd0100`–`0x013f`, `0xf8cd1000`–`0x17ff` | SPI 84 (`[7:0]`) | `hi3798cv200-aiao` DAI 3, tested with a temporary ASoC link | `UNWIRED_ON_CM311_5` | Real RX0 (`I2S0`) silicon inside `0xf8cd0000` (other RX ports rejected by `ai_check_param`); no wired microphone, line input or ARC on CM311-5 |
| 40 | **HDMI 2.0 TX + PHY + CEC + HDCP 2.2 MCU (non-MCU HDCP 1.4 unprovisioned)** | `0xf8ce0000`, `0xf8cf0000`–`0xf8cfc400`, `0xf8d30000` | SPI 88, 147 | `histb-hdmi-mv310` (`hdmi@f8ce0000`) | `IMPLEMENTED_FULL (TX/PHY/CEC/HDCP 2.2 MCU)` / `PARTIAL (no HDCP 1.4 non-MCU driver; unprovisioned on CM311-5)` | SCDC, CEC wake, HDMI 2.0 clock order, S3 PM; HDCP 2.2 8051 MCU (`0xf8cf0000`/`8000`/`c000`) loads in-tree `boards/goke/gk6323v100c/firmware/gk6323-hdcp22-mcu-8051.bin` (`17,668` B, `529de43b...`, staged automatically by `rootfs/assemble_p5.py`) via `request_firmware` and is live-verified at 4K60 SDR/HDR10 and across S3 wake, while the separate non-MCU `0xf8ce2000` HDCP 1.4 block (`tx_mcu_srst_req=1`) is unprovisioned on CM311-5 (`CA:0, TEE:0`, empty `p6 securestore`) and has no GK6323 Linux driver implementation (register atlas & boundary in `#47`) |
| 41 | **Mali-450 MP2 GPU** | `0xf9200000` (`0x20000`) | SPI 94 (×8) | `drivers/gpu/drm/lima/` (`gpu@f9200000`) | `IMPLEMENTED_FULL` | Full Lima + devfreq + IPA cooling + S3 PM; CRG `mv310_gpu_set_rate` gate guard tracked in row #12 |
| 42 | **SD0 Host (`gkmciv200.SD`) + SD0 LDO** | `0xf9820000` (`0x1000`) + `PERI+0x11c` | SPI 34 | `dw_mmc-hi3798mv200.c` (`mmc@f9820000`, `disabled`) | `UNWIRED_ON_CM311_5` | Full driver, pinctrl & 3.3/1.8 V regulator in DTSI; no SD slot on CM311-5 |
| 43 | **eMMC Host (`gkmciv200.MMC`)** | `0xf9830000` (`0x1000`) + `0xf8a21000` (`0x40`) | SPI 35 | `dw_mmc-hi3798mv200.c` (`mmc@f9830000`) | `IMPLEMENTED_FULL` | HS400 8-bit, SAP DLL, IOShare S3 restore, reboot `RST_n` |
| 44 | **USB 2.0 PHY + OHCI + EHCI + DWC2 UDC** | `0xf9865000`, `0xf9866000`, `0xf9960000`, `0xf9880000`, `0xf9890000`, `0xf98c0000` | SPI 67, 66, 68 | `phy-hi3798mv310-usb2.c`, `ohci/ehci-platform`, `dwc2` | `IMPLEMENTED_FULL` | Role switch, S3 PHY restore, DWC2 L2 power-loss recovery active |
| 45 | **FMC100 Flash Controller** | `0xf9950000` (`0x100`), `0xfe200000` (`0x2176`) | SPI 54 | `spi-gk6323-fmc.c` (`spi@f9950000`, `disabled`) | `UNWIRED_ON_CM311_5` | SPI-NOR/SPI-NAND PIO driver + S3 PM implemented; CM311-5 uses eMMC |
| 46 | **Multicipher (SYMC + HASH, NS)** | `0xf9a00000` (`0x4000`) | SPI 75 | `drivers/crypto/hisilicon/gk6323-multicipher-{core,symc,hash}.c` | `IMPLEMENTED_FULL` | 18 algs: AES/3DES/SM4 + SHA1..512/SM3 (single DES requires the legacy configuration, copy mode uses DMAengine); secure channels (SPI 126) are `TRUSTZONE_LOCKED` |
| 47 | **Hardware RSA Engine** | `0xf9a30000` (`0x1000`) | SPI 79 | None (SEC-only; NS uses SW RSA) | `TRUSTZONE_LOCKED` | Crypto table slot 3 (`SEC`), CRG `0xf8a80060[16,15]`; NS Linux uses SW `mbedtls_rsa_*` |
| 48 | **Hardware SM2 Engine** | `0xf9a38000` (`0x1000`) | SPI 157 | None (SEC-only) | `TRUSTZONE_LOCKED` | Crypto table slot 6 (`SEC`), CRG `0xf8a80060[12,9]`, ver `0x88:0x9` |
| 49 | **DVB Demux (DMX)** | `0xf9c00000` (`0x10000`) | SPI 82 | `histb-dmx` on `demux@f9c00000` | Memory input verified. External pins unwired. | [DVB DVR replay](media-vdec-vpss-dmx-crypto.md#memory-input-on-gk6323) uses IP port 0, hardware PID filters and recording queues. No tuner is fitted. |
| 50 | **FEMAC Ethernet + Internal FEPHY** | `0xf9c30000` (`0x4000`) | SPI 72 | `drivers/net/ethernet/hisilicon/hisi_femac.c` | `IMPLEMENTED_FULL` | Internal PHY@2, OTP trim, suspend/isolate active |
| 51 | **SDIO1 Host (Wi-Fi)** | `0xf9c40000` (`0x1000`) + `PERI+0x008` | SPI 86 | `dw_mmc-hi3798mv200.c` + `pwrseq-gk6323.c` (`disabled` on CM311-5) | `UNWIRED_ON_CM311_5` | CM311-5 has no SDIO Wi-Fi chip |
| 52 | **On-Chip SRAM (S3 Scratch / Pool)** | `0xffff2800` (`0x2800`), `0xffff9000` (`0x3000`) | — | Owned by BL31 / PMOC S3 firmware | `DOCUMENTED_OPTIONAL_IP` | Vendor `sram_init` & `load_pm_code_to_ram`; Linux S3 handled cleanly by BL31 |
| 53 | **`gsf0` & `pastc` (`virtdev` IRQs)** | None found | SPI 71, 150 | None | `DOCUMENTED_OPTIONAL_IP` | Zero driver symbols or MMIO bases in both `stock` & `802` |
| 54 | **`SecInvokeirq` (OP-TEE / TZ)** | SMC / Secure RAM | SPI 146 | Secure World (BL31/OP-TEE) | `TRUSTZONE_LOCKED` | Secure world interrupt |
| 55 | **Vendor Pure-SW Modules (`ADSP/AOE`, `PDM`, `MCE`, `SYNC`, `ADEC`, `AENC`, `crtimer`, `gkdbe`, `devfreq_gk`, `gpio_i2c`)** | None (DRAM / existing GPIOs) | None | Replaced by standard Linux subsystems | `SW_ONLY_NO_HW` | Disassembly confirmed zero dedicated silicon MMIO across all 10 modules |

---

## Summary of Actionable Findings

- **Driver finding.** The GPU gate fix identified by this review is implemented in source.
  - **Resolved — `drivers/clk/hisilicon/crg-hi3798mv310.c` (`mv310_gpu_set_rate`)**: Temporarily enables `CRG+0xd4` (`BIT(0)|BIT(8)|BIT(9)`) around the `CRG+0x124` (`BIT(9)` + rising `BIT(10)`) GPU clock-mux latch when called while Lima is runtime-suspended (e.g., thermal IPA `devfreq_cooling` or sysfs `min_freq`/`max_freq`), restores `CRG+0xd4` afterward, and keeps `gpu->rate_fault` sticky (`-EIO` in both `mv310_gpu_enable()` and `mv310_gpu_set_rate()`) if a latch failure ever occurs.
- **Classified entries in the reviewed images.** `GFX2D/HWC` (`0xf8c10000` = TDE), `ADSP/AOE` (SW-only ARM thread), `AI/AIAO RX` (`I2S0`-only, unwired on CM311-5), `Mali-450` (full parity, including the resolved `mv310_gpu_set_rate` gate guard and sticky fault latch), `VBI` (VDP SDATE sub-block), `KeyLED`, `DDR watchzone/watchpoint`, `SD0/SDIO1`, `FMC100`, `SPI0`, `SCI0/1`, `JPGE` (absent), `CA/KLAD/RSA/SM2` (TrustZone-locked), and all 10 pure-SW vendor modules are covered by the disassembly review. Indirect accesses and hardware absent from these firmware references remain outside the census. Total silicon coverage is undetermined.
