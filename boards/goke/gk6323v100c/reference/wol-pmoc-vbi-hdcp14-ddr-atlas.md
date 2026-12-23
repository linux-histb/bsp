# GK6323V100C Complete Secondary Hardware Atlas: Ethernet WoL, 8051 PMOC Wake Sources, HDMI HDCP 1.4 TX, CVBS VBI, VDEC SCD, FMC100 Parallel NAND & Multi-Capacity LPDDR4 Tables

**Scope**: Clean-room, disassembly-verified hardware register specifications for every remaining non-secure GK6323V100C silicon capability across Ethernet Wake-on-LAN (FESTA S28V112 internal PHY + FEMAC PMT), 8051 PMOC wakeup routing and power-domain sequencing, HDMI HDCP 1.4 TX controller, VDP SDATE analog VBI/Teletext/CC/WSS, VDEC SCD start-code scanner, FMC100 parallel raw NAND pad timings, CT1642 KeyLED S3 PM, and BootROM v120 multi-capacity LPDDR4-2133 register deltas.

---

## 1. Ethernet Wake-on-LAN (FESTA S28V112 PHY & FEMAC MAC PMT)

### 1.1 Internal FESTA S28V112 PHY WoL (`0x1f00..0x1f29` Expanded Page)

Accessed through standard MDIO expanded-register window on internal PHY address `2` (`MDIO reg 0x1e` = expanded address, `MDIO reg 0x1d` = data). Disassembly source: `internal_get_wol`, `internal_set_wol`, `internal_set_filter`, `internal_wol_irq_handler`.

- Supported ethtool modes (`0x3a`): `WAKE_UCAST (0x02) | WAKE_BCAST (0x08) | WAKE_ARP (0x10) | WAKE_MAGIC (0x20)`.
- GIC interrupts declared on internal PHY node: `GIC_SPI 73` (`0x49`) and `GIC_SPI 107` (`0x6b`).

| Expanded Reg | Name | Bitfields & Semantics |
| --- | --- | --- |
| `0x1f00` | `WOL_CTRL` | `[1]` Magic Packet enable (`WAKE_MAGIC`); `[2]` Filter/Unicast/Broadcast/ARP enable; `[3]` Master WoL IRQ enable (clear when `wolopts == 0`); `[4]` Magic status W1C (`0x10`); `[6]` Filter status W1C (`0x40`). IRQ handler clears `[3:2]` and writes `[6,4]` (`0x50`). |
| `0x1f01` | `WOL_UCAST_CTRL` | `[1]` Unicast frame wake enable (`WAKE_UCAST`). |
| `0x1f04..0x1f07` | `WOL_FLT0_MASK[0..3]` | 4-byte match mask for Filter 0 (Broadcast template: `3f 00 00 00`). |
| `0x1f08..0x1f0b` | `WOL_FLT1_MASK[0..3]` | 4-byte match mask for Filter 1 (ARP template: `03 00 00 00`). |
| `0x1f14` | `WOL_FLT0_CTRL` | `[0]` Filter 0 enable; `[4]` Filter type (`0`). |
| `0x1f15` | `WOL_FLT1_CTRL` | `[0]` Filter 1 enable; `[4]` Filter type (`0`). |
| `0x1f18` | `WOL_FLT0_OFF` | Filter 0 byte offset (`0x00` for Broadcast destination MAC). |
| `0x1f19` | `WOL_FLT1_OFF` | Filter 1 byte offset (`0x0c` for EtherType `0x0806` ARP). |
| `0x1f1c..0x1f1d` | `WOL_FLT0_CRC` | Filter 0 16-bit LE CRC-16 (`0x29, 0x80` -> `0x8029` for 6-byte broadcast MAC (`0xff` x 6)). |
| `0x1f1e..0x1f1f` | `WOL_FLT1_CRC` | Filter 1 16-bit LE CRC-16 (`0x4e, 0x61` -> `0x614e` for `08 06`). |
| `0x1f29..0x1f24` | `WOL_MAC[0..5]` | Station MAC address written in **descending** register order (`dev_addr[0]` -> `0x1f29`, ..., `dev_addr[5]` -> `0x1f24`). |

When WoL is armed (`0x1f00[3] == 1`), `BMCR_PDOWN` must **not** be asserted during suspend so the internal PHY continues listening.

### 1.2 FEMAC MAC PMT (`0xf9c30000` Port Base `+0x500..+0x520`)

