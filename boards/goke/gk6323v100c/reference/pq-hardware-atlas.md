# GK6323V100C Picture Quality (`PQ`) Hardware Register Atlas

**Scope**: Clean-room hardware register and algorithm reference for all Picture Quality (`PQ`) sub-blocks across VDP (`0xf8cc0000`) and VPSS (`0xf8cb0000`) on GK6323V100C, reverse-engineered from retail `stock` (`MV033V02`) and cross-verified against reference `802` (`android`) and retail `pqparam` defaults.  
**Audit Target**: Linux 6.18 mainline drivers (`histb-vdp-drv.c`, `histb-vdp-hdr.c`, `histb-vdp-zme.c`, `histb-vpss.c`).  
**Cross-Binary Parity**: All 17 registered PQ modules, all vtable function pointers, `g_phy_reg_default` (1,210 entries), `g_pq_soft_reg` (42 entries), `g_snr_motion_edge_lut` (256 bytes), and all VDP/VPSS HAL MMIO offsets are **100% identical** between `stock` and `802`. Retail flash `pqparam` (`1,174` physical + `42` software entries) has **zero value differences** against kernel `g_phy_reg_default`/`g_pq_soft_reg`; the only difference is that retail `pqparam` omits the 36 unused entries for unregistered `AlgID 24` (`coco`).

---

## 1. Executive Audit Summary & Critical Driver Findings

### 1.1 Hardware Architecture Highlights
- **17 active PQ sub-modules** are registered on GK6323V100C out of the 26-slot vendor `HI_PQ_MODULE_E` framework (`AlgID 0..25`). The remaining **9 slots are unregistered/absent** on this silicon (`DR`, `DS`, `VP`, `VPSS_GAMMA`, `VDP4KSNR`, `COCO`, plus unused enum slots `6`, `10`, and sentinel `25`).
- **No legacy CV200 standalone CSC/DCI/3D-ACM/SR/Gamma blocks exist on GK6323V100C**:
  - Video CSC (`AlgID 11`) runs exclusively through **VHDR Y2R (`0xb000..0xb084`)** and **VHDR R2Y (`0xb700..0xb748`)**; `vdp_disp_set_csc_enable` explicitly logs `gk6323v100c Nousing!`, and `vdp_vp_set_csc_enable` / `vdp_vid_set_csc_enable` / `vdp_gp_set_csc_enable` do not exist.
  - Graphics CSC (`AlgID 16`) runs exclusively through **GHDR R2Y (`0xd500..0xd548`)**; `pq_hal_set_gfx_csc` is a no-op returning `0`.
  - DCI (`AlgID 8`) is implemented by **ACC (`0x7200..0x733c`)** (no separate DCI block).
  - Full 3D-LUT ACM (`AlgID 9`) is replaced by **4-region Low-Cost ACM (`LCACM`, `0xb800..0xb81c`)**.
  - **Super-Resolution (`SR`) does not exist**: `vdp_vid_set_sr_out_reso` (`0x24e8`) has zero callers and aliases `vdp_vid_set_zme2_out_reso`.
  - **Standalone Gamma does not exist**: gamma/degamma LUTs live solely inside `VHDR` (`0xb200`/`0xb500`) and `GHDR` (`0xd000`/`0xd300`).

### 1.2 Critical Boot/Modeset/Init Gap Audit in Linux 6.18 Drivers

#### A. VDP (`histb-vdp-drv.c`, `histb-vdp-hdr.c`, `histb-vdp-zme.c`) — **NO CRITICAL DEFECTS**
1. **Fastboot / Reset Hygiene — CLEAN**:
   - `fastboot.ub` only accesses VDP (`0xf8cc0000`, notably GHDR R2Y `0xd500` for boot logo GP0) and never touches VPSS (`0xf8cb0000`), `SHARP (0x7000)`, `ACC (0x7200)`, `LCACM (0xb800)`, or `ART_DS (0x22f8..0x2504)`.
   - `histb_vdp_resources_enable()` (`histb-vdp-drv.c`) unconditionally asserts and deasserts `vdp->reset` (waiting for `VDPVERSION1/2 == 0`) on probe and resume, wiping all firmware state back to hardware reset defaults (`SHARP=0`, `ACC=0`, `LCACM=0`, `ART_DS=0`, `VHDR=0`, `GHDR=0`).
   - Modeset explicitly programs `MV310_INTF_HDMI_CLIP_L/H` (`0xc608/0xc60c`), `GK6323_V0_CSC_CLIP_MIN/MAX` (`0xb080/0xb084`), `GK6323_V0_CSC_SCALE` (`0xb04c = 0x44`), and disables/configures `VHDR` (`0xb100..0xb700`) and `GHDR` (`0xd000..0xd500`).
   - CVBS mode restricts planes to `G0` only (`cs->plane_mask == drm_plane_mask(&vdp->pipe.plane)`), programs `GK6323_GDM_CTRL (0xd500)` BT.601 limited-range R2Y (`scale=5`, `min=0`, `max=1023`), and disables `0xd500` on `gk6323_cvbs_off()`.
2. **Low-Severity Optional VDP Gaps**:
   - `ART_DS` (`0x22f8/0x2300/0x24f8/0x2500`, ZME1/ZME2 anti-ringing shoot control) is bypassed at reset (`bit 17 = 0`). Enabling `0x0002e020` on V0 ZME1/ZME2 is optional image-quality polish (reduces ringing on sharp down/upscaling).
   - `SHARP` (`0x7000..0x704c`), `ACC` (`0x7200..0x733c`), `LCACM` (`0xb800..0xb81c`), and dynamic brightness/contrast/saturation/hue/color-temperature CSC adjustments are cleanly bypassed in neutral state and remain optional enhancement features.

#### B. VPSS (`histb-vpss.c`) — **TWO GENUINE MISSING DEFAULT-INIT LUT BUGS FOUND**
`histb-vpss.c` matches `stock` `g_phy_reg_default` with extraordinary fidelity (**84/84** exact on DEI/MCDI `0x1000..0x11cc`, **28/28** exact on TNR SD & HD `0x3800..0x390c`, **59/60** exact on DB+DM+SNR `0x2100..0x235c` with `0x2300` bit 2 enabled). **However**, `histb-vpss.c` zeroes the entire VPSS hardware command node before every job and **misses two mandatory non-table LUT initializations that `stock` runs in `pq_mng_init_snr` and `pq_mng_init_tnr`**:

1. **HIGH SEVERITY — Missing SNR Ratio-Map & Motion-Edge LUTs (`0x230c..0x2324`, `0x233c..0x2348`, `0x2360..0x23dc`)**:
   - When `use_snr` is enabled (`histb-vpss.c` L3268–3289), the driver writes only the 14 static `g_phy_reg_default` SNR registers in `histb_vpss_gk6323_snr_pq[]` and never initializes the **11 ratio-map registers** (`pq_hal_set_snrratio_map`) or the **32 motion-edge LUT registers** (`pq_hal_set_snrmotion_edge_lut` -> `0x2360..0x23dc`, copied into every node by `pq_hal_update_vpss_pq`).
   - Result: all **43 SNR LUT/ratio-map words (`0x230c..0x2324`, `0x233c..0x2348`, `0x2360..0x23dc`) are programmed as `0x00000000`** whenever GK6323 SNR is active, collapsing motion-edge and ratio-map adaptive weighting to zero!
   - **Exact missing words are extracted verbatim in Section 5.4.**

2. **MEDIUM SEVERITY — Missing TNR Blending Alpha LUT (`0x3940..0x397c`) on Frame 1 / Non-STT Jobs**:
   - `stock` `pq_mng_init_tnr` unconditionally initializes the 16-word TNR blending alpha LUT (`0x3940..0x397c`, two 32×5-bit curves via `pq_hal_set_tnrblending_alpha_lut`), which `pq_hal_update_vpss_pq` copies into every node (`0x3800..0x397c`, 96 words).
   - In `histb-vpss.c` (`histb_vpss_gk6323_nr_configure`, L2837–2848), `histb_vpss_gk6323_tnr_{sd,hd}_pq[]` stops at `0x390c`, and `histb_vpss_gk6323_pq_apply_tnr()` returns early whenever `!pq || !pq->mcnr_valid`.
   - Result: **`0x3940..0x397c` is left `0x00000000` on Frame 1** (and permanently zero if STT feedback is inactive), corrupting initial temporal blending weight.
   - **Exact 16 default words are extracted verbatim in Section 5.3.**

---

## 2. Complete PQ Module Census (`AlgID 0..25`)

`drv_pq_init` (`stock` `0x4313cc`, `802` `0x4c3c78`) loops over `alg_id = 0..25` (`cmp r6, #26`) after registering exactly **17 modules** via `pq_comm_alg_register(alg_id, reg_type, adape_type, name, data, funcs)` where `reg_type`: `0 = VPSS`, `1 = VDP`, `2 = ALL (VPSS + VDP / GFX)`.

