# GK6323V100C Closed-Loop Hardware AVS & HPM/PMC Voltage Management — Reverse Engineering Audit

**Audit Date:** 2026-12-23  
**Scope:** Strictly read-only ARMv7/AArch64/8051 disassembly and source audit of vendor `802` (`android`) and retail `stock` (`MV033V02`) kernels, bootloader/ATF/C51 artifacts, and Linux 6.18 `drivers/regulator/hi3798mv310-regulator.c` + `drivers/clk/hisilicon/crg-hi3798mv310.c` + `drivers/thermal/hisi_thermal.c`.

---

## 1. Executive Summary & Headline Verdict

> **HEADLINE DISCOVERY: Closed-loop AVS (both hardware autonomous and software polling) is COMPLETELY DISABLED in BOTH vendor kernels (`802` and `stock`) as well as in BootROM/SPL (`aux`), BL31 (`bl31.bin`), Fastboot (`fastboot.ub` / `fastboot.bin`), and the C51 standby MCU (`g_c51_code`).**

This directly overturned the original pre-audit comment in `hi3798mv310-regulator.c` (*"Vendor firmware runs closed-loop hardware AVS on top of raw HPM curves..."*, now corrected at `hi3798mv310-regulator.c:47-55`). Every piece of disassembly evidence proves:

1. **Hardware AVS is explicitly short-circuited in `802`'s `cpu_avs_enable()` (`0x4b6908`):**
   - Passing `enable == 1` hits `cmp r5, #1; beq 0x4b69b8` (`0x4b6940..0x4b6944`) and **immediately returns** without writing any PMC register, without setting `g_cpu_avs_enable = 1`, and even without reaching `HI_FUNC_EXIT()` (line 370). A 24-line source gap (lines 344–367) exists where Goke gated off hardware AVS with an early `if (enable == 1) return;`.
   - Passing `enable != 1` (i.e. `0`) clears `PMC+0x368[0]` (`0xf8a23368`) and `PMC+0x37c[0]` (`0xf8a2337c`) and stores `g_cpu_avs_enable = 0`.
   - `g_cpu_avs_enable` (`0x01735a2c`, VA `0xc173da2c`) resides in zero-initialized `.bss` (`__bss_start = 0x016bd000`) and is **never written to `1` anywhere** in the entire 23.8 MB `802` image.
   - Even `device_scale()` (`0x4b717c`) **never calls `cpu_avs_enable(saved)`** on frequency-up or frequency-down transitions (only on `new_freq == old_freq`, where `saved` is always `0`).
2. **There is NO software HPM/AVS polling loop anywhere in `802` or `stock`:**
   - The only kthread in `802` PMOC is `temp_control_thread` (`"temperature_control"`, `0x4b7be4`), which reads Tsensor (`PMC+0x28..0x3c`) every 100 ms (20 ms when hot) and **never reads any HPM register**.
   - Zero timers, delayed works, or IRQs poll HPM in PMOC, regulator, or Mali.
   - Zero instructions in the entire `802` or `stock` kernel ever read HPM sample/status registers (`PMC+0x7c`, `+0x80`, `+0x5c..+0x74`, `+0x88..+0x98`).
   - GPU AVS is also non-existent: `GPUProcWrite` (`0x8e66cc`) carries copy-pasted help text mentioning `echo avs on/off > /proc/goke/msp/pm_gpu`, but its parser (`0x8e67e4..0x8e6860`) does not even match `"avs"`.
3. **Architecture of the dormant silicon AVS block (`PMC+0x78`, `+0x84`, `+0x368`, `+0x37c`):**
   - `device_scale()`'s inlined `cpu_init_hpm()` (`0x4b72d4..0x4b7398`, `0x4b7560..0x4b759c`) proves the underlying silicon block is a **pure hardware autonomous HPM-to-PWM closed-loop controller** (`hpm_div`, `hpm_monitor_en`, `hpm_en`, `hpm_uplimit = target + 6`, `hpm_lowlimit = target`, `PMC+0x368` config + bit 0 enable, `PMC+0x37c` bit 0 enable).
   - However, `802` **never initializes** any hardware AVS voltage min/max clamp, step-size, or PWM channel-routing registers (`PMC+0x36c..0x378`, `+0x380..0x38c` are completely untouched across `802`, `stock`, `aux`, `bl31`, `fastboot`, and `c51`). Enabling `PMC+0x368[0]`/`0x37c[0]` on a shared `VDD_CPU+GPU+CORE` PWM1 rail would bypass software arbitration and risk immediate brownout or rail collapse.
4. **Why `802` Android did NOT brown out `VDD_CORE` while Linux 6.18 did (before commit `f9d54419e660`):**
   - `802`'s embedded `IKCONFIG` sets **`CONFIG_CPU_FREQ_DEFAULT_GOV_USERSPACE=y`**, and `vendor802/etc/init/hw/init.kunlun.rc` lines 72–76 have all `scaling_governor` / `scaling_max_freq` writes **commented out**.
   - At boot, BootROM `.reg` (`section 0x000f`) initializes APLL to **`800 MHz`** (`CRG+0x00=0x12aaaaaa, +0x04=0x1042, +0x48=0x700`) and PWM1 (`0xf8a2301c`) to `0x006900dd` (`1010 mV`, `SC_GENM6=0x044c0000`), after which the 48 KiB `Auxcode` measures per-die HPM into `SC_GENM6[9:0]` and trims PWM1 to `boot_mv` (`900 mV` = `0x009500dd` on this CM311-5 die); `gk_regulator_probe` (`0x48c0ac..0x48c0ec`) seeds **both** `g_voltage[0]` (GPU vote) and `g_voltage[1]` (CPU vote) to `boot_mv`, and `802`'s `mpu_init_clocks()` subsequently switches CPU to `1200 MHz` while `userspace` governor keeps CPU pinned there (`g_voltage[1] >= boot_mv`) during normal operation—acting as an implicit `VDD_CORE` floor inside `gk_regulator_set_voltage`'s `max(g_voltage[0], g_voltage[1])` even when Mali devfreq (`mali_dvfs_enable = 1`) scales GPU down to 200–540 MHz.
   - Linux 6.18 actively runs dynamic cpufreq down to 400/600/800 MHz *and* Lima devfreq down to <=540 MHz under 2560x1440@60Hz VDP/HDMI 2.0 load, which dropped **both** votes to the raw <=800 MHz HPM curve (~950 mV). Keeping `core_floor_uv = boot_uv` in Linux 6.18 reproduces the exact de-facto floor that `802` relies on!
5. **Engineering Recommendation for Linux 6.18 (Implemented):**
   - **DO NOT enable closed-loop hardware AVS** (`PMC+0x368[0]`/`0x37c[0]`) and **DO NOT build a software HPM-polling AVS loop**. Keep the open-loop static HPM calibration + `core_floor_uv = boot_uv` + conservative open-loop margin + temperature-invariant OPP / `clk_notifier` / S3 FIFO early-resume contracts in `hi3798mv310-regulator.c` (with the factual vendor-behavior comment now in place at lines 47–55).

---

## 2. Input Binary Provenance & Address Mapping