Fallback hardware wake engine when PHY-side WoL is unavailable (`gketh_set_mac_wol`, `gketh_pmt_config_eth`, `gketh_pmt_enter`, `gketh_pmt_exit`). Supports `WAKE_UCAST | WAKE_MAGIC` and up to 4 programmable wake-up frame filters.

| Port Offset | Name | Bitfields & Semantics |
| --- | --- | --- |
| `+0x0500` | `PMT_CTRL` | `[0]` Power-down (`1`); `[1]` Magic Packet enable; `[2]` Wake-up frame filter enable; `[3]` Enter PMT standby; `[6:5]` Wake status W1C (`0x60`); `[9]` Unicast wake enable (`0x200`). Enter PMT sets `|= 0x69`; exit PMT clears `0x09` and writes `|= 0x60`. |
| `+0x0504..+0x0510` | `PMT_WKF_MASK[0..3]` | Four 31-bit byte match masks (`[30:0]`). |
| `+0x0514` | `PMT_WKF_EN` | Four 8-bit lane enable bytes (`0x01 << (8*i)`). |
| `+0x0518` | `PMT_WKF_OFF` | Four 8-bit starting frame byte offsets (minimum offset `12`). |
| `+0x051c` | `PMT_WKF_CRC01` | `[15:0]` Filter 0 CRC-16, `[31:16]` Filter 1 CRC-16. |
| `+0x0520` | `PMT_WKF_CRC23` | `[15:0]` Filter 2 CRC-16, `[31:16]` Filter 3 CRC-16. |

- **MAC PMT CRC-16 algorithm**: Initial seed `0xffff`, polynomial `0x8005` (MSB-first), each selected payload byte is bit-reversed (`bitrev8`) before table lookup (`crc = table[bitrev8(b) ^ (crc >> 8)] ^ ((crc << 8) & 0xffff)`).
- **Live-silicon 8051 wakeup routing**: On GK6323V100C silicon, 8051 wakeup router `SFR 0xbc[4]` is driven by **FEMAC MAC PMT (`+0x500`)** and **gated by `GLB_IRQ_ENA[19]` (`IRQ_ENA_ALL = 0x00080000` at `0xf9c31334`)**. Leaving `GLB_IRQ_ENA == 0` blocks `SFR 0xbc[4]` even when `PMT_CTRL[5]` latches (`0x2a`); unmasking `IRQ_ENA_ALL` alone (with port RX/TX masks cleared) asserts `SFR 0xbc[4]` level-high exclusively on matching PMT wake frames with zero false wakeups from normal traffic. Internal FESTA PHY `0x1f00` must remain powered (no `BMCR_PDOWN`) to keep the MII link alive, though FESTA `0x1f00` alone does not assert `SFR 0xbc[4]`.

---

## 2. 8051 PMOC Complete Wakeup & Standby Architecture

### 2.1 8051 Hardware Wakeup Interrupt Router SFRs

Disassembly of factory `g_c51_code` (`0x3efa..0x4035`, `0x630a..0x6325`) exposes the 32-bit SoC-to-8051 wakeup interrupt controller mapped directly into MCS-51 SFR space:

| 8051 SFR | Direction | Meaning |
| --- | --- | --- |
| `0xb2` | W | Global wakeup IRQ polarity/routing mask (`0xff`). |
| `0xb3` | R/W | Wakeup IRQ Enable Byte 0 (`0x1a`: bit `1` = Timer0 `0xf8002000`, bit `3` = KeyLED `0xf8003000`, bit `4` = IR `0xf8001000` & GPIO5 `0xf8004000`). |
| `0xb4` | R/W | Wakeup IRQ Enable Byte 1 (`0x20`: bit `5`). |
| `0xb5` | R/W | Wakeup IRQ Enable Byte 2 (`0x11`: **bit `0` = USB wakeup**, **bit `4` = Ethernet WoL wakeup**). |
| `0xb6` | R/W | Wakeup IRQ Enable Byte 3 (`0x20`: **bit `5` = HDMI AON CEC wakeup**). |
| `0xba` | R | Wakeup IRQ Status Byte 0 (matches `0xb3`). |
| `0xbb` | R | Wakeup IRQ Status Byte 1 (matches `0xb4`). |
| `0xbc` | R | Wakeup IRQ Status Byte 2 (**bit `0` = USB wake**, **bit `4` = Ethernet WoL wake**). |
| `0xbd` | R | Wakeup IRQ Status Byte 3 (**bit `5` = HDMI AON CEC wake**). |