| AlgID | Enum / Proc Name | Registered in `drv_pq_init`? | `reg_type` | Registered Name & Vtable (`stock` VA) | Hardware Block & Base | Active HW on GK6323V100C? | Linux 6.18 Status |
|---:|---|:---:|:---:|---|---|:---:|---|
| `0` | `fmd` | **YES** | `0` (VPSS) | `'fmd'` / `g_fmd_funcs` (`0xa1650a64`, 9 slots) | VPSS IFMD (`0xf8cb` node `0x1000`, `0x10d4..0x1104`) | **YES** | `NOT_IMPLEMENTED_IN_LINUX` (bit `0x0000[25]=0`) |
| `1` | `tnr` | **YES** | `0` (VPSS) | `'tnr'` / `g_tnr_funcs` (`0xa1651168`, 15 slots) | VPSS TNR/MCNR (`0xf8cb` node `0x3800..0x397c`) | **YES** | `PARTIAL` (28/28 static + STT; **missing default `0x3940..0x397c` on frame 1**) |
| `2` | `snr` | **YES** | `0` (VPSS) | `'snr'` / `g_snr_funcs` (`0xa16514a0`, 13 slots) | VPSS SNR (`0xf8cb` node `0x2100`, `0x2300..0x23dc`) | **YES** | `PARTIAL` (14/14 static + STT; **missing 43 LUT words `0x230c..0x2324`, `0x233c..0x2348`, `0x2360..0x23dc`**) |
| `3` | `db` | **YES** | `0` (VPSS) | `'db'` / `g_db_funcs` (`0xa1651a00`, 13 slots) | VPSS Deblocking (`0xf8cb` node `0x2100..0x217c`) | **YES** | `ALREADY_IMPLEMENTED` (27/27 static + STT adaptive) |
| `4` | `dr` | NO | — | — | Deringing (absent) | **NO** | N/A (not present on silicon) |
| `5` | `dm` | **YES** | `0` (VPSS) | `'dm'` / `g_dm_funcs` (`0xa1651d7c`, 12 slots) | VPSS De-mosquito (`0xf8cb` node `0x2100`, `0x2190..0x21dc`) | **YES** | `ALREADY_IMPLEMENTED` (21/21 static + STT adaptive) |
| `6` | *(reserved)* | NO | — | — | Unused slot (zero references) | **NO** | N/A |
| `7` | `sharp` | **YES** | `1` (VDP) | `'sharp'` / `g_sharp_funcs` (`0xa1651708`, 14 slots) | VDP Sharpen (`0xf8cc7000..0x704c` + DMA CHN04 `0x0e24`) | **YES** | `NOT_IMPLEMENTED_IN_LINUX` (reset=0 bypassed) |
| `8` | `dci` (proc) / `acc` | **YES** | `1` (VDP) | `'acc'` / `g_acc_funcs` (`0xa1650fb8`, 15 slots) | VDP ACC (`0xf8cc7200..0x733c`; replaces DCI) | **YES** | `NOT_IMPLEMENTED_IN_LINUX` (reset=0 bypassed) |
| `9` | `acm` | **YES** | `1` (VDP) | `'acm'` / `g_lcacm_funcs` (`0xa1650cf0`, 17 slots) | VDP LCACM 4-region (`0xf8ccb800..0xb81c`) | **YES** | `NOT_IMPLEMENTED_IN_LINUX` (reset=0 bypassed) |
| `10` | *(reserved)* | NO | — | — | Unused slot (legacy GAMMA/SR; zero references) | **NO** | N/A |
| `11` | `csc` | **YES** | `1` (VDP) | `'csc'` / `g_csc_funcs` (`0xa164d06c`, 9 slots) | VDP Video CSC via VHDR Y2R (`0xb000..0xb084`) & R2Y (`0xb700..0xb748`) | **YES** | `PARTIAL` (BT.601/709/2020 lim/full implemented; no user brightness/contrast/sat/hue/colortemp UI controls) |
| `12` | `zme` | **YES** | `2` (ALL) | `'zme'` / `g_zme_funcs` (`0xa165070c`, 18 slots) | VDP V0 HPZME/ZME1/ZME2 + WBC ZME + VPSS ZME | **YES** | `ALREADY_IMPLEMENTED` (V0 HPZME/ZME1/ZME2 & VPSS ZME; WBC ZME unused) |
| `13` | `dei` | **YES** | `0` (VPSS) | `'dei'` / `g_dei_funcs` (`0xa16508b4`, 14 slots) | VPSS MA/MC DEI (`0xf8cb` node `0x1000..0x11cc`) | **YES** | `ALREADY_IMPLEMENTED` (84/84 exact + 4-node split MCDI) |
| `14` | `ds` | NO | — | — | VPSS Desharp (absent; explicitly skipped in `pq_table_init_phy_list`) | **NO** | N/A |
| `15` | `artds` | **YES** | `1` (VDP) | `'artds'` / `g_art_ds_funcs` (`0xa1651f30`, 2 slots) | VDP V0 ZME1/ZME2 Shoot Control (`0x22f8..0x2304`, `0x24f8..0x2504`) | **YES** | `NOT_IMPLEMENTED_IN_LINUX` (reset=0 bypassed) |
| `16` | `gfxcsc` | **YES** | `2` (VDP/GFX) | `'gfx csc'` / `g_gfx_csc_funcs` (`0xa1652104`, 5 slots) | VDP GP0 CSC via GHDR R2Y (`0xd500..0xd548`) | **YES** | `PARTIAL` (BT.601 CVBS R2Y implemented; HDMI RGB bypasses R2Y; no user pic controls) |
| `17` | `gfxzme` | **YES** | `2` (VDP/GFX) | `'gfx zme'` / `g_gfx_zme_funcs` (`0xa165231c`, 4 slots) | VDP GP0 ZME (`0xf8cc6a00..0x6a24` + DMA CHN16 `0x0e84`) | **YES** | `ALREADY_IMPLEMENTED` |
| `18` | `hdr` | **YES** | `1` (VDP) | `'hdr'` / `g_hdr_funcs` (`0xa1654da8`, 8 slots) | VDP VHDR (`0xf8ccb000..0xb748` + DMA CHN09/10 `0x0e4c/0x0e54`) | **YES** | `ALREADY_IMPLEMENTED` (Degamma/Gamut/Tmap/Smap/Gamma/Dither + DRM CTM/LUTs + HDR10/HLG/SDR) |
| `19` | `gfxhdr` | **YES** | `1` (VDP) | `'gfxhdr'` / `g_gfx_hdr_funcs` (`0xa16540dc`, 6 slots) | VDP GHDR (`0xf8ccd000..0xd548` + DMA CHN14/15 `0x0e74/0x0e7c`) | **YES** | `ALREADY_IMPLEMENTED` (sRGB Degamma/Gamut/Tmap/Gamma/Dither/R2Y + SDR OSD on HDR output) |
| `20` | `vpscene` | NO | — | — | VideoPhone Preview/Remote CSC/Scene (`drv_pq_get_vp*`) | **NO** | N/A |
| `21` | `vpss_gamma` | NO | — | — | VPSS Gamma (`drv_pq_get_vpss_gamma_coef`) | **NO** | N/A |
| `22` | `vdp4ksnr` | NO | — | — | VDP 4K SNR | **NO** | N/A |
| `23` | `lchdr` | **YES** | `0` (VPSS) | `'LCHDR'` / `g_lchdr_funcs` (`0xa1655464`, 10 slots) | VPSS LCHDR (`0xf8cb` node `0x2400..0x2424`, LUTs `0x2500..0x2680`) | **YES** | `ALREADY_IMPLEMENTED` (HDR10->SDR, HDR10->HLG, HLG->SDR, lim/full) |
| `24` | `coco` | NO | — | *(36 entries in kernel `g_phy_reg_default` at `0x7400..0x7418`, never registered)* | VDP CoCo (absent/unused; stripped from retail `pqparam`) | **NO** | N/A |
| `25` | `all` | Sentinel | — | `HI_PQ_MODULE_ALL` | Meta-selector | — | — |

### 2.1 Vendor Kernel Export Interface (`g_pq_export_funcs`, 31 slots)
VDP (`VO`/`DISP`/`WIN`) and `VPSS` call into the PQ driver through `g_pq_export_funcs` (`stock` `0x1638b64`, 124 bytes):
- Power/Sync: `drv_pq_suspend` (0), `drv_pq_resume` (1), `drv_pq_update_vpss_pq` (2), `drv_pq_update_vdppq` (3), `drv_pq_update_vdp_csc` (4 — no-op stub), `drv_pq_update_dciwin` (5), `drv_pq_get_acc_hist_gram` (6), `drv_pq_update_acc_hist_gram` (7).
- ZME/LCHDR/CSC: `drv_pq_set_zme` (8), `drv_pq_set_vpss_zme` (9), `drv_pq_set_vpss_lchdr` (10), `drv_pq_get_csc_coef` (11), `drv_pq_get_8bit_csc_coef` (12), `drv_pq_get_wbc_info` (13), `drv_pq_set_alg_calc_cfg` (14), `drv_pq_set_vdp_alg_calc_cfg` (15).
- Picture/Video Settings: `drv_pq_{get,set}_{hd,sd}_picture_setting` (16..19), `drv_pq_{get,set}_{hd,sd}video_setting` (20..23).
- VDP ZME / GFX / HDR / MCDI: `drv_pq_get_vdp_zme_coef` (24), `drv_pq_get_vdp_zme_strategy` (25), `drv_pq_set_gfx_zme` (26), `drv_pq_set_gfx_csc_coef` (27), `drv_pq_get_gfx_hdr_cfg` (28), `drv_pq_get_hdr_cfg` (29), `drv_pq_get_mcdi_split_mode` (30).

### 2.2 Per-Source-Mode Enable Policy (`g_pq_soft_reg`, 42 entries)
`g_pq_soft_reg` is identical across `stock`, `802`, and retail flash `pqparam`. Soft addresses `0xfffe1xxx` encode default per-source enables (`1 = SD`, `2 = HD`, `3 = UHD`), parsed by `pq_table_process_init_soft_table`:

| Soft Addresses | AlgID | Module | SD (`src=1`) | HD (`src=2`) | UHD (`src=3`) | Notes |
|---|---:|---|:---:|:---:|:---:|---|
| `0xfffe0001/5/9` | `0` | IFMD | — | — | — | `ip_detect=0`, `frm_rate_thr_l=23800` (`0x5cf8`), `frm_rate_thr_h=24200` (`0x5e88`) (24p film window) |
| `0xfffe0201..203` | `11` | CSC ColorTemp | `50` | `50` | `50` | Default R/G/B color temperature gains (`50` = neutral) |
| `0xfffe1001..003` | `0` | IFMD | `1` | `1` | `0` | Enabled for SD/HD interlaced; off on UHD |
| `0xfffe1011..013` | `1` | TNR/MCNR | `1` | `1` | `0` | Enabled for SD/HD; off on UHD |
| `0xfffe1021..023` | `2` | SNR | `1` | `0` | `0` | Enabled for SD only by default |
| `0xfffe1027..029` | `23` | VPSS LCHDR | `1` | `1` | `1` | Enabled for all resolutions when HDR conversion needed |
| `0xfffe1031..033` | `3` | DB | `1` | `0` | `0` | Enabled for SD only by default |
| `0xfffe1041..043` | `4` | DR (absent) | `0` | `0` | `0` | Unregistered |
| `0xfffe1051..053` | `5` | DM | `1` | `0` | `0` | Enabled for SD only by default |
| `0xfffe1071..073` | `7` | SHARP | `1` | `1` | `0` | Enabled for SD/HD; off on UHD |
| `0xfffe1081..083` | `8` | ACC | `1` | `1` | `1` | Enabled across SD/HD/UHD |
| `0xfffe1091..093` | `9` | LCACM | `1` | `1` | `1` | Enabled across SD/HD/UHD (bootarg `noacmuhd` forces UHD=0) |
| `0xfffe1111..113` | `11` | CSC | `1` | `1` | `1` | Always on |
| `0xfffe1141..143` | `14` | DS (absent) | `1` | `1` | `1` | Unregistered |