| Artifact | Size (bytes) | SHA256 (prefix) | Kernel Banner | VA Base (`_text`) | Symbols | `.bss` Range |
|---|---:|---|---|---|---|---|
| `802` (`ref/android`, from `update.zip:boot.img` LZ4) | 23,842,816 | `faf6c705c176dc9b` | `Linux 4.9.118_gk6323v100c (jenkins@cmcc) gcc 7.5.0 #2 SMP PREEMPT Mon Aug 7 22:21:31 CST 2023` | `0xc0008000` (`VMSPLIT_3G`) | 114,930 | `0x016bd000..0x019a71dc` |
| `stock` (`ref/stock`, CM311-5 retail `MV033V02`) | 23,629,824 | `2452f4cf6ff67da1` | `Linux 4.9.118_gk6323v100c (umMTestOne@ubuntu) gcc 7.5.0 #1 SMP Fri Sep 16 17:57:31 CST 2022` | `0xa0008000` (`VMSPLIT_2G`) | 69,341 | `0x01689000..0x018fd624` |
| `recovery.img` (XZ zImage payload @ `0x60b5`) | 23,629,824 | `0a33916628fce932` | `Linux 4.9.118_gk6323v100c (umMTestOne@ubuntu) gcc 7.5.0 #1 SMP Wed Dec 1 16:49:58 CST 2021` | `0xa0008000` | — | Matches `stock` layout |

- **Symbol file addressing:** Both `android.sym` and `stock.sym` store **file offsets from `_text`** (i.e. `VA = base + sym_offset`, verified against `vector_rst`: `0xc0008000 + 0x3ffe9004 = 0xffff1004` in `802`; `0xa0008000 + 0x5ffe9004 = 0xffff1004` in `stock`, and confirmed by `kallsyms_relative_base` in both binaries).
- **`802` Embedded `IKCONFIG` highlights:**
  - `CONFIG_HZ=1000` (`UDELAY_MULT = 0x10624d = 1,073,741`)
  - `CONFIG_CPU_FREQ=y`, **`CONFIG_CPU_FREQ_DEFAULT_GOV_USERSPACE=y`**
  - `CONFIG_REGULATOR=y`, `CONFIG_REGULATOR_GK6323V100C=y`, `CONFIG_PM_DEVFREQ=y`, `CONFIG_DEVFREQ_GOV_GPU_ONDEMAND=y`
  - `# CONFIG_POWER_AVS is not set`
- **Why `stock.sym` has `g_hpm` (`0x016cd014`) and ZERO `cpu_avs` / `pmoc` symbols:**
  1. `g_hpm` in `stock.sym` (`0x016cd014`, VA `0xa16d5014` = `g_iomem_pwm + 0x1c`) belongs to the **built-in `gk_regulator` driver (`CONFIG_REGULATOR_GK6323V100C`)**, NOT PMOC! It is identical to `802`'s `g_hpm` at `0x0171c02c` (`g_iomem_pwm + 0x1c`) and stores `SC_GENM6[9:0]` (static corner HPM) read once during `gk_regulator_probe` (`0x405634..0x405640`).
  2. `stock` compiles in ONLY the core MSP display/crypto drivers (`gpio`, `ir`, `pdm`, `pq`, `vdp`, `tde`, `cipher`, `otp`, `hdmi`, `advca`, `png` at `0x400000..0x612000`), omitting built-in `pmoc`, `gk-cpufreq`, `mali`, `vdec`, `aiao`, and `demux`—identical in module composition and exact byte length (`23,629,824`) to `recovery.img`.
  3. However, `stock` has `CONFIG_MODULES=y` (`load_module` at `0x1904b0`, `sys_init_module` at `0x1922d4`) and exports `__ksymtab_gk_regulator_set_voltage` (`0xb7f680`), `__ksymtab_cpufreq_register_driver` (`0xb84e08`), `__ksymtab_drv_module_register` (`0xb7e750`), and `__ksymtab_drv_sys_get_ctrl_reg_ptr` (`0xb7ea20`), showing `stock` expects `pmoc`/`mali` (if used on retail Android 9) as out-of-tree `.ko` modules. *(Note: in the archived `stock-vendor.img` dump, inodes `260` `/etc` and `412` `/lib` report `EXT2 directory corrupted` under `debugfs`, so retail `.ko` binaries are not recoverable from `stock-vendor.img`; `vendor802.img` only ships USB/SDIO/Wi-Fi/BT `.ko`s because `802` links `pmoc` and `mali` into `vmlinux`.)*
  4. `stock`'s `g_8051_code` (`0x01654df4`) is **HDMI HDCP 2.2 MCU firmware** (`hal_hdmi_hdcp22_mcu_code_load+0x16c` at `0x5b78d8`), NOT PMOC C51 standby code.
  5. Scanning the entire `stock` image for `0xf8a23000..0xf8a23fff` literals and `movt #0xf8a2` yields **zero** PMC/HPM/AVS code references; `stock`'s sole PMC access is `gk_regulator_probe` mapping DTB resource `"Goke GPU Regulator"` (`reg = <0xf8a2301c 0x04>`).
- **Bootloader / ATF / C51 audit:**
  - `aux.asm` (unencrypted AArch64 boot helper, distinct from the opaque 48 KiB BootROM-authenticated `ddr-auxcode-48k.bin` noted in Section 1.4): accesses CRG (`0xf8a22xxx`), SYSCTRL (`0xf800xxxx`), and crypto (`0xf9a0xxxx`); **0** accesses to PMC `0xf8a23xxx`. By contrast, the opaque 48 KiB `ddr-auxcode-48k.bin` runs after BootROM `.reg` (`section 0x000f`), measures per-die HPM into `SC_GENM6[9:0]`, and trims `PWM1` (`0xf8a2301c`) to per-die `boot_mv` (`900 mV = 0x009500dd` on this CM311-5 die) on cold boot and S3 wake, while leaving closed-loop HW AVS (`PMC+0x368[0]`/`0x37c[0]`) disabled.
  - `bl.asm` (`bl31.bin`): **0** accesses to PMC `0xf8a23xxx`.
  - `fastboot.ub` / `fastboot.arm` / `fastboot.bin` / `update.zip:fastboot.img`: accesses `0xf8a20000`, `0xf8a21000`, `0xf8a22000`, `0xf8a2c000`; **0** accesses to PMC `0xf8a23xxx` (`0x368`, `0x37c`, `0x78`, `0x84`).
  - `android.g_c51_code` (decoded in `imm`): accesses ONLY `0xf8a230bc` (`PMC+0xbc`, standby RMW at `0x605a`/`0x6064`); **0** accesses to `0x1c`, `0x78`, `0x84`, `0x368`, or `0x37c`.

---

## 3. Complete Disassembly Audit (`802` & `stock`)

### 3.1 `cpu_avs_enable` (`802`: `0x4b6908..0x4b69f4`) — Proof AVS Enable Is Short-Circuited

```asm
; void cpu_avs_enable(u32 enable)   [r0 = enable]
4b6914 mov  r5, r0
4b691c movw r3, #343                         ; __LINE__ = 343: HI_FUNC_ENTER()
4b693c bl   0x48f338 GK_LogOut
4b6940 cmp  r5, #1                           ; if (enable == 1)
4b6944 beq  0x4b69b8                         ;     return;  <-- HARD SHORT-CIRCUIT (NO-OP!)
                                             ;                Skips ALL writes AND HI_FUNC_EXIT!
; --- Reached ONLY when enable != 1 (i.e. enable == 0) ---
4b6948 ldr  r1, [pc, #144]                   ; &g_pmc_start (0xc173d690)
4b694c mov  r3, #368                         ; __LINE__ = 368 (24-line source gap: lines 344..367!)
4b695c ldr  r0, [r1]                         ; r0 = g_pmc_start (ioremap of 0xf8a23000, len 0x1000)
4b6964 ldr  r12, [r0, #872]                  ; PMC + 0x368 (0xf8a23368)
4b6968 bic  r12, r12, #1                     ; bit 0 = 0 (disable HW AVS channel/controller 0)
4b696c str  r12, [r0, #872]
4b6970 ldr  r12, [r0, #892]                  ; PMC + 0x37c (0xf8a2337c)
4b6974 bic  r12, r12, #1                     ; bit 0 = 0 (disable HW AVS channel/controller 1)
4b6978 str  r12, [r0, #892]
4b697c ldr  r12, [pc, #104]                  ; &g_cur_cpu_hpm (0xc173da24)
4b6990 str  r5, [r12, #8]                    ; g_cpu_avs_enable (0xc173da2c) = enable (0)
4b6994 bl   0x48f338 GK_LogOut               ; "g_cpu_avs_enable = %d\n" (line 368)
4b69a0 movw r3, #370                         ; __LINE__ = 370: HI_FUNC_EXIT()
4b69b4 bl   0x48f338 GK_LogOut
4b69b8 ldr  r2, [sp, #20]                    ; stack canary check & return
```