### 2.2 Critical Silicon Power-Domain Rule for Ethernet WoL & USB Wake

Disassembly of `g_c51_code` (`0x607e..0x608e` and `0x5fc5..0x600c`) proves a mandatory hardware constraint:

- FEMAC/FESTA PHY (`0xf9c30000`) and USB2 PHY/OHCI/EHCI (`0xf9865000..0xf9960000`) reside in the **main SoC core power domain**, NOT the Always-On domain.
- When either **Ethernet WoL** or **USB wakeup** is armed for S3 (`mode == 1`):
  1. During standby entry, the CPUs park in WFI and LPDDR4 enters self-refresh, but **the 8051 MUST NOT cut `SC_POWER_CTRL` (`0xf8000008 = 0`)** so FEMAC/FESTA and USB2 PHY stay powered to assert SFR `0xbc[4]` / `0xbc[0]`.
  2. Upon ANY wakeup trigger (ETH, USB, IR, Timer, CEC, GPIO5, or KeyLED), the 8051 writes the S3 resume magic `0x66031013` to `0xf8000080`, **then pulses core power OFF (`0xf8000038 = 0x00124f80`, `0xf8000008 = 0`, wait `0xf8000040[7:4] == 0x6`) and immediately ON (`0xf8000008 = 1`)** so BootROM resets the core domain and executes the clean S3 LPDS/LPDDR4 warm resume path.
- In deep power-off (`mode == 2`), core power is always cut; ETH WoL and USB wake are ignored.

### 2.3 USB Port Wakeup Mask & GPIO5 / KeyLED Always-On Wake

- **USB Port Wakeup (`PERI_CTRL+0xb4`, `0xf8a200b4`)**: Bits `[2:0]` enable wakeup signaling on USB2 ports `0..2` (`c51_load_para @ 0x4b15d4..0x4b15fc`). Cleared on resume.
- **GPIO5 Always-On PL061 Wake (`0xf8004400..0xf800441c`)**:
  - `0x400` (`GPIODIR`): clear target pin mask bits (input).
  - `0x404` (`GPIOIS`): `0` = edge-sensitive, `1` = level-sensitive.
  - `0x408` (`GPIOIBE`): clear target pin mask bits (single-edge/level).
  - `0x40c` (`GPIOIEV`): `0` = falling/low, `1` = rising/high.
  - `0x41c` (`GPIOIC`): write pin mask to clear stale latches.
  - `0x410` (`GPIOIE`): set pin mask to unmask interrupt; poll `0x418` (`GPIOMIS`) & mask, then clear `IE` & `IC` on wake.
- **KeyLED Always-On Wake (`0xf8003000..0xf8003034`)**:
  - Poll `0xf8003008` (`KEYLED_STATUS`) bits `[1:0]`; when non-zero, read latched key bitmap from `0xf800300c` (`KEYLED_KEYS`) and W1C `0xf8003008`.
- **Open-Source TF-A / Linux 8051 Mailbox ABI (`0xf840704c..0xf8407053`, `0xf8407ff0..0xf8407fff`)**:
  - `0x704c` (`MCU_WAKE_FLAGS`): `BIT(0)` CEC, `BIT(1)` ETH WoL (S3), `BIT(2)` USB (S3), `BIT(3)` GPIO5 AON, `BIT(4)` KeyLED AON.
  - `0x7050` (`MCU_GPIO_WAKE`): `[7:0]` GPIO5 pin mask, `[15:8]` active-high polarity mask, `[23:16]` level-sense mask.
  - `0x7ff8` (`MCU_WAKE_REASON`): `0`=none, `1`=IR, `2`=Timer, `3`=CEC, `4`=ETH WoL, `5`=USB, `6`=GPIO5, `7`=KeyLED.

### 2.4 Factory 8051 Hardware IR Protocol Timing Tables (`0xf8001004..0xf8001018`)

Extracted from `g_c51_code` at `0x464e` (four 24-byte big-endian entries for 24 MHz input clock, 10 us units):