---

## 3. Boot-Time & Modeset Initialization Architecture

### 3.1 Boot Sequence (`drv_pq_init`)
1. Allocates `PQ_FLASH_BIN` (`0x2aae0` bytes) and queries PDM `pqparam` partition (header version `"1.0.2.0"`, chip `"GK6323V100C"`, byte-sum checksum over `[0x564..0x2aadf]`). On missing/invalid flash bin, falls back identically to built-in `g_phy_reg_default` / `g_pq_soft_reg`.
2. Sets neutral picture/video defaults: brightness/contrast/hue/saturation = `50` (`0x32`, packed `0x00320032`), color temp / video settings = `128` (`0x80`, packed `0x00800080`).
3. Registers all 17 active algorithms via `pq_mng_register_*`.
4. Calls `pq_hal_init()`:
   - Allocates shadow register images `g_vpss_reg_local` (`62,772` B = `0xf534`) and `g_vdp_reg_local` (`58,676` B = `0xe534`).
   - Allocates a 4 KiB DMA buffer **`PQ_VDP_SHARP_CFG`** (`g_sharp_cfg_buff`, 4,096 B) for VDP Sharpen coef DMA channel 4 (`0x0e24`).
5. Calls `pq_table_init_pqtable()` -> indexes `g_phy_reg` (`2,560` max slots; 1,210 populated in kernel, 1,174 in flash) and applies `g_pq_soft_reg` (`42` entries).
6. Calls every registered module's `init()` vtable slot (`+0x000`):
   - **10 modules invoke `pq_table_init_phy_list()`** into the local shadow image: `dei (13)`, `ifmd (0)`, `lcacm (9)`, `acc (8)`, `tnr (1)`, `snr (2)`, `sharp (7)`, `db (3)`, `dm (5)`, `art_ds (15)`.
   - **Dynamic LUT/DMA initializers run alongside**: `pq_mng_init_zme` & `pq_mng_init_gfx_zme` (MMZ ZME coef banks), `pq_mng_init_tnr` (`pq_hal_set_tnrblending_alpha_lut`), `pq_mng_init_snr` (`pq_hal_set_snrmotion_edge_lut`, `pq_hal_set_snrratio_map`), `pq_mng_init_lcacm` (`pq_hal_init_lcacm`), `pq_mng_init_acc` (`pq_hal_set_acc_para`, `pq_mng_set_acc_level(50)`), `pq_mng_init_hdr` / `pq_mng_init_gfx_hdr` (HDR coef tables).

### 3.2 Hardware Flush Spans (`pq_hal_update_vdp_pq` & `pq_hal_update_vpss_pq`)
When VDP or VPSS first attaches its hardware base/node pointer, the PQ driver copies **only these exact spans** from shadow memory:

**VDP (`pq_hal_update_vdp_pq`, `0x441ed0`) — 7 spans into `0xf8cc0000`:**
| Offset | Word Count | Byte Range | Sub-Block |
|---|---:|---|---|
| `0x22f8` | 1 | `0x22f8` | `ART_DS` V0 ZME1 H-Luma shoot control |
| `0x2300` | 1 | `0x2300` | `ART_DS` V0 ZME1 V-Luma shoot control |
| `0x24f8` | 1 | `0x24f8` | `ART_DS` V0 ZME2 H-Luma shoot control |
| `0x2500` | 1 | `0x2500` | `ART_DS` V0 ZME2 V-Luma shoot control |
| `0x7000` | 20 | `0x7000..0x704c` | `SHARP` (note `0x7004..0x704c` also DMA-loaded via CHN04) |
| `0x7200` | 16 | `0x7200..0x723c` | `ACC` config + 3×9 LUTs + pix_total |
| `0xb800` | 8 | `0xb800..0xb81c` | `LCACM` 4-region chroma offset block |

**VPSS (`pq_hal_update_vpss_pq`, `0x441d94`) — 8 spans into each VPSS command node:**
| Node Offset | Word Count | Byte Range | Sub-Block |
|---|---:|---|---|
| `0x1000` | 53 | `0x1000..0x10d0` | `DEI` core + motion-adaptive parameters |
| `0x10d8` | 12 | `0x10d8..0x1104` | `IFMD` film-mode detection parameters *(note `0x10d4` is also in `g_phy_reg_default`)* |
| `0x1108` | 50 | `0x1108..0x11cc` | `MCDI` motion-compensated DEI parameters |
| `0x2100` | 15 | `0x2100..0x2138` | `DB/DM/SNR` master control (`0x2100`) + `DB` core |
| `0x2150` | 12 | `0x2150..0x217c` | `DB` thresholds & LUTs |
| `0x2190` | 20 | `0x2190..0x21dc` | `DM` de-mosquito parameters & LUTs |
| `0x2300` | 56 | `0x2300..0x23dc` | `SNR` core (`0x2300..0x2308`), **ratio map (`0x230c..0x2348`)**, **motion-edge LUT (`0x2360..0x23dc`)** |
| `0x3800` | 96 | `0x3800..0x397c` | `TNR/MCNR` core (`0x3800..0x390c`) + **blending alpha LUT (`0x3940..0x397c`)** |

*(VPSS `LCHDR` `0x2400..0x2680` is programmed per-job via `drv_pq_set_vpss_lchdr` / `vpss_hal_lchdr_config` rather than `pq_hal_update_vpss_pq`.)*

### 3.3 VDP Parameter/Coefficient DMA Channel Table (`0xf8cc0e04..0x0efc`, Trigger `0xf8cc0f00`)
Each DMA channel `N` (`0..31`) has its 32-bit physical address register at `0x0e04 + N * 8` (`vdp_para_set_para_addr_vhd_chnNN`) and self-clearing trigger bit `BIT(N)` in `VDP_PARA_UP_VHD (0x0f00)` (populated by `vdp_drv_coef_buf_addr_distribute`):

| CHN | Addr Reg | `0x0f00` Bit | Consumer Block | Linux 6.18 Usage |
|---:|---|---:|---|---|
| `0` | `0x0e04` | `BIT(0)` | V0 ZME1 H-Luma coef | `GK6323_V0_HLCOEFAD` |
| `1` | `0x0e0c` | `BIT(1)` | V0 ZME1 V-Luma coef | `GK6323_V0_VLCOEFAD` |
| `2` | `0x0e14` | `BIT(2)` | V0 ZME1 H-Chroma coef (`addr+256`) | `GK6323_V0_HCCOEFAD` |
| `3` | `0x0e1c` | `BIT(3)` | V0 ZME1 V-Chroma coef (`addr+256`) | `GK6323_V0_VCCOEFAD` |
| `4` | `0x0e24` | `BIT(4)` | **VDP SHARP coef (`0x7004..0x704c`, 76 B)** (`vdp_vid_set_shp_para_up`) | Unused |
| `5` | `0x0e2c` | `BIT(5)` | V0 ZME2 H-Luma coef | `GK6323_V0_ZME2_HLCOEFAD` |
| `6` | `0x0e34` | `BIT(6)` | V0 ZME2 V-Luma coef | `GK6323_V0_ZME2_VLCOEFAD` |
| `7` | `0x0e3c` | `BIT(7)` | V0 ZME2 H-Chroma coef (`addr+256`) | `GK6323_V0_ZME2_HCCOEFAD` |
| `8` | `0x0e44` | `BIT(8)` | V0 ZME2 V-Chroma coef (`addr+256`) | `GK6323_V0_ZME2_VCCOEFAD` |
| `9` | `0x0e4c` | `BIT(9)` | **VHDR DCOEF (Tmap+Smap LUT)** (`vdp_gkhdr_v_set_dpara_upd`) | `GK6323_VHDR_DCOEF_ADDR` |
| `10` | `0x0e54` | `BIT(10)` | **VHDR SCOEF (Degamma+Gamma LUT)** (`vdp_gkhdr_v_set_spara_upd`) | `GK6323_VHDR_SCOEF_ADDR` |
| `11` | `0x0e5c` | `BIT(11)` | WBC_DHD H-ZME coef | Defined (`GK6323_WBC_HZME_COEFAD`) |
| `12` | `0x0e64` | `BIT(12)` | WBC_DHD V-ZME coef | Defined (`GK6323_WBC_VZME_COEFAD`) |
| `13` | `0x0e6c` | `BIT(13)` | *(unused in stock)* | Unused |
| `14` | `0x0e74` | `BIT(14)` | **GHDR Tmap LUT** (`vdp_gkhdr_g_set_tmp_para_upd`) | `GK6323_GHDR_TMAP_COEF_ADDR` |
| `15` | `0x0e7c` | `BIT(15)` | **GHDR Gamma LUT** (`vdp_gkhdr_g_set_gmm_para_upd`) | `GK6323_GHDR_GMM_COEF_ADDR` |
| `16` | `0x0e84` | `BIT(16)` | **GP0 GFX ZME coef** (`vdp_gp_set_para_upd`) | `GK6323_GP0_ZME_COEFAD` |
| `17` | `0x0e8c` | `BIT(17)` | Secondary coef buffer slot (allocated in `vdp_drv_coef_buf_addr_distribute`) | Unused |
| `18` | `0x0e94` | `BIT(18)` | Secondary coef buffer slot (shares base with CHN17) | Unused |
| `19` | `0x0e9c` | `BIT(19)` | V0 multi-region parameter update (`vdp_vid_set_region_para_up`) | Unused |

*(Note: `pq_hal_para_set_shp_para_up` at stock `0x45ff68` has an unused vendor bug writing `0x0f00 | 0x10` back to `0x7000`; actual hardware updates use `vdp_vid_set_shp_para_up` called from `xdp_drv_set_reg_up`, which correctly writes `BIT(4)` to `0x0f00`.)*