**Global-scope cross-reference proof in `802`:**
- Exhaustive scan of all ARM `ldr`/`str [Rn!=pc/sp, #imm]` across `.text` + `.init.text` (`0x100000..0x1550000`) for offsets `0x360..0x390` finds **only**:
  - `0x368` (`#872`): `cpu_avs_enable` (`0x4b6964`/`0x4b696c`, clears bit 0) and `device_scale` (`0x4b735c`/`0x4b736c`, preserves bit 0 and sets `0x02028000`).
  - `0x37c` (`#892`): `cpu_avs_enable` (`0x4b6970`/`0x4b6978`, clears bit 0).
- All 8 `BL cpu_avs_enable` call sites in `802`:
  1. `c51_resume+0x188` (`0x4b148c`): called with `r0 = 1` **only if** `cpu_avs_get_status() == 1` (dead branch; even if hit, no-op).
  2. `c51_suspend+0x168` (`0x4b1acc`): called with `r0 = 0` only if `cpu_avs_get_status() == 1`.
  3. `c51_ioctl+0x53c` (`0x4b2b28`, cmd `0x40046203` standby prep): called with `r0 = 0` only if `cpu_avs_get_status() == 1`.
  4. `cpu_debug_ctrl+0x90` (`0x4b34bc`): unconditionally calls `cpu_avs_enable(0)` before manual freq/volt override.
  5. `cpu_proc_write+0x1d8` (`0x4b3880`, `"avs off"`): calls `cpu_avs_enable(0)`.
  6. `cpu_proc_write+0x3a0` (`0x4b3a48`, `"avs on"`): calls `cpu_avs_enable(1)` → **no-op!**
  7. `device_scale+0x154` (`0x4b72d0`): unconditionally calls `cpu_avs_enable(0)`.
  8. `device_scale+0x4f4` (`0x4b7670`): calls `cpu_avs_enable(saved)` ONLY on the `new_freq == old_freq` branch.

### 3.2 AVS / HPM State Globals & Accessors (`802`)

Contiguous `.bss` layout anchored at `g_cur_cpu_hpm` (`0x01735a24`, VA `0xc173da24`, all zero-initialized):

| Offset from `g_cur_cpu_hpm` | File Off | VA | Symbol | Size | Writers / Readers |
|---:|---|---|---|---|---|
| `+0x00` | `0x1735a24` | `0xc173da24` | `g_cur_cpu_hpm` | 4 B | Written in `device_scale` (`0x4b7588`); read as `u8` in `get_cpu_target_hpm` (`0x4b64ac`) |
| `+0x04` | `0x1735a28` | `0xc173da28` | `g_cpu_hpm_offset` | 4 B | Written as `u8` in `set_cpu_hpm_offset` (`0x4b65bc`); read as `u8` in `get_cpu_hpm_offset` (`0x4b6538`) & `device_scale` (`0x4b757c`) |
| `+0x08` | `0x1735a2c` | `0xc173da2c` | `g_cpu_avs_enable` | 4 B | Read in `cpu_avs_get_status` (`0x4b68d4`); written ONLY to `0` in `cpu_avs_enable` (`0x4b6990`) |
| `+0x0c` | `0x1735a30` | `0xc173da30` | `g_corner_hpm` | 4 B | Written in `mpu_init_volt` (`SC_GENM6[9:0]`); read in `cpu_get_volt_from_chip` |
| `+0x10` | `0x1735a34` | `0xc173da34` | `g_otp_add_volt_800M` | 1 B | Written in `mpu_init_volt` from OTP `0x44e` (`1102`) |
| `+0x11` | `0x1735a35` | `0xc173da35` | `g_otp_add_volt_1200M` | 1 B | Written in `mpu_init_volt` from OTP `0x44c` (`1100`) |
| `+0x14` | `0x1735a38` | `0xc173da38` | `g_k_800M` | 4 B | `SC_GENY3[31:16]` (`0xf8000f0c`) |
| `+0x18` | `0x1735a3c` | `0xc173da3c` | `g_b_800M` | 4 B | `SC_GENY3[15:0]` (`0xf8000f0c`) |
| `+0x1c` | `0x1735a40` | `0xc173da40` | `g_max_volt_800M` | 4 B | `SC_GENM17[31:16]` (`0xf80000c4`) |
| `+0x20` | `0x1735a44` | `0xc173da44` | `g_k_1200M` | 4 B | `SC_GENM18[31:16]` (`0xf80000c8`) |
| `+0x24` | `0x1735a48` | `0xc173da48` | `g_b_1200M` | 4 B | `SC_GENM18[15:0]` (`0xf80000c8`) |
| `+0x28` | `0x1735a4c` | `0xc173da4c` | `g_max_volt_1200M` | 4 B | `SC_GENM6[31:16]` (`0xf8000098`) |

- `get_cpu_target_hpm` (`0x4b6454`): returns `*(u8 *)&g_cur_cpu_hpm` (note `ldrb` truncates 10-bit HPM `>255`, e.g. `320` -> `0x40`, in `/proc/goke/msp/pm_cpu` display!).
- `get_cpu_hpm_offset` (`0x4b64e0`): returns `*(u8 *)&g_cpu_hpm_offset`.
- `set_cpu_hpm_offset` (`0x4b656c`): stores `(u8)offset` into `g_cpu_hpm_offset` (only via `echo hpmoffset=N > /proc/goke/msp/pm_cpu`, `0x4b3a20..0x4b3a2c`; does not reprogram PMC until next `device_scale`).
- `cpu_avs_get_status` (`0x4b687c`): returns `g_cpu_avs_enable` (always `0`).

### 3.3 `device_scale` (`802`: `0x4b717c..0x4b7718`) — Inlined `_dvfs_scale` & `cpu_init_hpm`

Complete execution sequence under `mutex_lock(&g_dvfs_lock)`:

1. **OPP lookup (`0x4b7220..0x4b7248`, `0x4b75a0`):**
   - `rcu_read_lock()` → `opp_find_freq_ceil(dev, &new_freq)` (fallback `opp_find_freq_floor`), reads fallback `opp_get_voltage(opp)`, `rcu_read_unlock()`.
2. **Temperature state refresh & open-loop voltage computation (`0x4b724c..0x4b7274`):**
   - Calls `set_temp_ctrl_status()` (`0x4b70c8`): reads `mpu_get_temp()`, sets `low_temp_status = 1` if `T <= 30°C`, `0` if `T > 39°C` (hysteresis band `31..39°C` preserves prior state).
   - Calls `volt = cpu_get_volt_from_chip(new_freq)` (`0x4b6f30`); if non-zero, overrides the static OPP voltage.
3. **Frequency range guard (`0x4b72a8..0x4b72b4`):**
   - `movw r3, #27135; movt r3, #24` → `r3 = 0x001869ff = 1,599,999` kHz!
   - `cmp new_freq, #1599999; bhi 0x4b74a4` → logs `"This freq is not support:"` and returns `0`! Thus **1,600,000 kHz and 2,000,000 kHz are rejected in `_dvfs_scale`** even though they appear in `g_opp_def_list` and `g_cpu_freq_hpm_table`.