| Protocol Type | `0x1004` (`CFG`) | `0x1008` (`LEADS`) | `0x100c` (`LEADE`) | `0x1010` (`SLEADE`) | `0x1014` (`B0`) | `0x1018` (`B1`) |
| --- | --- | --- | --- | --- | --- | --- |
| `0`: NEC Simple / Full | `0x00001f17` | `0x033c03cc` | `0x019e01e6` | `0x00b4010e` | `0x00270054` | `0x008700cb` |
| `1`: TC9012 | `0x00005f17` | `0x019e01e6` | `0x019e01e6` | `0x00000000` | `0x002d0043` | `0x008700cb` |
| `2`: NEC 2-Header | `0x00009f17` | `0x012a01b5` | `0x009300d8` | `0x00000000` | `0x0014003c` | `0x006400b4` |
| `3`: Sony 12-bit | `0x0000cb17` | `0x00c00120` | `0x00300048` | `0x00000000` | `0x00300048` | `0x00600090` |
| `>=4`: Raw SW Mode | `0x3e800197` | *(unused)* | *(unused)* | *(unused)* | *(unused)* | `0x1028 = 0x0f` |

---

## 3. HDMI HDCP 1.4 TX Engine Register Map (`0xf8ce2000..0xf8ce20fc`)

Disassembled from `hdmi_tx_hdcp_regs_init` (`ioremap(0xf8ce2000, 0xfc)`), all 93 `hdmi_reg_hdcp1x_*` accessors, and `hal_hdmi_hdcp14_load_key`. This documents the non-secure hardware controller register interface only (provisioned HDCP 1.4 device keys are loaded internally by hardware command, never exposed to software).

| Offset from `0xf8ce2000` | Fields (Access & Bits) | Purpose |
| --- | --- | --- |
| `+0x0000` | `key_load` (W `[0]`), `key_cmd` (W `[5:1]`), `key_cmd_valid` (RW `[6]`), `cmd_done` (RW W1C `[7]`), `bist0_err` (RW W1C `[8]`), `bist1_err` (RW W1C `[9]`), `bist2_err` (RW W1C `[10]`) | Internal key-RAM load & BIST control |
| `+0x0004` | `key_aksv_byte0` (R `[7:0]`), `byte1` (R `[15:8]`), `byte2` (R `[23:16]`), `byte3` (R `[31:24]`) | Transmitter AKSV bytes 0..3 |
| `+0x0008` | `key_aksv_byte4` (R `[7:0]`) | Transmitter AKSV byte 4 |
| `+0x000c` | `vmute_ctrl` (RW `[0]`), `amute_ctrl` (RW `[2:1]`) | HDCP video/audio mute policy |
| `+0x001c` | `sec_enc_en` (RW `[0]`), `sec_rpt_on` (RW `[1]`) | Secondary encryption / repeater flags |
| `+0x0020` | `enc_en` (RW `[0]`), `an_stop` (RW `[1]`), `rpt_on` (RW `[2]`), `ri_trush` (RW `[3]`), `ri_hold` (RW `[4]`), `ri_comp` (RW `[11:5]`) | Cipher engine & Ri' compare control |
| `+0x0024` | `i_cnt` (R `[0]`), `bksv_err` (RW `[7]`), `ri_rdy` (R `[8]`) | Engine status & Ri' ready |
| `+0x0028` | `key_bksv_byte0..3` (W `[7:0]`, `[15:8]`, `[23:16]`, `[31:24]`) | Receiver BKSV bytes 0..3 |
| `+0x002c` | `key_bksv_byte4` (W `[7:0]`) | Receiver BKSV byte 4 |
| `+0x0030`, `+0x0034` | `eng_gen_an0`, `eng_gen_an1` (R `[31:0]`) | Hardware-generated 64-bit random `An` |
| `+0x0038`, `+0x003c` | `eng_fun_an0`, `eng_fun_an1` (R `[31:0]`) | Functional `An` latched for cipher |
| `+0x0040` | `eng_ri0` (R `[7:0]`), `eng_ri1` (R `[15:8]`) | Local computed 16-bit `Ri` |
| `+0x0058` | `bstatus` (RW `[15:0]`) | Downstream repeater `Bstatus` |
| `+0x005c` | `rpt_klist` (RW `[7:0]`) | Repeater KSV FIFO byte feed |
| `+0x0060` | `sha_start` (RW `[0]`), `sha_no_ds` (RW `[1]`), `sha_ready` (R `[2]`) | Repeater SHA-1 `V` calculation control |
| `+0x0064..+0x0074` | `rpt_vh0..rpt_vh4` (R `[31:0]`) | Receiver-supplied `V'` (160-bit) |
| `+0x0080` | `auto_check_en` (`[0]`), `ddc_req_priority` (`[1]`), `check_start_sel` (`[3:2]`), `check_errcnt_en` (`[4]`) | Automatic hardware Ri' polling control |
| `+0x0084` | `ri_chk1_fcnt` (`[7:0]`), `ri_chk2_fcnt` (`[15:8]`), `ddc_req_fcnt` (`[23:16]`), `linecnt_thre` (`[31:24]`) | Auto-Ri' frame/line thresholds |
| `+0x0088` | `127frm_err_cnt` (`[7:0]`), `000frm_err_cnt` (`[15:8]`), `notchg_err_cnt` (`[23:16]`), `nodone_err_cnt` (`[31:24]`) | Auto-Ri' error counters |
| `+0x008c` | `fsm_state` (R) | HDCP 1.4 auto-check FSM state |
| `+0x00e0..+0x00f0` | `rpt_calc_vh0..rpt_calc_vh4` (RW/W `[31:0]`) | Locally calculated SHA-1 `V` words |
| `+0x00f4` | `sha_check` (W `[0]`) | Trigger hardware `V == V'` compare |
| `+0x00f8` | `sha_ok` (R `[0]`), `sha_invalid` (R `[1]`) | Hardware `V == V'` compare result |