---

## 4. VDP (`0xf8cc0000`) PQ Hardware Register Atlas

### 4.1 Video HDR (`VHDR`, `AlgID 18`) & Video CSC (`AlgID 11`) — `0xb000..0xb748`
On GK6323V100C, V0 and V1 Video CSC are fused into the front-end (`Y2R`, `0xb000..0xb084`) and back-end (`R2Y`, `0xb700..0xb748`) of `VHDR`.
- **Bypass / Neutral SDR RGB output**: `0xb000 = BIT(0) | (v0_en<<4) | (v1_en<<5)` (`v0/v1_vhdr_en = 0`), `0xb100 = 0`, `0xb200 = 0`, `0xb300 = 0`, `0xb400 = 0`, `0xb500 = 0`, `0xb600 = 0`, `0xb700 = 0`.
- **User Picture Controls (`brightness`, `contrast`, `saturation`, `hue`, `color_temp`)**: `pq_mng_calc_csccoef` / `pq_hal_cal_csccoef_rgbto_ycb_cr` folds `brightness` (into output DC offset), `contrast` (into 3×3 matrix rows), `saturation` and `hue` (`cos`/`sin` rotation of Cb/Cr columns via `g_cos_table`), and RGB `color_temp` gains directly into the 15-bit signed `Y2R` (`0xb004..0xb048`) or `R2Y` (`0xb704..0xb724`) 3×3 matrix and 11-bit DC offsets. Neutral values are `50` (`0..100` scale, mapped via `(val * 255 + 50) / 100` -> `128`).
- **Linux Status**: `VHDR` = `ALREADY_IMPLEMENTED` (`histb-vdp-hdr.c`); `CSC` = `PARTIAL` (BT.601/709/2020 full/limited matrices implemented in `histb_gk6323_video_csc`; user picture/color-temp controls not exposed).

| Offset | Name | Bitfields | Notes / Neutral & Active Values |
|---|---|---|---|
| `0xb000` | `VHDR_Y2R_CTRL` | `[0]` `y2r_en`, `[1]` `ck_gt_en`, `[2]` `v0_cl_en`, `[3]` `v1_cl_en`, `[4]` `v0_y2r_en`, `[5]` `v1_y2r_en`, `[6]` `v0_vhdr_en`, `[7]` `v1_vhdr_en`, `[12]` `vdemo_en`, `[13]` `vdemo_mode`, `[31:16]` `vdemo_pos` | V0/V1 Y2R & VHDR master gate |
| `0xb004..0xb024` | `Y2R_V0_COEF0..8` | `[14:0]` signed 15-bit Q12 matrix (`00..22`) | 10-bit lim BT.709: `[4784,0,7365, 4784,-876,-2190, 4784,8678,0]` |
| `0xb028..0xb048` | `Y2R_V1_COEF0..8` | `[14:0]` signed 15-bit Q12 matrix (`00..22`) | V1 independent CSC matrix |
| `0xb04c` | `Y2R_SCALE2P` | `[2:0]` `v0_scale2p`, `[6:4]` `v1_scale2p` | `0x44` (`4` = `>>12` for Q12 on both V0 & V1) |
| `0xb050..0xb064` | `Y2R_V0_DC` | `[10:0]` signed 11-bit `idc0..2` (`0xb050..58`), `odc0..2` (`0xb05c..64`) | 10-bit lim: `[-64,-512,-512, 0,0,0]`; full: `[0,-512,-512, 0,0,0]` |
| `0xb068..0xb07c` | `Y2R_V1_DC` | `[10:0]` signed 11-bit `idc0..2`, `odc0..2` | V1 DC offsets |
| `0xb080` | `Y2R_CLIP_MIN` | `[9:0]` `v0_clip_min`, `[25:16]` `v1_clip_min` | `0x00000000` |
| `0xb084` | `Y2R_CLIP_MAX` | `[9:0]` `v0_clip_max`, `[25:16]` `v1_clip_max` | `0x03ff03ff` |
| `0xb100` | `VHDR_CTRL` | `[0]` `vhdr_en`, `[1]` `vhdr_gamut_bind`, `[2]` `vhdr_ck_gt_en` | `0` = bypass; `0x5` (LUT/CTM) or `0x7` (full HDR) |
| `0xb200..0xb228` | `VHDR_DEGMM_*` | `0xb200[0]` `degmm_en`; `0xb204[0]` `rd_en`; `0xb208` `para_data`; `0xb20c/10` `x1..8_step` (3b @ `0/8/16/24`); `0xb214..20` `x1..8_pos` (`[9:0]`,`[25:16]`); `0xb224/28` `x1..8_num` (6b @ `0/8/16/24`) | 64-entry 21-bit LUT via CHN10 (`0x0e54`). Knots: `step=[0,1,2,3,4,5,4,0]`, `pos=[0,0,16,96,640,928,1023,1023]`, `num=[0,0,4,14,48,57,63,63]` |
| `0xb300..0xb348` | `VHDR_GAMUT_*` | `0xb300[0]` `gamut_en`; `0xb304..24[15:0]` signed 16b 3×3 coef; `0xb328[2:0]` `scale`; `0xb32c..40[21:0]` `idc0..2`/`odc0..2`; `0xb344..48[20:0]` `clip_min`/`max` (`0..0x1fffff`) | BT.2020↔BT.709 or DRM CTM (`scale=6` -> `>>14` Q14) |
| `0xb400..0xb498` | `VHDR_TMAP/SMAP_*` | `0xb400[0]` `tmap_en`; `0xb404[0]` `tmap_rd_en`, `[1]` `sm_rd_en`; `0xb408/0c` `para_data`; `0xb410/14` `vtmap_x1..8_step` (5b); `0xb418..34[20:0]` `vtmap_x1..8_pos`; `0xb438/3c` `vtmap_x1..8_num` (6b); `0xb440/44` `vsmap_x1..8_step`; `0xb448..64` `vsmap_x1..8_pos`; `0xb468/6c` `vsmap_x1..8_num`; `0xb470..78` `luma_coef0..2`; `0xb47c` `luma_scale` (`4`); `0xb480` `coef_scale`; `0xb484/88` `clip_min/max`; `0xb48c..94` `out_dc0..2`; `0xb498` `mix_alpha` | 64-entry Tmap + 32-entry Smap via CHN09 (`0x0e4c`) |
| `0xb500..0xb538` | `VHDR_GMM_*` | `0xb500[0]` `gmm_en`; `0xb504[0]` `rd_en`; `0xb508` `para_data`; `0xb50c/10` `x1..8_step`; `0xb514..30[20:0]` `x1..8_pos`; `0xb534/38` `x1..8_num` | 64-entry 12-bit LUT via CHN10 (`0x0e54` + 176 B). Knots: `step=[5,7,9,10,11,13,15,17]`, `pos=[128,1024,2048,6144,16384,131072,655360,2097151]`, `num=[4,11,13,17,22,36,52,63]` |
| `0xb600..0xb624` | `VHDR_DITHER_*` | `0xb600`: `[1:0]` `tap_mode`, `[2]` `domain_mode`, `[3]` `round`, `[4]` `mode`, `[5]` `en`, `[6]` `round_unlim`; `0xb604`: `[15:0]` `thr_min`, `[31:16]` `thr_max`; `0xb608..14[30:0]` `sed_y0/u0/v0/w0`; `0xb618..24[30:0]` `sed_y1/u1/v1/w1` | Active HDR: `thr=0xffff0000`, `sed0=0xffff`, `sed1=0x7f8dcf00`, `ctrl=BIT(5)\|BIT(4)\|BIT(3)` (`0x38`) |
| `0xb700..0xb748` | `VHDR_R2Y_*` | `0xb700[0]` `r2y_en`, `[1]` `cadj_en`; `0xb704..24[14:0]` signed 15b 3×3 coef; `0xb728[2:0]` `scale2p`; `0xb72c..40[10:0]` `idc0..2`/`odc0..2`; `0xb744` `[9:0]` `ymin`, `[19:10]` `cmin`; `0xb748` `[9:0]` `ymax`, `[19:10]` `cmax` | `0` when HDMI runs RGB internal bus; enabled if VDP outputs YCbCr |

### 4.2 Graphics HDR (`GHDR`, `AlgID 19`) & Graphics CSC (`AlgID 16`) — `0xd000..0xd548`
- **Bypass / Neutral SDR RGB output**: `0xd000 = 0`, `0xd100 = 0`, `0xd200 = 0`, `0xd300 = 0`, `0xd400 = 0`, `0xd500 = 0`.
- **Graphics CSC (`AlgID 16`)**: `pq_mng_set_gfx_csc` routes GP0 (`layer=0`) exclusively to `pq_hal_set_gfx_gdm_csc` -> `0xd500..0xd548` (`scale2p = 5` = Q13, `clip_min = 0`, `clip_max = 1023`). Non-zero `layer` calls `pq_hal_set_gfx_csc` which is a no-op stub returning `0`.
- **Linux Status**: `GHDR` = `ALREADY_IMPLEMENTED` (`histb-vdp-hdr.c`); `GFX_CSC` = `PARTIAL` (BT.601 CVBS R2Y implemented in `gk6323_cvbs_program`; no user pic/color-temp controls).