4. **AVS disable (`0x4b72b8..0x4b72d0`):**
   - `saved_avs = cpu_avs_get_status();` (always `0`)
   - `cpu_avs_enable(0);` (clears `PMC+0x368[0]` and `PMC+0x37c[0]`)
5. **Inlined `cpu_init_hpm(new_freq)` (`0x4b72d4..0x4b7398`, `0x4b7560..0x4b759c`, `0x4b7680`):**
   - Computes divider using magic reciprocal `0x0a7c5ac5`:
     `div = (((new_freq >> 4) * 0x0a7c5ac5ULL) >> 39) - 1 = (new_freq / 50000) - 1`
     (400 MHz → 7, 600 MHz → 11, 800 MHz → 15, 1200 MHz → 23, 1400 MHz → 27; `if (div > 31)` logs `"Rate value is out of range"` and skips PMC writes).
   - Programs PMC (`r2 = *g_pmc_start`, base `0xf8a23000`):
     ```asm
     ; PMC + 0x78 (PERI_PMC30): set bits[5:0] = div
     4b7320 ldr r1, [r2, #120]
     4b7328 bic r1, r1, #63
     4b732c orr r3, r3, r1
     4b7330 str r3, [r2, #120]
     ; PMC + 0x84 (PERI_PMC33): set bits[31:24] = 0x01 (hpm_shift / period)
     4b7334 ldr r3, [r2, #132]
     4b7338 bic r3, r3, #0xff000000
     4b733c orr r3, r3, #0x01000000
     4b7340 str r3, [r2, #132]
     ; PMC + 0x78: set bit 24 (hpm_monitor_en), then set bit 26 (hpm_en)
     4b7344 ldr r3, [r2, #120]; orr r3, r3, #0x01000000; str r3, [r2, #120]
     4b7350 ldr r3, [r2, #120]; orr r3, r3, #0x04000000; str r3, [r2, #120]
     ; PMC + 0x368 (PERI_PMC218): preserve bit 0 (0), write 0x02028000
     4b735c ldr r3, [r2, #872]
     4b7360 and r3, r3, #1
     4b7364 orr r3, r3, #0x02000000
     4b7368 orr r3, r3, #0x00028000           ; value = (old & 1) | 0x02028000
     4b736c str r3, [r2, #872]
     ```
   - Looks up `new_freq` in `g_cpu_freq_hpm_table[0..7]` (`0xc164627c` = `g_cur_cpu_volt + 36`), fetches `table[i].hpm`:
     ```asm
     4b7584 target_hpm = table[i].hpm + g_cpu_hpm_offset
     4b7588 g_cur_cpu_hpm = target_hpm
     ; PMC + 0x84: preserve bits[31:22] & [11:10] (mask 0xffc00c00),
     ;             write bits[9:0] = target_hpm + 6 (uplimit),
     ;             write bits[21:12] = target_hpm (lowlimit)
     4b758c add r3, r0, #6
     4b7590 orr r3, r3, r0, lsl #12
     4b7594 orr r3, r3, r12
     4b7598 str r3, [r2, #132]
     ```
6. **Three transition branches (`cmp new_freq, old_freq` at `0x4b73c0`):**
   - **Frequency UP (`new_freq > old_freq`, `0x4b73cc..0x4b73ec`):**
     `cpu_volt_scale(volt)` → `msleep(10)` → `pm_clk_set_rate(g_mpu_clk, new_freq)` → unlock & return. *(Does NOT call `cpu_avs_enable`!)*
   - **Frequency DOWN (`new_freq < old_freq`, `0x4b7530..0x4b755c`):**
     `pm_clk_set_rate(g_mpu_clk, new_freq)` → `msleep(1)` → `cpu_volt_scale(volt)` → `msleep(9)` → unlock & return. *(Does NOT call `cpu_avs_enable`!)*
   - **Same Frequency (`new_freq == old_freq`, `0x4b763c..0x4b7674`, used by `adjust_volt_in_low_temp`):**
     `cpu_volt_scale(volt)` → `cpu_avs_enable(saved_avs)` → unlock & return.

### 3.4 `cpu_volt_scale`, `mpu_get_volt`, `core_get_volt`, `core_volt_scale`, `mpu_init_volt`, `core_init_volt` (`802`)

- **`is_dongle()` (`0x4824a4`):** reads `*(u8 *)(g_audio_options_string + 8)`, set to `1` only by early bootarg `dongle_options_setup` (`0x1512e2c`). Neither retail `bootargs.bin` nor `update.zip:bootargs.img` sets dongle mode, so `is_dongle() == 0` on CM311-5 STBs.
- **`cpu_volt_scale(volt_mv)` (`0x4b65fc..0x4b687c`):**
  - Range check: if `volt_mv > 1270`, clamps `volt_mv = 1270` (`CPU_VMAX`); if `volt_mv < 720` (`CPU_VMIN`), logs error and returns `0` without changing voltage.
  - **STB path (`is_dongle() == 0`, `0x4b667c..0x4b66b4`):** calls `actual = gk_regulator_set_voltage(1, volt_mv)`, stores `g_cur_cpu_volt = actual` AND `g_cur_core_volt = actual`.
  - **Dongle path (`is_dongle() == 1`, inlined `device_volt_scale`, `0x4b674c..0x4b67d8`):** writes `PMC+0x18` (PWM0) directly:
    `duty = (((1270 - volt_mv) << 1) * 0xcccccccdULL >> 34) + 1 = ((1270 - volt_mv) * 2 / 5) + 1`, `reg = (duty << 16) | 0xdd`. *(Notice: 2.5 mV resolution on dongle, no 1185 mV cap!)*
- **`mpu_get_volt()` (`0x4b69f4..0x4b6ab4`) & `core_get_volt()` (`0x4b6dd8..0x4b6e98`):**
  - `mpu_get_volt`: reads `PMC+0x18` (PWM0) if `is_dongle() == 1`, else `PMC+0x1c` (PWM1).
  - `core_get_volt`: reads `PMC+0x20` (PWM2) if `is_dongle() == 1`, else `PMC+0x1c` (PWM1).
  - Decode formula: `duty = reg >> 16; if (duty == 0) return 1270; return 1270 - ((duty * 5 - 5) >> 1);` (exact inverse of `duty = 2*(1270-mv)/5 + 1`).
- **`core_volt_scale()` (`0x4b6d50..0x4b6dd8`):** hard stub — logs `"Don't suppurt adjust core volt! \n"` and returns `0`.
- **`core_init_volt()` (`0x4b6e98..0x4b6f30`):** reads `v = core_get_volt()`, stores `g_cur_core_volt = v` and `g_init_core_volt = v`.
- **`mpu_init_volt()` (`0x4b6ab4..0x4b6cd0`, includes inlined `cpu_volt_get_otp_adjust`):**
  - Stores `g_cur_cpu_volt = mpu_get_volt()`.
  - Reads `g_corner_hpm = SC_GENM6[9:0]` (`0xf8000098`) and writes `SC_GENY7 |= (g_corner_hpm << 16)` (`0xf8000f1c`).
  - Queries OTP module (`drv_module_get_function(96)`):
    - OTP byte `1101` (`0x44d`, core): if `bit 7`, `SC_GENY7 |= (val & 0xf) * 10`.
    - OTP byte `1102` (`0x44e`, cpu 800M): if `bit 7`, `g_otp_add_volt_800M = (val & 0xf) * 10`.
    - OTP byte `1100` (`0x44c`, cpu 1200M): if `bit 7`, `g_otp_add_volt_1200M = (val & 0xf) * 10`.
  - Loads curve parameters from SYSCTRL: `g_k_800M = SC_GENY3[31:16]`, `g_b_800M = SC_GENY3[15:0]`, `g_max_volt_800M = SC_GENM17[31:16]`, `g_k_1200M = SC_GENM18[31:16]`, `g_b_1200M = SC_GENM18[15:0]`, `g_max_volt_1200M = SC_GENM6[31:16]`.