- **Hardware Key-Load & BIST Sequence (`hal_hdmi_hdcp14_load_key`)**: Hold HDCP 2.2 MCU in reset (`MV310_PWD_RESET[10]=1`), clear `cmd_done`, assert `key_load=1`, poll `cmd_done` (up to 5 x 1 ms), clear `cmd_done`; then clear `bist0/1/2_err`, write `key_cmd=4`, `key_cmd_valid=1`, poll `cmd_done`, verify `bist0_err + bist1_err + bist2_err == 0`, clear `cmd_done` and `key_cmd=0`.

---

## 4. VDP SDATE CVBS VBI / Teletext / Closed Caption / WSS (`0xf8ccce00..0xf8ccce88`)

All 17 `sdate_vbi_*` HAL accessors operate inside the VDP SDATE block at `VDP_BASE + 0xce00` (`0xf8ccce00`, shared VDP SPI 90):

| Offset from `0xf8cc0000` | Bitfields & Semantics | HAL Function(s) |
| --- | --- | --- |
| `0xce00` | `[0]` TTX bit sequence (`0`=LSB, `1`=MSB); `[23]` VBI filter enable | `sdate_vbi_ttx_set_seq`, `sdate_vbi_vbi_filter_enable` |
| `0xce04` | `[24]` CC bit sequence (`0`=LSB, `1`=MSB) | `sdate_vbi_ccset_seq` |
| `0xce1c` | `[31:0]` TTX enabled scanline mask (low 32 lines) | `sdate_vbi_ttx_line_enable` |
| `0xce20` | `[31:0]` TTX DMA packet buffer start physical address | `sdate_vbi_ttx_set_addr` |
| `0xce24` | `[31:0]` TTX DMA packet buffer end physical address | `sdate_vbi_ttx_set_addr` |
| `0xce28` | `[7:0]` TTX packet offset (default `0xb0` = 176); `[9:8]` TTX mode (`1`=PAL 576i, `2`=NTSC 480i); `[10]` TTX priority (`0`=highest, inverted via `!en`); `[11]` Full-page mode; `[31]` TTX buffer ready trigger | `sdate_vbi_ttx_set_pack_off`, `set_mode`, `piority_highest`, `set_ttx_full_page`, `set_ready` |
| `0xce2c` | `[9:0]` bottom-field CC line; `[19:10]` top-field CC line; `[20]` bottom-field CC enable; `[21]` top-field CC enable | `sdate_vbi_ccline_config` |
| `0xce30` | `[15:0]` bottom-field CC data word; `[31:16]` top-field CC data word | `sdate_vbi_ccdata_config` |
| `0xce3c` | `[13:0]` 14-bit WSS aspect/control payload; `[14]` WSS enable | `sdate_vbi_wssconfig` |
| `0xce50` | `[31:0]` TTX enabled scanline mask (high lines) | `sdate_vbi_ttx_line_enable` |
| `0xce80` | `[0]` TTX interrupt mask (`0`=unmasked/enabled, `1`=masked/disabled) | `sdate_vbi_ttx_enable_int`, `disable_int` |
| `0xce84` | `[0]` TTX interrupt W1C clear (`1`) | `sdate_vbi_ttx_int_clear` |
| `0xce88` | `[0]` TTX interrupt status | `sdate_vbi_int_status` |