| Offset | Name | Bitfields | Notes |
|---|---|---|---|
| `0xd000` | `GHDR_CTRL` | `[0]` `ghdr_en`, `[1]` `degmm_en` (fixed sRGB EOTF), `[2]` `ck_gt_en`, `[12]` `demo_en`, `[13]` `demo_mode`, `[31:16]` `demo_pos` | SDR-on-HDR OSD: `0x7` (`en\|degmm\|ck_gt`) |
| `0xd100..0xd130` | `GHDR_GAMUT_*` | `0xd100[0]` `gamut_en`; `0xd104..24[15:0]` signed 16b 3×3 coef; `0xd128[2:0]` `scale` (`6`); `0xd12c[15:0]` `clip_min` (`0`); `0xd130[15:0]` `clip_max` (`0xffff`) | BT.709->BT.2020 or DRM CTM |
| `0xd200..0xd23c` | `GHDR_TMAP_*` | `0xd200[0]` `tmap_en`; `0xd204[0]` `rd_en`; `0xd208` `para_data`; `0xd20c` `x1..4_step` (4b @ `0/8/16/24`); `0xd210..1c[15:0]` `x1..4_pos`; `0xd220` `x1..4_num` (5b @ `0/8/16/24`); `0xd224..2c[15:0]` `luma_coef0..2`; `0xd230[3:0]` `luma_scale` (`12`); `0xd234[3:0]` `coef_scale` (`15` PQ / `8` HLG); `0xd238/3c[15:0]` `clip_min/max` (`0..0xffff`) | 32-entry 16-bit LUT via CHN14 (`0x0e74`) |
| `0xd300..0xd328` | `GHDR_GMM_*` | `0xd300[0]` `gmm_en`; `0xd304[0]` `rd_en`; `0xd308` `para_data`; `0xd30c/10` `x1..8_step` (4b); `0xd314..20` `x1..8_pos` (`[15:0]`,`[31:16]`); `0xd324/28` `x1..8_num` (6b) | 64-entry 12-bit LUT via CHN15 (`0x0e7c`). Knots: `step=[0,2,4,5,6,8,10,12]`, `pos=[4,32,64,192,512,4096,20480,65535]`, `num=[4,11,13,17,22,36,52,63]` |
| `0xd400..0xd424` | `GHDR_DITHER_*` | `0xd400`: `[1:0]` `tap_mode`, `[2]` `domain_mode`, `[3]` `round`, `[4]` `mode`, `[5]` `en`, `[6]` `round_unlim`; `0xd404`: `thr_min/max`; `0xd408..24[30:0]` `sed_y0..w1` | Active HDR: `thr=0xffff0000`, `sed0=0x7fffffff`, `sed1=0x7f8dcf00`, `ctrl=0x38` |
| `0xd500..0xd548` | `GHDR_R2Y_*` (GDM CSC) | `0xd500[0]` `r2y_en`; `0xd504..24[14:0]` signed 15b Q13 coef; `0xd528[2:0]` `scale2p` (`5`); `0xd52c..40[10:0]` `idc0..2`/`odc0..2`; `0xd544/48[9:0]` `clip_min/max` (`0`/`1023`) | Active on CVBS (BT.601 lim) or YCbCr HDMI |

### 4.3 VDP Video ZME1 / ZME2 / HPZME (`AlgID 12`), GP0 ZME (`AlgID 17`), WBC ZME & WBC CSC/Dither
- **Linux Status**: V0 HPZME/ZME1/ZME2 & GP0 ZME = `ALREADY_IMPLEMENTED`; WBC ZME/CSC/Dither = `NOT_IMPLEMENTED_IN_LINUX` (WBC unused in Linux).

| Block | Offset | Bitfields & Function |
|---|---|---|
| **V0 HPZME** | `0x2100` | `[0]` `ck_gt_en`, `[29]` `mode`, `[31]` `hpzme_en` (2× horizontal pre-decimation when `sw > 4*dw`) |
| | `0x2104` | `[9:0]` `coef0` (`6`), `[19:10]` `coef1` (`52`), `[29:20]` `coef2` (`6`) |
| **V0 ZME1** | `0x22c0` (`HSP`) | `[23:0]` `hratio`, `[24]` `hfir_order`, `[25]` `hchfir_en`, `[26]` `hlfir_en`, `[27]` `non_lnr_en`, `[28]` `hchmid_en`, `[29]` `hlmid_en`, `[30]` `hchmsc_en`, `[31]` `hlmsc_en` |
| | `0x22c4..22d4` | `0x22c4[27:0]` `hl_offset`, `0x22c8[27:0]` `hc_offset`, `0x22cc/d0[21:0]` `non_lnr_delta`, `0x22d4` `[11:0]/[23:12]` `non_lnr_zone_end` |
| | `0x22d8` (`VSP`) | `[0]` `ck_gt_en`, `[20:19]` `in_fmt` (`1`=4:2:0, `0`=4:2:2), `[22:21]` `out_fmt`, `[23]` `vchfir_en`, `[24]` `vlfir_en`, `[28]` `vchmid_en`, `[29]` `vlmid_en`, `[30]` `vchmsc_en`, `[31]` `vlmsc_en` |
| | `0x22dc..22e8` | `0x22dc[15:0]` `vratio`, `0x22e0/e4` `v_offset`/`vb_offset` (`[31:16]` luma, `[15:0]` chroma), `0x22e8` `[11:0]` `out_w-1`, `[27:16]` `out_h-1` |
| **V0 ZME2** | `0x24c0..24e8` | Identical layout to ZME1 at `+0x200` (`0x24d8[25]` adds `vfir_one_tap_en`); `0x24e8` is `zme2_out_reso` (also aliased by dead `vdp_vid_set_sr_out_reso`). Coefs via CHN05..08 (`0x0e2c..0x0e44`). |
| **GP0 ZME** | `0x6a00` | `[15:0]` `out_width-1`, `[16]` `ck_gt_en` |
| | `0x6a04` (`HSP`) | `[23:0]` `hratio`, `[24]` `hfir_order`, `[25]` `hafir_en`, `[26]` `hfir_en`, `[28]` `hchmid_en`, `[29]` `hlmid_en`, `[30]` `hamid_en`, `[31]` `hsc_en` |
| | `0x6a08/0c` | `[27:0]` `hor_loffset`, `[27:0]` `hor_coffset` |
| | `0x6a10` | `[15:0]` `out_height-1`, `[18]` `out_pro` (`1`=progressive, `0`=interlaced CVBS) |
| | `0x6a14` (`VSP`) | `[23]` `vafir_en`, `[24]` `vfir_en`, `[25]` `vfir1tap_en`, `[26]` `vfir2tap_en`, `[28]` `vchmid_en`, `[29]` `vlmid_en`, `[30]` `vamid_en`, `[31]` `vsc_en` |
| | `0x6a18/1c` | `0x6a18[15:0]` `vratio`, `0x6a1c` `[31:16]` `vtp_offset`, `[15:0]` `vbtm_offset` |
| | `0x6a20/24` | APB coef readback debug (`0x6a20[6:0]` `hf_ren_a/b`, `vf_ren`, `lcti_*_ren`, `0x6a24[7:0]` `coef_raddr` — unused) |
| **WBC ZME** | `0x6080..0x60ac` | HZME (`0x6080` `[15:0]` out_w, `[16]` ck_gt, `[19:17]` out_fmt; `0x6084` HSP; `0x6088/8c` HL/HC offset; `0x60a4..ac` APB debug) |
| | `0x6300..0x6318` | VZME (`0x6300` `[11:0]` out_h, `[12]` out_pro, `[13]` out_fld, `[14]` ck_gt; `0x6304` VSP; `0x6308` vratio; `0x630c/10` V/VB offset) |
| **WBC CSC & Dither** | `0x6100..0x6118` | `0x6100[27]` `csc_en`, `[8:0]/[17:9]/[26:18]` `idc0..2`; `0x6104` `odc0..2`; `0x6108..18` packed 15b `[14:0],[30:16]` 3×3 coefs |
| | `0x6280..0x6288` | `0x6280`: `[31]` `dither_en`, `[30]` `mode`, `[29]` `round_en`; `0x6284/88` packed 8b dither coefs |
| **DHD0 / DATE Clip** | `0xc608/0xc60c` | HDMI INTF clip min/max (`[9:0]`, `[19:10]`, `[29:20]`; `0` / `0x3fffffff` full range) |
| | `0xca10/0xca14` | DATE CVBS clip min/max (`+ ch*0x200`) |

### 4.4 ART_DS — V0 ZME1/ZME2 Anti-Ringing / Shoot Control (`AlgID 15`) — `0x22f8..0x2504`
- **Hardware Function**: Ringing suppression (deshoot) for V0 ZME1 (`0x22f8..0x2304`) and V0 ZME2 (`0x24f8..0x2504`). Enabled during scaling by `vdp_drv_set_vid_zme1`/`2` -> `vdp_vid_set_zme{,2}_shoot_ctrl_enable`.
- **Bypass**: Bit `17 = 0` (hardware reset value `0x00000000` is clean bypass).
- **Linux Status**: `NOT_IMPLEMENTED_IN_LINUX` (safe at reset=0; optional polish for sharper/cleaner scaling).

| Offset | Channel | Bitfields (identical across all 8 regs) | Stock Factory Default (`g_phy_reg_default`) |
|---|---|---|---|
| `0x22f8` | V0 ZME1 H-Luma | `[7:0]` `cor_ing` (`0x20`), `[13:8]` `gain` (`0x20`), `[14]` `flatdect_mode` (`1`), `[15]` `shoot_ctrl_mode` (`1`), `[16]` `chroma_flag` (`0` luma / `1` chroma), `[17]` `shoot_ctrl_en` (`1`) | `0x0002e020` |
| `0x22fc` | V0 ZME1 H-Chroma | Same (`vdp_vid_set_zme_shoot_ctrl_enable` sets `BIT(16)=1`) | *(programmed by VDP HAL when chroma shoot enabled)* |
| `0x2300` | V0 ZME1 V-Luma | Same | `0x0002e020` |
| `0x2304` | V0 ZME1 V-Chroma | Same (`BIT(16)=1`) | *(programmed by VDP HAL)* |
| `0x24f8` | V0 ZME2 H-Luma | Same | `0x0002e020` |
| `0x24fc` | V0 ZME2 H-Chroma | Same (`BIT(16)=1`) | *(programmed by VDP HAL)* |
| `0x2500` | V0 ZME2 V-Luma | Same | `0x0002e020` |
| `0x2504` | V0 ZME2 V-Chroma | Same (`BIT(16)=1`) | *(programmed by VDP HAL)* |

### 4.5 VDP Sharpen (`AlgID 7`) — `0x7000..0x704c` (+ DMA CHN04 `0x0e24`)
- **Hardware Function**: 2D directional peaking + edge enhancement + shoot limiting on V0 (stride `0x800` for theoretical channel 1; only V0 `0x7000` is active). `0x7000` is written directly via MMIO; `0x7004..0x704c` (19 words = 76 B) are shadowed in `g_sharp_cfg_buff` and DMA-fetched via CHN04 (`0x0e24` + `0x0f00 BIT(4)`).
- **Bypass**: `0x7000[1] = 0` (`sharp_en = 0`). Reset value `0` is clean bypass.
- **Linux Status**: `NOT_IMPLEMENTED_IN_LINUX` (safe at reset=0; optional enhancement).