- **`mpu_deinit_volt()` (`0x4b6cd0..0x4b6d50`):** empty function (only `[ENTER]`/`[EXIT]` logging).

### 3.5 Shared PWM1 Arbiter & GPU Regulator (`802`: `0x48be6c..0x48c64c`, `stock`: `0x405244..0x405998`)

Both `802` and `stock` compile **algorithmically identical** code for `CONFIG_REGULATOR_GK6323V100C`:

1. **`gk_regulator_probe` (`802`: `0x48be6c`, `stock`: `0x405244`):**
   - Maps DTB resource `"Goke GPU Regulator"` (`0xf8a2301c`, 4 B) into `g_iomem_pwm`.
   - Maps `SC_GENM13` (`0xf80000b4`) and OTP (`0xf8ab0000`), reads 32-bit OTP word at `1100` (`0x44c`), extracts byte `0x44f` (`bits[31]` enable, `bits[27:24] * 10` mV) as GPU OTP offset.
   - Reads current PWM1 (`0xf8a2301c`) and decodes `boot_mv = 1270 - (((reg * 5 + 0xfffafbaf) & 0xffffffff) >> 17)` (exact equivalent of `1270 - (5*(duty-1))/2` for `period = 0xdd`), initializing **both** `g_voltage[0] = boot_mv` (GPU) and `g_voltage[1] = boot_mv` (CPU).
   - Caches `g_hpm = SC_GENM6[9:0]`, `g_ratio[0..1]` (`SC_GENY3[31:16]`, `SC_GENY2[31:16]`), `g_offset[0..1]` (`SC_GENY3[15:0]`, `SC_GENY2[15:0]`), `g_maxvolt[0..1]` (`SC_GENM17[31:16]`, `SC_GENM17[15:0]`).
2. **`gk_regulator_set_voltage(u32 id, u32 volt_mv)` (`802`: `0x48c3c4`, `stock`: `0x40570c`):**
   - Locks `g_regulator_mutex`. Rejects `id > 1` (`-EINVAL`).
   - `g_voltage[id] = volt_mv;` (`0` = GPU, `1` = CPU)
   - `actual = max(g_voltage[0], g_voltage[1]);`
   - `if (actual > 1185) actual = 1185;` *(Hard 1185 mV ceiling!)*
   - `duty = ((1270 - actual) / 5) * 2 + 1;` *(5 mV step quantized via `0xcccccccd >> 34`)*
   - `writel((duty << 16) | 0xdd, g_iomem_pwm);` (`dsb st`, no readback check, no sleep).
   - Unlocks and returns `actual` (in mV).
3. **`gk_gpu_regulator_set_voltage(rdev, min_uV, max_uV, sel)` (`802`: `0x48c478`, `stock`: `0x4057d0`):**
   - DTB `operating-points-tt` passes **GPU frequency in kHz** (`200000..860000`) in `min_uV` (`r1`).
   - Band select: `band = (r1 <= 540000) ? 0 : 1` (`0x83d60`).
   - `v = min(g_offset[band] - (g_ratio[band] * g_hpm) / 1000, g_maxvolt[band]);`
   - `if (readl(SC_GENM13) == 0x33333333) v += 50;`
   - `v += gpu_otp_add;`
   - Range check: `if (v < 720 || v > 1270) return -EINVAL;`
   - Calls `gk_regulator_set_voltage(0, v)` followed by `arm_delay_ops.const_udelay(0x7ffffd78)` = **`udelay(2000)` (2 ms at `HZ=1000`)**.
4. **Mali DVFS (`802`):** `mali_dvfs_enable = 1` (`0x16739ac`); `mali_devfreq_target` (`0x8cd9a4`) scales voltage before clock on ramp-up and clock before voltage on ramp-down via `regulator_set_voltage`. `GPUProcWrite` (`0x8e66cc`) and `GPUDebugCtrl` (`0x8e6584`) implement only `freq`, `volt`, and `help`—**no GPU AVS code exists**.

### 3.6 Thermal Thread (`802`: `0x4b7be4..0x4b8574`) & CPUFreq / PMOC Lifecycle

- **`temp_init` (`0x4b81a4`):** checks `DDRPLL` (`0xf8a22010`/`+0x14`) for `ddr_mhz >= 500`, maps `DMC0+0x50` (`0xf8a38050` → `g_ddr_type`), `DMC0+0x108` (`0xf8a38108`), `DMC1+0x108` (`0xf8a39108`), spawns `temp_control_thread` (`"temperature_control"`).
- **`temp_control_thread` (`0x4b7be4`):** loops with `msleep(100)` (or `msleep(20)` when `T >= 115°C`):
  - `mpu_get_temp()` (averages 8× 10-bit samples from `PMC+0x30..0x3c` after writing `0x72` to `PMC+0x28`).
  - `cpu_low_temp_ctl(T)` (`0x4b7aec`): if `T <= 30°C` and `g_enter_low_temp == 0`, OR `T > 39°C` and `g_enter_low_temp == 1`, calls `adjust_volt_in_low_temp()` (`0x4b7a30`), which locks `g_cpufreq_lock`, calls `device_scale(g_mpu_dev, cur_rate, cur_rate)`, unlocks, and `msleep(2000)`.
  - Writes `SC_GENM13` (`0xf80000b4`, unless `== 0x66031013` reserved): `0x33333333` (`T <= 30°C`), `0x22222222` (`115°C <= T < 125°C`, caps `scaling_max_freq` to `scaling_min_freq`; restores when `T < 100°C`), `0x11111111` (`T >= 125°C`, triggers suspend), `0x0` (normal).
  - If `(g_ddr_type & 0xf) == 8` (LPDDR4) and `ddr_mhz >= 500`: `T > 95°C` halves `DMC0/1+0x108[10:0]` to `65`, `T <= 90°C` restores `129`.
- **No HPM / AVS polling exists in `temp_control_thread` or anywhere else.**
- **`pmoc_drv_mod_init` (`0x4b3d6c`):** loads C51 standby code (`0xf8400000`, 25,600 B), maps `g_pmc_start = ioremap(0xf8a23000, 4096)` (`0x4b3ff0..0x4b4004`), then runs in order: `mpu_init_temp()` → `core_init_volt()` → `mpu_init_volt()` → `mpu_init_clocks()` (sets `g_mpu_clk` `min=400000`, `max=1600000`, fallback rate `1200000`) → `cpufreq_init()` (`opp_init` + `cpufreq_register_driver("gk-cpufreq")`) → `temp_init()`.

---

## 4. Proof: Hardware Autonomous AVS vs. Software Polling Loop