- **Default TTX Line Masks (`drv_vbi_ttx_isr`)**:
  - `720x576i` (PAL): mode `1`, `0xce1c = 0xffffffff`, `0xce50 = 0x00000006`.
  - `720x480i` (NTSC): mode `2`, `0xce1c = 0x7ff87ff8`, `0xce50 = 0x00000000`.

---

## 5. VDEC SCD Annex-B Hardware Start-Code Scanner (`0xf8c39c00`, SPI 104)

Stateful start-code detector inside the VDEC cluster (`scd_hal_open @ 0x69d1e0`, `scd_hal_write_reg @ 0x69dfcc`, GIC SPI 104; not required by stateless V4L2 codecs, preserved for completeness):

| Offset | Register Role |
| --- | --- |
| `+0x04` | `SCD_START` (`0` written at setup before trigger; `scd_hal_reset` is a no-op) |
| `+0x14` | `SCD_INI_CLR` / `SCD_MODE` (`[3:0]` codec proto, `[6:4]` slice_check, `[8:7]` avs_flag, `[12:9]` mpeg4/h264 flags, `[13]` short_startcode) |
| `+0x18` | `SCD_BUF_START` (stream ring physical start address) |
| `+0x1c` | `SCD_BUF_END` (stream ring physical end address) |
| `+0x20` | `SCD_DN_MSG_ADDR` (physical address `>> 2`, word-addressed) |
| `+0x24` | `SCD_UP_MSG_ADDR` (physical address `>> 2`, word-addressed) |
| `+0x28` | `SCD_UP_MSG_LEN` (output message buffer byte capacity) |
| `+0x2c` | `SCD_BUF_RPTR` (ring read pointer `>> 2`) |
| `+0x30` | `SCD_BUF_WPTR` (ring write pointer `>> 2`) |
| `+0x34` | `SCD_BUF_LEN` (stream ring byte length) |
| `+0x38` | `SCD_PRE_LSB` (`0` at start) |

---

## 6. FMC100 Parallel Raw NAND Pad Timing & KeyLED External ICs

### 6.1 FMC100 Parallel Raw NAND Sync Timing (`gkfmc100_set_sync_timing @ 0x9e71b4`)

`gkfmc100_set_ifmode` selects `FMC_CFG[2:1]` = `0` (`1`=parallel NAND), `2` (`2`=SPI-NOR), `1` (`3`=SPI-NAND) and sets `FMC_CFG[0] = 1` (1 ms settle). For synchronous ONFI/Toggle raw NAND, `gkfmc100_set_sync_timing` reprograms IOShare `0xf8a21000` bits `[8:4]` (`mask = 0x1f0`) on shared eMMC/NAND pins:

| IO Voltage (`get_nand_io_voltage`) | Sync Type (`flags`) | Pads `0x10..0x28` (D0..D6), `0x0c` | Pads `0x08`, `0x3c` | Pad `0x40` | Pad `0x30` (CLK) |
| --- | --- | --- | --- | --- | --- |
| `0` (`3.3 V`) | ONFI (`0x10`/`0x40`) | `0x1e0` (`480`) | *(unchanged)* | `0x1f0` (`496`) | `0x1d0` (`464`) |
| `1` (`1.8 V`) | ONFI (`0x10`/`0x40`) | `0x1b0` (`432`) | *(unchanged)* | `0x1b0` | `0x1d0` (`464`) |
| `1` (`1.8 V`) | Toggle (`0x20`/`0x80`) | `0x190` (`400`) | `0x190` (`400`) | `0x190` (`400`) | `0x1d0` (`464`) |

### 6.2 KeyLED Controller vs External Bit-Bang Panels