| Offset | Bitfields (proven via `vdp_shp_set_*` & `pq_hal_*sharp*`) | Factory Default SD (`src=1`) | Factory Default HD (`src=2`) |
|---|---|---|---|
| `0x7000` | `[0]` `demo_en`, `[1]` `sharp_en`, `[2]` `demo_mode`, `[18:3]` `demo_pos`, `[19]` `ensctrl`, `[20]` `peak_en`, `[21]` `detec_en`, `[22]` `hfreq_en_h`, `[23]` `hfreq_en_v`, `[24]` `hfreq_en_d`, `[28:26]` `winsize_h`, `[31:29]` `winsize_v` | `0x48f80000` (`en=0` until `pq_hal_enable_sharp`) | `0x49f80000` |
| `0x7004` | `[9:0]` `peak_gain`, `[19:10]` `edge_gain`, `[27:20]` `dir_gain`, `[30:28]` `winsize_d` | `0x208c0100` *(dst=2:`0x0002c160`, dst=3:`0x000c01c8`, dst=4/5:`0x00040190`)* | `0x20820060` |
| `0x7008` | `[7:0]` `hfreq_thr_h`, `[15:8]` `hfreq_thr_v`, `[23:16]` `hfreq_thr_d`, `[31:24]` `dir_thr` | `0x14600000` | `0x03600f0f` |
| `0x700c` | `[8:0]` `gain_pos_h`, `[17:9]` `gain_pos_v`, `[26:18]` `gain_pos_d` | `0x02010080` | `0x02010080` |
| `0x7010` | `[8:0]` `gain_neg_h`, `[17:9]` `gain_neg_v`, `[26:18]` `gain_neg_d` | `0x02010080` | `0x02010080` |
| `0x7014` | `[7:0]` `over_thr_h`, `[15:8]` `over_thr_v`, `[23:16]` `over_thr_d`, `[31:24]` `under_thr_h` | `0x0f0f0f0f` | `0x0f0f0f0f` |
| `0x7018` | `[7:0]` `under_thr_v`, `[15:8]` `under_thr_d`, `[23:16]` `shoot_thr_h`, `[31:24]` `shoot_thr_v` | `0x60600f0f` | `0x60600f0f` |
| `0x701c` | `[7:0]` `coringzero_h`, `[15:8]` `coringzero_v`, `[23:16]` `coringzero_d`, `[31:24]` `shoot_thr_d` | `0x60020303` | `0x60020203` |
| `0x7020` | `[4:0]` `coringratio_h`, `[9:5]` `coringratio_v`, `[14:10]` `coringratio_d`, `[22:15]` `coringthr_h`, `[30:23]` `coringthr_v` | `0x0383bdef` | `0x0383bdef` |
| `0x7024` | `[2:0]` `sctrl_h`, `[5:3]` `sctrl_v`, `[8:6]` `sctrl_d`, `[16:9]` `coringthr_d`, `[24:17]` `gradcontrastthr` | `0x00800fb6` | `0x00800fb6` |
| `0x7028` | `[7:0]/[15:8]/[23:16]/[31:24]` positive limit/blend thresholds | `0x80404040` | `0x80404040` |
| `0x702c` | `[7:0]` `boundpos_h`, `[15:8]` `boundpos_v`, `[23:16]` `boundpos_d`, `[31:24]` `bound_mix` | `0x80707070` | `0x80707070` |
| `0x7030..0x7038` | Signed 9-bit negative bounds (`[8:0]` H, `[17:9]` V, `[26:18]` D; `0x7038` = `boundneg_h/v/d`) | `0x070381c0`, `0x06030180`, `0x06432190` | Same |
| `0x703c` | `[7:0]` `edge_over_thr`, `[15:8]` `edge_under_thr`, `[23:16]` `edge_mixratio`, `[31:24]` `edge_gain_max` | `0x80800a0a` | `0x80800a0a` |
| `0x7040` | `[7:0]` `edge_ei0`, `[15:8]` `edge_ei1`, `[23:16]` `edge_eiratio`, `[30:24]` `ushootratioe` | `0x10046444` | `0x10046444` |
| `0x7044` | `[9:0]` `gradminthrl`, `[19:10]` `gradminthrh`, `[27:20]` `gradminslop` | `0x0040a008` | `0x0040a008` |
| `0x7048` | `[9:0]` `gradminthr`, `[25:10]` `chessboardthr` | `0x00190010` | `0x00190010` |
| `0x704c` | `[8:0]` `gradcontrastslop`, `[15:9]` `ushootratiot`, `[22:16]` `oshootratioe`, `[29:23]` `oshootratiot` | `0x3fff2004` | `0x3fff2004` |

### 4.6 VDP ACC — Auto Contrast Control (`AlgID 8`, DCI Slot) — `0x7200..0x733c`
- **Hardware Function**: Dynamic luma contrast curve mapping (3 curves × 9 10-bit knots for low/mid/high luminance bands) + hardware 3-band + 64-bin luminance histogram readback (`pq_hal_get_acchistgram`, also feeds dynamic HDR tone-mapping). Replaces CV200 DCI.
- **Bypass**: `0x7200[31] = 0` (`acc_en = 0`). Reset value `0` is clean bypass.
- **Linux Status**: `NOT_IMPLEMENTED_IN_LINUX` (safe at reset=0; optional enhancement).

| Offset | Name | Bitfields | Factory Default (`g_phy_reg_default`) |
|---|---|---|---|
| `0x7200` | `ACC_CFG` | `[9:0]` `thd_low` (`0x190`), `[19:10]` `thd_high` (`0x26c`), `[29:20]` `thd_med_low` (`0x118`), `[30]` `acc_mode` (`0`), `[31]` `acc_en` (`1`) | `0x9189b190` (neutral: `0x1189b190` with `en=0`) |
| `0x7204` | `ACC_CTRL` | `[9:0]` `thd_med_high` (`0x2e4`), `[12]` `acc_rst`, `[13]` `ck_gt_en` | `0x000002e4` |
| `0x7208` | `ACC_DEMO` | `[0]` `demo_en`, `[1]` `demo_mode`, `[15:4]` `demo_split_point` | `0x00000000` |
| `0x720c..0x7214` | `ACC_LOW_TAB0..2` | 9×10-bit knots packed 3 per word (`[9:0]`, `[19:10]`, `[29:20]`) | `0x12d25400`, `0x28d925bb`, `0x3ffe7731` |
| `0x7218..0x7220` | `ACC_MID_TAB0..2` | 9×10-bit knots packed 3 per word | `0x0c516c00`, `0x2b17fd55`, `0x3ffea747` |
| `0x7224..0x722c` | `ACC_HIGH_TAB0..2` | 9×10-bit knots packed 3 per word | `0x0d919400`, `0x24d72549`, `0x3ffe7705` |
| `0x7230..0x7238` | `ACC_CNT3_{LOW,MED,HIGH}` | `[23:0]` RO 3-band pixel counts | Hardware status (read by `pq_hal_get_acchistgram`) |
| `0x723c` | `ACC_PIX_TOTAL` | `[23:0]` total active pixels (`width * height`) | Written per-mode by `pq_hal_set_acc_acc_pix_total` |
| `0x7240..0x733c` | `ACC_CNT64_HIST0..63` | `[23:0]` RO 64-bin luminance histogram (`64` words) | Hardware status (read by `pq_hal_get_acchistgram`) |

### 4.7 VDP LCACM — Low-Cost 4-Region Auto Color Management (`AlgID 9`) — `0xb800..0xb81c`
- **Hardware Function**: 4-region hue/saturation UV offset engine (replaces CV200 3D-LUT ACM; supports flesh-tone and 6-base-color modes plus HDR gamut compensation). Stride `0x800` per layer (only V0 `0xb800` used).
- **Bypass**: `0xb800[31:28] = 0` (`acm0..3_en = 0`). Reset value `0` is clean bypass.
- **Linux Status**: `NOT_IMPLEMENTED_IN_LINUX` (safe at reset=0; optional enhancement).

| Offset | Name | Bitfields | Factory Default (`g_phy_reg_default`) |
|---|---|---|---|
| `0xb800` | `LCACM_REG0_U` | `[4:0]` `auoff0`, `[9:5]` `buoff0`, `[14:10]` `cuoff0`, `[19:15]` `duoff0`, `[23:20]` `fir_blk0`, `[27:24]` `sec_blk0`, `[28]` `acm0_en`, `[29]` `acm1_en`, `[30]` `acm2_en`, `[31]` `acm3_en` | `0xf0000000` (all 4 regions enabled with 0 offsets) |
| `0xb804` | `LCACM_REG0_V` | `[4:0]` `avoff0`, `[9:5]` `bvoff0`, `[14:10]` `cvoff0`, `[19:15]` `dvoff0`, `[20]` `test_en` (demo), `[21]` `dbg_mode` (demo mode), `[22]` `prot_mode` (`1` = chroma protect) | `0x00400000` |
| `0xb808/0xb80c` | `LCACM_REG1_{U,V}` | Same 5-bit `a/b/c/d` U/V offsets + `0xb808[23:20]` `fir_blk1`, `[27:24]` `sec_blk1` | `0x00000000`, `0x00000000` |
| `0xb810/0xb814` | `LCACM_REG2_{U,V}` | Region 2 U/V offsets + `fir_blk2`/`sec_blk2` | `0x00000000`, `0x00000000` |
| `0xb818/0xb81c` | `LCACM_REG3_{U,V}` | Region 3 U/V offsets + `fir_blk3`/`sec_blk3` | `0x00000000`, `0x00000000` |