| Question | Disassembly Verdict | Binary Evidence |
|---|---|---|
| Does `802` run a software AVS polling thread (`avs_thread` / `hpm_check`)? | **NO — 100% absent** | Exhaustive scan of all `kthread_create_on_node`, `init_timer_key`, `queue_delayed_work_on`, `request_threaded_irq` in `0x48be00..0x48c900`, `0x4b0000..0x4bc000`, `0x8e5000..0x8e7200`: only `temp_control_thread` (thermal) and `gpu_set_pp_scale_cores` exist. Zero kernel reads of `PMC+0x7c`/`+0x80`/`+0x5c..+0x74`/`+0x88..+0x98`. |
| What type of AVS hardware exists in GK6323V100C PMC silicon? | **Hardware autonomous HPM-to-PWM closed-loop block** | `device_scale` (`cpu_init_hpm`) writes HPM divider/enables (`PMC+0x78`), hardware upper/lower limit comparators (`PMC+0x84`: `uplimit = target + 6`, `lowlimit = target`, `period = 1`), and hardware AVS control (`PMC+0x368 = (old & 1) \| 0x02028000`); `cpu_avs_enable(0)` clears hardware enable bits `PMC+0x368[0]` and `PMC+0x37c[0]`. |
| Is hardware autonomous AVS actually enabled in `802` or `stock`? | **NO — permanently disabled** | `cpu_avs_enable(1)` immediately branches to return (`0x4b6940 cmp r5, #1; 0x4b6944 beq 0x4b69b8`). `g_cpu_avs_enable` is `.bss` `0` and never set to `1`. `PMC+0x368[0]` and `PMC+0x37c[0]` are never set to `1` in `802`, `stock`, `aux`, `bl31`, `fastboot`, or `c51`. |

---

## 5. Exact PMC (`0xf8a23000..0xf8a233ff`) & Supporting Register Map

### 5.1 PMC Block (`0xf8a23000`, `g_pmc_start`, size `0x1000`)

| Offset | Phys Addr | Index | Role (Disassembly-Verified) | Exact Bitfields & Values in `802` / `stock` / `c51` | Accessors |
|---:|---|---|---|---|---|
| `0x018` | `0xf8a23018` | `PERI_PMC6` | **PWM0** (Dongle `VDD_CPU` only, `is_dongle()==1`) | `[15:0]=0x00dd` (221 period); `[31:16]=duty` (`1..221`, 2.5 mV/tick, `1270 - 2.5*(duty-1)` mV). **Unused on CM311-5 STB.** | `cpu_volt_scale` (`0x4b6790`), `mpu_get_volt` (`0x4b6a30`) |
| `0x01c` | `0xf8a2301c` | `PERI_PMC7` | **PWM1** (STB shared `VDD_CPU+GPU+CORE`, `is_dongle()==0`) | `[15:0]=0x00dd` (221 period); `[31:16]=duty` (`((1270-mv)/5)*2 + 1`, 5 mV quantized; clamp `[720, 1185]` mV → `duty` `221..35`). BootROM `.reg` seeds `0x006900dd` (`1010 mV`); opaque 48 KiB `ddr-auxcode-48k.bin` trims to per-die `boot_mv` (`0x009500dd` = `900 mV`). | `.reg`, `ddr-auxcode-48k.bin`, `gk_regulator_probe`/`set`/`get` (`802` & `stock`), `mpu_get_volt`, `core_get_volt` |
| `0x020` | `0xf8a23020` | `PERI_PMC8` | **PWM2** (Dongle `VDD_CORE` only, `is_dongle()==1`) | Same PWM encoding; read-only in kernel (`core_volt_scale` is stubbed). **Unused on STB.** | `core_get_volt` (`0x4b6e14`) |
| `0x028` | `0xf8a23028` | `PERI_PMC10` | **Tsensor control** | Written `0x72` (114) on init, each read, and early S3 resume. | `mpu_init_temp`, `mpu_get_temp`, `c51_resume_early` |
| `0x030..0x03c` | `0xf8a23030..3c` | `PERI_PMC12..15` | **Tsensor sample FIFO** (4 regs × 2 samples) | `[9:0]` sample A, `[25:16]` sample B (8× 10-bit averaged). | `mpu_get_temp` (`0x4b22c8..0x4b22e0`) |
| `0x058..0x074` | `0xf8a23058..74` | `PERI_PMC22..29` | *(Unused HPM instances / status in Linux/boot stages)* | **NEVER read or written** in disassembled `802`, `stock`, `aux.asm`, `bl31`, `fastboot`, or `c51` (one-time boot/S3 HPM corner sampling into `SC_GENM6[9:0]` occurs inside opaque `ddr-auxcode-48k.bin`). | Opaque `ddr-auxcode-48k.bin` only (uninspected) |
| `0x078` | `0xf8a23078` | `PERI_PMC30` | **CPU HPM Control 0** | `[5:0]`: `hpm_div = (freq_kHz / 50000) - 1` (`0..31`, 50 MHz step); `bit 24` (`0x01000000`): `hpm_monitor_en = 1`; `bit 26` (`0x04000000`): `hpm_en = 1`. | `device_scale` (`0x4b7320..0x4b7358`) |
| `0x07c..0x080` | `0xf8a2307c..80` | `PERI_PMC31..32` | *(CPU HPM measurement readback)* | **NEVER read or written** in `802` or `stock` (one-time boot/S3 HPM sampling occurs inside opaque `ddr-auxcode-48k.bin`). | Opaque `ddr-auxcode-48k.bin` only (uninspected) |
| `0x084` | `0xf8a23084` | `PERI_PMC33` | **CPU HPM Control 3 (Limits & Period)** | `[9:0]`: `hpm_uplimit = target_hpm + 6` (deadband = +6); `[21:12]`: `hpm_lowlimit = target_hpm`; `[31:24]`: `hpm_shift/period = 0x01`; `[11:10]` & `[23:22]` preserved (`& 0xffc00c00`). | `device_scale` (`0x4b7334..0x4b7340`, `0x4b756c..0x4b7598`) |
| `0x088..0x098` | `0xf8a23088..98` | `PERI_PMC34..38` | *(Unused HPM registers in Linux/boot stages)* | **NEVER read or written** in disassembled `802`, `stock`, `aux.asm`, `bl31`, `fastboot`, or `c51`. | None in disassembled binaries |
| `0x0bc` | `0xf8a230bc` | `PERI_PMC47` | Standby PMC misc control | C51 standby firmware RMW (`0x605a`/`0x6064` in `imm`). | `g_c51_code` only |
| `0x368` | `0xf8a23368` | `PERI_PMC218` | **HW AVS Control 0** | `bit 0`: HW AVS enable (cleared to `0` by `cpu_avs_enable(0)`, **never set to `1`**); `device_scale` writes `(old & 1) \| 0x02028000` (`bit 25 = 1`, `[19:12] = 0x28` = 40; all other bits `[31:26]`, `[24:20]`, `[11:1]` zeroed). | `cpu_avs_enable` (`0x4b6964..6c`), `device_scale` (`0x4b735c..6c`) |
| `0x36c..0x378` | `0xf8a2336c..78` | `PERI_PMC219..222` | *(Undocumented HW AVS clamp/step/PWM mux regs)* | **NEVER read or written** anywhere in disassembled `802`, `stock`, `aux.asm`, `bl31`, `fastboot`, or `c51`! | None in disassembled binaries |
| `0x37c` | `0xf8a2337c` | `PERI_PMC223` | **HW AVS Control 5 / Secondary AVS Enable** | `bit 0`: cleared to `0` by `cpu_avs_enable(0)`, **never set to `1`**. | `cpu_avs_enable` (`0x4b6970..78`) |

### 5.2 Calibration & Telemetry Registers (SYSCTRL `0xf8000000`, OTP `0xf8ab0000`, DMC0 `0xf8a38000`)