- Only **`ct1642`** uses the on-chip Always-On KeyLED controller at `0xf8003000` (SPI 48, 24 MHz clock, `KEYLED_PRESCALE=5`, `CLK_TIMING=1`, `FRAME_TIMING=2`, `KEY_TIMING=0`, `MODE=0x34`). `keyled_suspend_ct1642` stops key scan & LED display and clears `KEYLED_STATUS (0x08) = 3`; `keyled_resume_ct1642` restores timing/mode registers, saved digits, and `CTRL` enables.
- `pt6961`, `pt6964`, `fd650`, and `gpiokey` in the factory kernel are pure GPIO bit-bang drivers for external front-panel ICs with zero dedicated silicon MMIO.

---

## 7. BootROM v120 Multi-Capacity LPDDR4-2133 `.reg` Table & IOShare Deltas

Retail multi-reg BootROM headers embed six distinct LPDDR4-2133 32-bit 2-layer configurations (2 GiB, 3 GiB, and 4 GiB in both 1-rank and 2-rank topologies). Relative to the open-source 2 GiB base tables in `src/u-boot/tools/histb/`, **all 490+ PLL, CRG, PMC, QoS, and DDR PHY training writes are identical**; only the DMC row-width / asymmetric-size registers and MDDRC 3 GiB region splits change:

### 7.1 2-Rank LPDDR4-2133 (`crbb2`, Base: 2 GiB)

| Physical Register | 2 GiB (2-Rank) | 3 GiB (2-Rank) | 4 GiB (2-Rank) | Purpose |
| --- | --- | --- | --- | --- |
| `0xf8a38060`, `0x8064` (DMC0 rank 0/1 cfg) | `0x00000142` | `0x00000152` | `0x00000152` | Row-address bit width (`+1` row bit for 3/4 GiB) |
| `0xf8a39060`, `0x9064` (DMC1 rank 0/1 cfg) | `0x00000142` | `0x00000152` | `0x00000152` | Row-address bit width (channel 1) |
| `0xf8a38600` (DMC0 3 GiB map cfg) | `0x00000000` | `0x00000004` | `0x00000000` | Asymmetric 3 GiB address map enable |
| `0xf8a30100` (MDDRC region 0) | `0x00001700` | `0x00001600` | `0x00001700` | Region 0 size/base |
| `0xf8a30110` / `0x0114` (region 1) | `0x1780` / `0x70054018` | `0x1540` / `0x70052018` | `0x1780` / `0x70054018` | Region 1 boundary/attr |
| `0xf8a30120` / `0x0124` (region 2) | `0x0` / `0x0` | `0x1560` / `0x70054018` | `0x0` / `0x0` | Extra 3 GiB split |
| `0xf8a30130` / `0x0134` (region 3) | `0x0` / `0x0` | `0x1580` / `0x70055018` | `0x0` / `0x0` | Extra 3 GiB split |
| `0xf8a30140` / `0x0144` (region 4) | `0x0` / `0x0` | `0x15a0` / `0x70056018` | `0x0` / `0x0` | Extra 3 GiB split |

### 7.2 1-Rank LPDDR4-2133 (`crbb`, Base: 2 GiB Slot 6)

| Physical Register | 2 GiB (1-Rank) | 3 GiB (1-Rank) | 4 GiB (1-Rank) | Purpose |
| --- | --- | --- | --- | --- |
| `0xf8a38060` (DMC0 rank 0 cfg) | `0x00000152` | `0x00000162` | `0x00000162` | Row-address bit width (`+1` row bit for 3/4 GiB) |
| `0xf8a39060` (DMC1 rank 0 cfg) | `0x00000152` | `0x00000162` | `0x00000162` | Row-address bit width (channel 1) |
| `0xf8a38600` (DMC0 3 GiB map cfg) | `0x00000000` | `0x00000006` | `0x00000000` | Asymmetric 3 GiB single-rank map |

### 7.3 Reference Board IOShare Variant Deltas (`MV033V02` vs `_cm.reg`)

Board variants in factory multi-reg tables differ only on SD0/GPIO/PWM IOShare defaults:
- `0xf8a21060` (`[13:0]`): `0x3020` (MV033V02) vs `0x3024` (reference `_cm` / 3..4 GiB).
- `0xf8a210c4..0xf8a210fc`: `0x173`/`0x1d3`/`0x133` (SD0 alt-3 + SD0 LDO) on MV033V02 vs `0x170`/`0x1f0`/`0x130` (GPIO mode 0) on `_cm` boards without SD0.
- `0xf8a210f8`: `0x173` (PWM1 shared regulator on MV033V02) vs `0x174` (fixed rail on MBG01 / `_cm`).