### 4.8 Confirmed Absent / Unregistered VDP PQ Blocks
- **CoCo (`AlgID 24`, `0x7400..0x7418`)**: 36 entries exist in kernel `g_phy_reg_default` (`0x7400=0x040c3081`, `0x7404=0x030c3104`, `0x7408=0x02082083`, `0x740c=0x01041082`, `0x7410=0x00000041`, `0x7414=0x00000000`, `0x7418=0x0003f000`), but `AlgID 24` is never registered in `drv_pq_init`, stripped from retail `pqparam`, and has zero HAL functions.
- **DHD/VP0/GP0/V0 Standalone CSC**: Absent (`vdp_disp_set_csc_enable` logs `gk6323v100c Nousing!`; `drv_pq_update_vdp_csc` and `pq_hal_set_gfx_csc` are no-ops).
- **DCI**, **3D-LUT ACM**, **Super-Resolution (SR)**, **VDP 4K SNR (`AlgID 22`)**, **Standalone Gamma**, **GP0 LTI/CTI**: Absent on GK6323V100C.

---

## 5. VPSS (`0xf8cb0000`) PQ Hardware Register Atlas

VPSS executes from a DMA command node (`vpss->node_cpu`) pointed to by `VPSS_NEXT`. All offsets below are **node-relative offsets** unless marked direct MMIO.
- **Master Control (`node + 0x0000`, `VPSS_CTRL`)**: `[1:0]` `tnr_mad_mode`, `[2]` `mcnr_en`, `[4]` `mad_vfir_en`, `[7]` `dei_en`, `[8]` `mcdi_en`, `[11]` `rgme_en`, `[13]` `blk_det_en`, `[17]` `snr_en`, `[18]` `tnr_en`, `[21]` `hdr_in` (LCHDR), `[25]` `ifmd_en`, `[26]` `igbm_en` (interlace global motion).
- **Secondary Control (`node + 0x0008`, `VPSS_CTRL3`)**: `[1]` `vhd0_crop_en`, `[3]` `zme_en`.
- **Sub-Block Parameter Base Pointers in Node Header**: `0x002c` `TNR_CFG_ADDR` (`node+0x3800`), `0x0034` `SNR_CFG_ADDR` (`node+0x2100`, covers DB+DM+SNR), `0x003c` `ZME_CFG_ADDR` (`node+0x2000`), `0x0040` `DEI_CFG_ADDR` (`node+0x1000`, covers DEI+IFMD+MCDI), `0x0044` `HDR_CFG_ADDR` (`node+0x2400`, LCHDR).
- **STT Statistics Writeback (`vpss->stt_cpu`, 160 KiB CMA)**: `0x2200` DB blockiness/edge count (`[6:0]` blockiness `0..63`, `[27:16]` edge count), `0x2500..0x2518` MCNR 7-word noise counters (`c[0..6]`).

### 5.1 VPSS IFMD — Interlaced Film Mode Detection (`AlgID 0`) — `0x1000`, `0x10d4..0x1104`
- **Enable**: `VPSS_CTRL (0x0000) BIT(25) = 1` (`pq_hal_set_ifmd_en`).
- **Bypass**: `0x0000[25] = 0`.
- **Soft Parameters (`g_pq_soft_reg`)**: `0xfffe0001 = 0` (`ip_detect`), `0xfffe0005 = 23800` (`0x5cf8`, `frm_rate_thr_l`), `0xfffe0009 = 24200` (`0x5e88`, `frm_rate_thr_h`).
- **Factory Defaults (`g_phy_reg_default`, 14 words)**:
  `0x1000[15:8]=0x20, [20:18]=0` (overlaid by DEI `0x1000=0x05004000`), `0x10d4=0x20201008`, `0x10d8=0x00143214`, `0x10dc=0x00000006`, `0x10e0=0x01e00000`, `0x10e4=0x00402008`, `0x10e8=0x0010105a`, `0x10ec=0x00000010`, `0x10f0=0x80402010`, `0x10f4=0x20100804`, `0x10f8=0x00200f14`, `0x10fc=0x00000020`, `0x1100=0x00000000`, `0x1104=0x00000000`.
- **Linux Status**: `NOT_IMPLEMENTED_IN_LINUX` (safe at `0x0000[25]=0`; 3:2/2:2 telecine pulldown detection is optional).

### 5.2 VPSS DEI / MCDI (`AlgID 13`) — `0x1000..0x10d0`, `0x1108..0x11cc`
- **Enable**: `VPSS_CTRL (0x0000) BIT(7)` `dei_en`, `BIT(8)` `mcdi_en`, `BIT(11)` `rgme_en`, `BIT(26)` `igbm_en` (`pq_hal_set_interlace_motion_en`); `0x0040 = node_dma + 0x1000`.
- **Key Control Bits**:
  - `0x1000` (`VPSS_DEI_CTRL`): `[15:8]` `gain` (`0x40`), `[20]` `edge_smooth_en` (`pq_hal_set_edge_smooth_en`), `[21]` **`ma_only` (`1` = MA-only / MC disabled, `0` = MC+MA enabled; inverted by `pq_hal_set_motion_compensate_en` via `rsb r4, r4, #1`)**, `[25:24]` `die_c_mode` (`1` = 4-field), `[27:26]` `die_l_mode` (`1` = 4-field), `[28]` `demo_en`, `[29]` `demo_mode`.
  - `0x1004` (`VPSS_DEI_DEMO`): `[23:8]` `demo_pos`, `[31:24]` `0x08`, `[7:0]` `0x92`.
  - `0x1008[2]`, `0x1050[6:4],[2:0]`, `0x1080[7:0]`, `0x109c[19:10],[9:0]`, `0x10a8[22:16],[6:0]`, `0x1180[11:5]`: dynamic soft-reg fields updated per-frame by `pq_hal_set_soft_reg` (`0x44dd44`).
  - Virtual table addresses `0x0001/0x0005/0x0009` in `AlgID 13` are non-MMIO metadata markers mirroring IFMD soft regs (`0`, `0x5cf8`, `0x5e88`).
- **Complete 84-Word Factory Default Table**: Identical bit-for-bit to `histb_vpss_mv310_dei_pq[]` (`histb-vpss.c` L1859–1888, **84/84 exact match**).
- **Linux Status**: `ALREADY_IMPLEMENTED` (4-field MA-DEI + full 4-node split MCDI up to 1080i).

### 5.3 VPSS TNR / MCNR (`AlgID 1`) — `0x3800..0x397c`
- **Enable**: `VPSS_CTRL (0x0000) BIT(18)` `tnr_en`, `BIT(2)` `mcnr_en` (SD only: `128 <= w <= 720`, `h <= 576`), `0x002c = node_dma + 0x3800`; plus `0x3800[2:0] = 0x7` (`pq_hal_enable_tnr` sets bits `[0]`, `[1]`, `[2]`).
- **Control & Strength Bits**:
  - `0x3800`: `[0]` `tnr_en`, `[1]` `tnr_y_en`, `[2]` `tnr_c_en`, `[5]` `demo_en`, `[6]` `demo_mode`, `[19:7]` `demo_pos`.
  - `0x3804`: `[22:20]` `shift2`, `[19:17]` `shift1` (noise-adaptive MCNR shifts).
  - `0x3808`: `[5:0]/[11:6]/[17:12]/[23:18]` motion thresholds (default `0x0000f00f`; `src=2, dst=4` overrides to `0x000cf0cf`).
  - `0x3814`: `[7:5]` `shift1` mirror. `0x3818`: 4×8-bit luma/chroma motion gains. `0x381c`/`0x3824`: 6×5-bit TF max limits.
  - `0x3838`: `[5:1]` `tmty_motion_gain`, `[16:12]` `tmtc_motion_gain` (adjusted by `pq_hal_set_tnr_str`; default mid-strength read by `pq_hal_set_tnr_mid_str` at `0x3838`).
  - `0x383c`: `[5:1]` global motion threshold (`gth`).
  - `0x3900..0x390c`: 4×4×6-bit weight table (`0x00410410` each).
  - **`0x3940..0x397c` (16 words)**: Dual 32-entry 5-bit **TNR Blending Alpha LUT** (`0x3940..0x395c` Luma, `0x3960..0x397c` Chroma; 4 entries/word in `[4:0]`, `[9:5]`, `[14:10]`, `[19:15]`), initialized by `pq_hal_set_tnrblending_alpha_lut` (`0x45b2d8`) from curve `[7,7,7,8, 8,9,11,13, 16,19,22,25, 27,28,29,30, 30,31,31,31, 31,31,31,31, 31,31,31,31, 31,31,31,31]`:
    ```
    0x3940 = 0x00041ce7  0x3944 = 0x0006ad28  0x3948 = 0x000cda70  0x394c = 0x000f779b
    0x3950 = 0x000ffffe  0x3954 = 0x000fffff  0x3958 = 0x000fffff  0x395c = 0x000fffff
    0x3960 = 0x00041ce7  0x3964 = 0x0006ad28  0x3968 = 0x000cda70  0x396c = 0x000f779b
    0x3970 = 0x000ffffe  0x3974 = 0x000fffff  0x3978 = 0x000fffff  0x397c = 0x000fffff
    ```
- **Static 28-Word SD (`src=1`) & HD (`src=2`) Tables (`0x3800..0x390c`)**: Exact 28/28 match with `histb_vpss_gk6323_tnr_{sd,hd}_pq[]` (`histb-vpss.c` L2306–2342).
- **Linux Status**: `PARTIAL` — **BUG**: `histb_vpss_gk6323_nr_configure()` does not initialize `0x3940..0x397c` before `pq->mcnr_valid` becomes true (frame 1 or non-STT runs leave all 16 words zero).

### 5.4 VPSS SNR (`AlgID 2`) — `0x2100`, `0x2300..0x23dc`
- **Enable**: `VPSS_CTRL (0x0000) BIT(17)` `snr_en`, `BIT(4)` `mad_vfir_en`, `0x0034 = node_dma + 0x2100`; `0x2100[2] = 1`; `0x2300[2:1] = 0x3` (`pq_hal_enable_snr` sets bits `[1]` and `[2]` at `0x2300`).
- **Control & Dynamic Fields**:
  - `0x2300`: `[1]` `snr_y_en`, `[2]` `snr_c_en` (static table `0x2a`, enabled `0x2e`).
  - `0x2304`: `[11:0]` `0x0f1f` (set by both `g_phy_reg_default` and `pq_hal_set_snrratio_map`).
  - `0x2308`: `[3:0]` `0x0f`.
  - `0x232c`: `[7:0]` `y_snr_str` (`0x18`), `[15:8]` `c_snr_str` (`0x18`, read by `pq_hal_set_snr_mid_str` and scaled by `pq_hal_set_snr_str`).
  - `0x2350`: `[7:0]` adaptive `snr_str` (`pq_hal_update_snr_soft_reg`); `0x2354`: `[5:0]` adaptive `snr_edge` (`0x08`).
  - `pq_hal_set_snrcb_cr_lut` is a no-op stub returning `0` on GK6323V100C.
  - `pq_hal_enable_snrdemo`, `pq_hal_set_snrdemo_mode`, `pq_hal_set_snr_demo_mode_coor` are no-op stubs (demo control is shared via DBM `0x2100`).