| Addr | Name | Bitfields / Meaning |
|---|---|---|
| `0xf8000098` | `SC_GENM6` | `[9:0]` = `corner_hpm` (static boot silicon corner); `[31:16]` = `max_volt_1200M` (mV) |
| `0xf80000b4` | `SC_GENM13` | Thermal state marker (`0x33333333` low-temp `<=30°C`, `0x22222222` high-temp `>=115°C`, `0x11111111` crit `>=125°C`, `0x66031013` reserved) |
| `0xf80000c4` | `SC_GENM17` | `[31:16]` = `max_volt_800M` (also GPU low-band max); `[15:0]` = `max_volt_gpu_high` (mV) |
| `0xf80000c8` | `SC_GENM18` | `[31:16]` = `k_1200M`; `[15:0]` = `b_1200M` |
| `0xf8000f08` | `SC_GENY2` | `[31:16]` = `k_gpu_high`; `[15:0]` = `b_gpu_high` |
| `0xf8000f0c` | `SC_GENY3` | `[31:16]` = `k_800M` (also GPU low-band `k`); `[15:0]` = `b_800M` (also GPU low-band `b`) |
| `0xf8000f1c` | `SC_GENY7` | Telemetry written by `mpu_init_volt`: `(corner_hpm << 16) \| core_otp_add_mv` |
| `0xf8ab0000` | OTP `0x44c..0x44f` | `0x44c` (1100): `cpu_1200m`; `0x44d` (1101): `core`; `0x44e` (1102): `cpu_800m`; `0x44f` (1103): `gpu`. Each byte: `(b & 0x80) ? (b & 0xf) * 10 : 0` mV |
| `0xf8a38050` | `DMC0+0x50` | `[3:0]` = `ddr_type`: `3` = DDR3, `7`/`8` = LPDDR4/LPDDR4X |

---

## 6. Exact Tables, Voltage Curves, DDR/Thermal Rules, Shared-Rail Protection & PM Teardown

### 6.1 `g_cpu_freq_hpm_table` (`802`: `0x0163e27c`, VA `0xc164627c`, 8×16 B) & `g_opp_def_list` (`0x0163e1e4`)

| Index | `freq` (kHz) | `target_hpm` (dec / hex) | `hpm_div` | `hpm_uplimit` (`+6`, offset=0) | `vmin` / `vmax` in table (mV) | `g_opp_def_list` default (mV) | `g_cpu_fcm_table` (`cfg`, `stat`) | Allowed by `device_scale`? |
|---:|---:|---|---:|---:|---:|---:|---|---|
| 0 | `400000` | `336` (`0x150`) | 7 | `342` | `850` / `850` | `850` (en=1) | `0x140` / `0x14000` | Yes |
| 1 | `600000` | `336` (`0x150`) | 11 | `342` | `850` / `850` | `850` (en=1) | `0x140` / `0x14000` | Yes |
| 2 | `800000` | `250` (`0x0fa`) | 15 | `256` | `850` / `930` | `930` (en=1) | `0x100` / `0x10000` | Yes |
| 3 | `1200000` | `320` (`0x140`) | 23 | `326` | `950` / `1100` | `1100` (en=1) | `0x080` / `0x08000` | Yes |
| 4 | `1400000` | `339` (`0x153`) | 27 | `345` | `1150` / `1150` | `1150` (en=1) | `0x040` / `0x04000` | Yes |
| 5 | `1600000` | `339` (`0x153`) | 31 | `345` | `1250` / `1250` | `1250` (en=1) | `0x040` / `0x04000` | **NO** (`> 1599999` rejected!) |
| 6 | — | — | — | — | — | `2000000` / `1250` (en=1) | — | **NO** (`> 1599999` rejected!) |

*(Note: `vmin`/`vmax` columns in `g_cpu_freq_hpm_table` are NEVER read by any code in `802`—only `freq` at `+0` and `target_hpm` at `+4` are read! Furthermore, 400/600 MHz having `target_hpm = 336` higher than 800 MHz's `250` is another telltale sign that the HPM target table was left stale/unvalidated after hardware AVS was turned off.)*

### 6.2 Exact Open-Loop Voltage Formulas (`802` `cpu_get_volt_from_chip` `0x4b6f30` & `gk_gpu_regulator_set_voltage` `0x48c478`)

- **CPU `<= 800 MHz`:** `min(b_800M - (k_800M * corner_hpm)/1000, max_800M) + otp_800M + (low_temp ? 50 : 0) + (ddr_type == 3 ? 30 : 0)`
- **CPU `== 1200 MHz`:** `min(b_1200M - (k_1200M * corner_hpm)/1000, max_1200M) + otp_1200M + (low_temp && ddr_type != 7 && ddr_type != 8 ? 30 : 0)`
- **CPU `> 800 MHz && != 1200 MHz` (1400 MHz):** `min(1870 - (2590 * corner_hpm)/1000, 1185)` *(no OTP, no low-temp add)*
- **GPU `<= 540 MHz`:** `min(b_800M - (k_800M * corner_hpm)/1000, max_800M) + (SC_GENM13 == 0x33333333 ? 50 : 0) + otp_gpu`
- **GPU `> 540 MHz`:** `min(b_gpu_hi - (k_gpu_hi * corner_hpm)/1000, max_gpu_hi) + (SC_GENM13 == 0x33333333 ? 50 : 0) + otp_gpu`
- **Final PWM1 output (STB):** `clamp_max(max(g_voltage[GPU], g_voltage[CPU]), 1185)` mV, quantized to 5 mV steps (`floor((1270 - mv) / 5)`).
- **Low-temp hysteresis:** enters at `T <= 30°C`, exits at `T > 39°C` (`set_temp_ctrl_status` & `cpu_low_temp_ctl`).

### 6.3 Shared-Rail (`VDD_CPU + VDD_GPU + VDD_CORE`) Protection Mechanism in `802`

`802` has **zero explicit `VDD_CORE` floor variable** in `gk_regulator_set_voltage` (`0x48c3c4`). Instead, `VDD_CORE` is protected by three structural facts in `802`:
1. `gk_regulator_probe` seeds **both** `g_voltage[0]` and `g_voltage[1]` from hardware PWM1 (`boot_mv`).
2. `CONFIG_CPU_FREQ_DEFAULT_GOV_USERSPACE=y` with all `init.kunlun.rc` cpufreq writes commented out keeps CPU at boot frequency (1200 MHz) and **keeps `g_voltage[1] == boot_mv`** unless thermal throttling (`>= 115°C`) intervenes.
3. Hardware AVS is disabled (`cpu_avs_enable(1)` is a no-op), so hardware never pulls PWM1 below `max(g_voltage[0], g_voltage[1])`.

### 6.4 Suspend / Resume / Reboot Teardown (`802`)

- **`c51_suspend` (`0x4b1964`):** `set_temp_thread_enable(0)` → `g_cpu_dvfs_enable = 0` → `if (cpu_avs_get_status() == 1) cpu_avs_enable(0)`.
- **`c51_resume_early` (`0x4b04d0`):** writes `0x72` to `PMC+0x28` (Tsensor re-init).
- **`c51_resume` (`0x4b1304`):** restores CRG+0x48 → `mpu_resume_clocks()` → `cpu_volt_scale(mpu_get_volt())` (syncs software cache/arbiter to BootROM's resumed PWM1 voltage!) → `if (cpu_avs_get_status() == 1) cpu_avs_enable(1)` → `g_cpu_dvfs_enable = 1` → `set_temp_thread_enable(1)` → `core_volt_scale(g_cur_core_volt)` (stub).
- **`cpufreq_suspend_noirq` / `cpufreq_resume_noirq` / `pm_cpufreq_resume`:** all empty no-ops (logging only).
- **`pmoc_drv_mod_exit` (`0x4b4434`) / reboot:** `mpu_deinit_volt` is an empty no-op; no syscore or reboot notifier exists in PMOC or `gk_regulator`.

---

## 7. Comparison vs. Linux 6.18 `hi3798mv310-regulator.c` & Engineering Contract

### 7.1 Detailed Alignment Table

| Feature | Vendor `802` / `stock` | Linux 6.18 `hi3798mv310-regulator.c` & `crg-hi3798mv310.c` | Assessment |
|---|---|---|---|
| Shared PWM1 (`0xf8a2301c`) encoding (`period=0xdd`, `V_top=1270`, 5 mV step, `[720, 1185]` mV) | Exact match | Exact match (`mv310_write_uv`, `mv310_pwm_to_uv`) | **Exact match** |
| SYSCTRL (`SC_GENM6/13/17/18`, `SC_GENY2/3/7`) + OTP (`0x44c..0x44f`) + `DMC0+0x50` | Exact match | Exact match (`mv310_load_calibration`, `gk6323_load_gpu_floor`) | **Exact match** |
| CPU (`<=800`, `1200`, `1400`) & GPU (`<=540`, `>540`) HPM curves + DDR3/LPDDR4 + low-temp (`<=30°C`/`>39°C`) | Open-loop static HPM curves | Temperature-invariant warm-baseline OPP table calibrated at boot (plus synchronous `gk6323_regulator_calibrate_gpu_opps()` invoked by `lima_devfreq_init()` before `dev_pm_opp_set_rate()` / `devfreq_cooling_em_register()`), with `+60/+30 mV` open-loop margin, monotonicity clamps (`mv310_cpu_opp_uv_temp`, `gk6323_gpu_opp_uv_temp`), and dynamic `clk_notifier_register()` (`cur`/`pending` CPU & GPU rates) + `SC_GENM13` low-temp arbitration in `mv310_recalc_pwm_locked()` | **Matches & safer** |
| `VDD_CORE` floor protection | Implicit: `userspace` gov pins `g_voltage[1] = boot_uv` | Explicit: `s->core_floor_uv = boot_uv` enforced across `mv310_cpu_band_uv`, `gk6323_gpu_opp_uv_temp`, and `mv310_recalc_pwm_locked` | **Correct & essential** for active cpufreq (`schedutil`/`ondemand`) |
| Step-down / ramp-up settle delays | CPU up: 10 ms; CPU down: 1 ms pre + 9 ms post; GPU: 2 ms post | Pre-step-down `1..1.5 ms` + post-write `10..11 ms` on all changes | **Safe (conservative)** |
| S3 suspend/resume voltage handling | `c51_resume` syncs SW state to BootROM PWM1 | `gk6323_supply_syscore_suspend()` saves PWM1. Before restoring clocks, `gk6323_crg_syscore_resume()` calls `gk6323_regulator_syscore_early_resume()` to validate the saved voltage, raise PWM1 if needed, wait 10 ms after a raise and verify readback. Success clears `pwm_saved` so the regulator callback consumes the snapshot only once. | A restore fault blocks rate changes and keeps the GPU gated. See [S3 resume ordering](suspend-to-ram.md#linux-s3-resume-ordering). |
| Hardware / Software Closed-Loop AVS | **DISABLED** (`cpu_avs_enable(1)` is a no-op; 0 HPM polling) | Not implemented; `hi3798mv310-regulator.c:47-55` accurately documents disabled vendor HW AVS and the `userspace` governor implicit floor | **Aligned; no AVS needed** |

### 7.2 Engineering Recommendation: Should Linux 6.18 Implement Closed-Loop AVS?

**Verdict: NO. Do NOT implement or enable closed-loop hardware AVS (`PMC+0x368[0]`/`0x37c[0]`) or a software HPM-polling AVS loop on GK6323V100C.**

Five concrete engineering reasons justify this verdict:

1. **Vendor itself disabled hardware AVS on GK6323V100C:** Both `802` (`cpu_avs_enable(1)` hard-returned at `0x4b6944`) and `stock` ship with zero runtime AVS. Enabling silicon hardware AVS would run undocumented silicon paths that Goke themselves explicitly turned off in production.
2. **Missing hardware AVS clamp & channel registers (`PMC+0x36c..0x378`, `+0x380..0x38c`):** Neither `802`, `stock`, `aux`, `bl31`, nor `fastboot` ever programs hardware AVS min/max voltage clamps, PWM step size, or PWM0-vs-PWM1 routing. Setting `PMC+0x368[0] = 1` / `PMC+0x37c[0] = 1` blindly risks autonomous PWM1 under-voltage collapse (or silently driving unbonded PWM0).
3. **Fundamental electrical incompatibility with the shared `VDD_CPU+GPU+CORE` rail (`core_floor_uv`):** A CPU-HPM-driven hardware AVS loop has zero knowledge of `s->core_floor_uv` (`boot_uv`) or `s->vote[MV310_GPU]` (`gpu_floor_uv`). On fast silicon or light CPU load, hardware AVS lowering PWM1 below `boot_uv` or `gpu_floor_uv` will immediately brown out `VDD_CORE` (VDP/HDMI 2.0/LPDDR4) or Lima GPU.
4. **PWM1 readback hazard.** An autonomous write to `0xf8a2301c` between `writel` and `readl` can change the value seen by `mv310_write_pwm()` (`hi3798mv310-regulator.c:368–372`), which returns `-EIO` on mismatch. In `mv310_write_uv()`, lines 394–398 delay a GK6323 voltage step down and lines 400–401 propagate the write error. The vote, clock and temperature arbitration callers latch `s->faulted` and attempt to raise the rail to `s->max_uv` (lines 468–474, 691–696 and 727–730). S3 restore calls `mv310_write_pwm()` directly when raising the rail to the saved voltage. Its separate fault exit blocks rate changes (lines 792–805).
5. **Near-zero benefit even for a hypothetical software HPM-polling loop:** Because `core_floor_uv = boot_uv` already anchors the lower bound of PWM1 at BootROM's `900 mV` (`800 MHz` / `VDD_CORE`) floor, a software HPM-polling loop could never safely undervolt below `boot_uv` anyway. Its only possible action would be raising voltage under droop—which is already handled cleanly, deterministically, and without oscillation risk by `core_floor_uv = boot_uv` plus the small open-loop margin (`+30/+60 mV`), GPU `corner_hpm >= 261` high-band monotonicity clamping (`gpu_high_base_mv >= gpu_low_base_mv`), `5 mV` (`MV310_STEP_UV`) upward rounding, synchronous `gk6323_regulator_calibrate_gpu_opps()`, and `clk_notifier_register()` pre/post-rate arbitration in `mv310_recalc_pwm_locked()`.

### 7.3 Status of Refinements Applied to `hi3798mv310-regulator.c`

1. **Completed — Comment at `hi3798mv310-regulator.c:47-55`:** Updated to document the verified vendor behavior (*vendor `802` disables hardware AVS and relies on `CONFIG_CPU_FREQ_DEFAULT_GOV_USERSPACE=y` keeping CPU's vote pinned at `boot_uv`; dynamic `schedutil` scaling requires `core_floor_uv = boot_uv` and open-loop headroom to prevent `VDD_CORE` brownout under VDP/HDMI 2.0/LPDDR4 load*).
2. **Completed — `core_floor_uv = boot_uv`, OPP monotonicity, `clk_notifier` arbitration & S3 early-resume:** Enforced across `mv310_recalc_pwm_locked()`, `gk6323_regulator_calibrate_gpu_opps()`, and `gk6323_crg_syscore_resume()` -> `gk6323_regulator_syscore_early_resume()`.
3. **Optional future power optimization (hardware-tested only):** Since `core_floor_uv = boot_uv` already matches vendor's implicit floor (and `802`'s raw 1200 MHz HPM curve had no extra `+30/+60 mV` margin on top of `boot_uv`), if lower board thermals are ever desired, the `+60/+30 mV` open-loop margin can be empirically tuned downward under sustained 2560x1440@60Hz HDMI 2.0 + CPU + Lima + LPDDR4 stress testing—while keeping `core_floor_uv = boot_uv` intact.