- **Static 14-Word Defaults (`0x2100`, `0x2300..0x235c`)**: Match `histb_vpss_gk6323_snr_pq[]` (`histb-vpss.c` L2293–2299).
- **MISSING IN LINUX #1 — SNR Ratio-Map Registers (`pq_hal_set_snrratio_map`, 11 words)**:
  ```
  0x230c = 0x01804008   0x2310 = 0x00020810   0x2314 = 0x00801404   0x2318 = 0x0120300a
  0x231c = 0x0000c020   0x2320 = 0x00620600   0x2324 = 0x00208314
  0x233c = 0x0058381e   0x2340 = 0x002c2013   0x2344 = 0x00003e04   0x2348 = 0x00000fc4
  ```
- **MISSING IN LINUX #2 — SNR 16×16 Motion-Edge 4-Bit LUT (`pq_hal_set_snrmotion_edge_lut`, 32 words, `0x2360..0x23dc`)**:
  ```
  0x2360 = 0x00000000  0x2364 = 0x42100000  0x2368 = 0x00000000  0x236c = 0x75321000
  0x2370 = 0x00000000  0x2374 = 0x86432100  0x2378 = 0x00000000  0x237c = 0x98654321
  0x2380 = 0x10000000  0x2384 = 0xba875432  0x2388 = 0x21000000  0x238c = 0xdca97543
  0x2390 = 0x43210000  0x2394 = 0xedca8765  0x2398 = 0x54321000  0x239c = 0xedca9876
  0x23a0 = 0x65432100  0x23a4 = 0xeedba987  0x23a8 = 0x76543210  0x23ac = 0xfedcba98
  0x23b0 = 0x87654321  0x23b4 = 0xffedcba9  0x23b8 = 0x98765432  0x23bc = 0xfffedcba
  0x23c0 = 0xa9876543  0x23c4 = 0xffffedcb  0x23c8 = 0xba987654  0x23cc = 0xfffffedc
  0x23d0 = 0xcba98765  0x23d4 = 0xffffffed  0x23d8 = 0xdcba9876  0x23dc = 0xfffffffe
  ```
- **Linux Status**: `PARTIAL` — **BUG**: All 43 LUT/ratio-map words above are left `0x00000000` when GK6323 SNR is enabled in `histb-vpss.c`.

### 5.5 VPSS DB — Deblocking (`AlgID 3`) & DM — De-mosquito (`AlgID 5`) — `0x2100..0x21dc`
- **Enable**: Shared `0x0034 = node_dma + 0x2100`, `VPSS_CTRL BIT(13)` `blk_det_en`; master register `0x2100` (`default = 0x0006200f`):
  - `[0]` `db_en` (`pq_hal_enable_db`), `[1]` `dm_en` (`pq_hal_enable_dm`), `[2]` `snr_en`, `[3]` `db_hy_en` / filter gate, `[9]` `demo_en` (`pq_hal_enable_dbdemo`/`dmdemo`), `[10]` `demo_mode`, `[13]` `db_det_en` (`1`), `[18:16]` `dbm_out_mode` (`6`).
- **Key Dynamic Registers**:
  - `0x2104[15:0]` `dbm_demo_pos`.
  - `0x2108`: `[4:0]` `db_lum_hor_str` (`0x18`), `[12:8]` `db_chr_hor_str` (`0x02`).
  - `0x210c[6:0]` `db_blockiness_thr` (`0x08`). `0x2110`: `[1:0]`/`[9:8]` `db_level`, `[15:12]` `0x8`.
  - `0x2120..0x2138`: DB directional strength LUTs (`pq_hal_set_reg_dir_str_lut`).
  - `0x2150..0x217c`: DB luminance fade LUT & block-grid thresholds (`pq_hal_set_reg_lum_h_str_fade_lut`, `pq_hal_set_dbblk_number_cfg`).
  - `0x2190`: `[4:0]` `dm_str_base` (`0x18`), `[7:6]` `2`, `[15:8]` `dm_str` (`0x12`), `[17:16]` `2`.
  - `0x2194`: `[0]` `dm_opp_ang_ctrst_en`, `[2:1]` `dm_mode` (`1`), `[25:22]` `8`.
  - `0x2198..0x21dc`: DM smoothing weight LUT, directional strength gain LUT, and 31-entry 6-bit ramp LUT (`0..30`).
- **Static Defaults**: Exact 27/27 (DB) + 21/21 (DM) match with `histb_vpss_gk6323_snr_pq[]` (`histb-vpss.c` L2270–2293).
- **Linux Status**: `ALREADY_IMPLEMENTED` (static defaults + STT adaptive feedback in `histb_vpss_gk6323_pq_apply_snr_db_dm()`).

### 5.6 VPSS ZME (`AlgID 12`) — `0x0018`, `0x003c`, `0x2000..0x2014`
- **Enable**: `VPSS_CTRL3 (0x0008) BIT(3)`, `0x0018` `VHD0_ZME_OSIZE` (`((oh-1)<<16)|(ow-1)`), `0x003c = node_dma + 0x2000`, coef pointers `0x0200..0x020c` (LH/LV/CH/CV).
- **Registers**: `0x2000` `HSP`, `0x2004` `HL_OFFSET`, `0x2008` `HC_OFFSET`, `0x200c` `VSP` (`BIT(21)=1` for 4:2:0 out, `0` for 4:2:2 out), `0x2010` `VSR`, `0x2014` `V_OFFSET`.
- **Linux Status**: `ALREADY_IMPLEMENTED`.

### 5.7 VPSS LCHDR — Low-Cost HDR (`AlgID 23`) — `0x2400..0x2424`, `0x2500..0x2680`
- **Enable**: `VPSS_CTRL (0x0000) BIT(21)` `hdr_in`, `0x0044 = node_dma + 0x2400`, `0x2400[0] = 1` (`pq_hal_set_lchdren`).
- **Bypass Hygiene**: Even when disabled, `vpss_hal_lchdr_config` MUST load a zeroed `0x2400` block via `0x0044` so a prior LCHDR job does not remain latched (`histb-vpss.c` L3258–3266 already implements this!).
- **Control Registers**:
  - `0x2400`: `[0]` `lchdr_en`, `[1]` `y_lut_en`, `[2]` `sat_lut_en`, `[3]` `clip_en`, `[4]` `range_ctrl`, `[5]` `full_range` (`0x1f` limited, `0x3f` full; `g_phy_reg_default = 0x1e` with `en=0`).
  - `0x2404..0x2424` (9 config words: scale/gain/clip/demo; `0x2420[4]` `demo_en`, `[5]` `demo_mode`, `0x2424[15:0]` `demo_pos`):
    - **HDR10->SDR**: `0x15550000, 0x00002000, 0x000000d8, 0x00006341, 0x01043406, 0x00400060, 0x03a003ac, 0x00000000, 0x0000ffff` (identical to `g_phy_reg_default`).
    - **HDR10->HLG**: `0x1ccd0000, 0x00002000, 0x000000d8, 0x00006438, 0x011e1701, 0x00400220, 0x02d803d8, 0x00000000, 0x0000ffff`.
    - **HLG->SDR**: `0x20000000, 0x00003333, 0x000000d8, 0x00006341, 0x01043406, 0x00400060, 0x03a003ac, 0x00000000, 0x0000ffff`.
  - `0x2500..0x257c`: 64-entry 16-bit Y-LUT packed 2 entries/word (`(ylut[2i]<<16) | ylut[2i+1]`).
  - `0x2580..0x2600` + `0x2680`: 65-entry 16-bit SAT-LUT packed 2 entries/word (`0x2600` and `0x2680` hold 65th entry `satlut[64]`).
- **Linux Status**: `ALREADY_IMPLEMENTED` (`histb_vpss_gk6323_configure_lchdr()`).

---

## 6. Actionable Recommendations for Linux 6.18

1. **Fix Immediately (High Value, Low Effort — Real Hardware Init Bugs in `histb-vpss.c`)**:
   - **VPSS SNR**: Add the 11 `pq_hal_set_snrratio_map` registers (`0x230c..0x2324`, `0x233c..0x2348`) and 32 `g_snr_motion_edge_lut` registers (`0x2360..0x23dc`) to `histb_vpss_gk6323_snr_pq[]` so GK6323 SNR has valid ratio-map and motion-edge weighting instead of all-zero LUTs.
   - **VPSS TNR**: Initialize the 16-word default TNR blending alpha LUT (`0x3940..0x397c`) inside `histb_vpss_gk6323_tnr_{sd,hd}_pq[]` (or before the `!pq->mcnr_valid` early return in `histb_vpss_gk6323_pq_apply_tnr()`) so Frame 1 and non-STT TNR jobs use the stock alpha curve rather than all zeros.
2. **Optional Polish Worth Considering Later**:
   - **VDP `ART_DS` (`0x22f8/0x2300/0x24f8/0x2500`)**: 4 register writes (`0x0002e020` when scaling) for anti-ringing on V0 ZME1/ZME2.
   - **VDP Video/Gfx Brightness/Contrast/Saturation/Hue**: Fold into `histb_gk6323_video_csc()` / `GK6323_GDM_COEF` if DRM plane/CRTC color properties are desired.
3. **Documented & Permanently Archived (No Driver Work Needed)**:
   - VDP `SHARP` (`0x7000..0x704c` + CHN04), `ACC` (`0x7200..0x733c`), `LCACM` (`0xb800..0xb81c`), and VPSS `IFMD` (`0x10d4..0x1104`): All are cleanly disabled at hardware reset, cause zero defects when bypassed, and are completely documented above for future userspace/debugfs or V4L2/DRM extensions without ever needing stock kernel backups again.
