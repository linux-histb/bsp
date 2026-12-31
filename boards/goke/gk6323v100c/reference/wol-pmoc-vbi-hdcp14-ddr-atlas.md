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
| `+0x0500` | `PMT_CTRL` | `[0]` Power-down (`1`); `[1]` Magic Packet enable; `[2]` Wake-up frame filter enable; `[3]` Enter PMT standby; `[6:5]` Wake status W1C (`0x60`); `[9]` Unicast wake enable (`0x200`). Enter PMT sets `\|= 0x69`; exit PMT clears `0x09` and writes `\|= 0x60`. |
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

- **USB Port Wakeup (`PERI_CTRL+0xb4`, `0xf8a200b4`)**: Bits `[2:0]` enable wakeup signaling on USB2 ports `0..2` (`c51_load_para @ 0x4b15d4..0x4b15fc`). The [PHY selects the armed ports](usb-ioshare-sd-fmc-peripherals.md#selecting-remote-wake-ports) and clears the mask on resume.
- **GPIO5 Always-On PL061 Wake (`0xf8004400..0xf800441c`)**:
  - `0x400` (`GPIODIR`): clear target pin mask bits (input).
  - `0x404` (`GPIOIS`): `0` = edge-sensitive, `1` = level-sensitive.
  - `0x408` (`GPIOIBE`): clear target pin mask bits (single-edge/level).
  - `0x40c` (`GPIOIEV`): `0` = falling/low, `1` = rising/high.
  - `0x41c` (`GPIOIC`): write pin mask to clear stale latches.
  - `0x410` (`GPIOIE`): set pin mask to unmask interrupt; poll `0x418` (`GPIOMIS`) & mask, then clear `IE` & `IC` on wake.
- **KeyLED Always-On Wake (`0xf8003000..0xf8003034`)**:
  - Poll `0xf8003008` (`KEYLED_STATUS`) bits `[1:0]`; when non-zero, read latched key bitmap from `0xf800300c` (`KEYLED_KEYS`) and W1C `0xf8003008`.
- **Open-Source TF-A / Linux 8051 Mailbox ABI (`0xf8407048..0xf840705b`, `0xf8407fec..0xf8407fff`)**:
  - `0x7048` (`MCU_WFI_MASK`): `[7:4]` online CPU3..CPU0 `STANDBYWFI` bitmask (`0xf0` default when zero, excluding already-offlined cores).
  - `0x704c` (`MCU_WAKE_FLAGS`): `BIT(0)` CEC, `BIT(1)` ETH WoL (S3), `BIT(2)` USB (S3), `BIT(3)` GPIO5 AON, `BIT(4)` KeyLED AON.
  - `0x7050` (`MCU_GPIO_WAKE`): `[7:0]` GPIO5 pin mask, `[15:8]` active-high polarity mask, `[23:16]` level-sense mask.
  - `0x7054` (`MCU_CEC_MASK`): `[14:0]` HDMI CEC logical-address capture mask (`0` falls back to Playback Device 1 `LA 4` / `0x0010`).
  - `0x7058` (`MCU_CEC_PHYS_ADDR`) holds the playback physical address in bits 15:0 for one S3 transition. Zero disables selection by route. See the [CEC routing contract](suspend-to-ram.md#cec-input-selection-in-s3).
  - `0x7fec` (`MCU_DIAG`) records the fault stage. `0x8051e001` indicates a WFI timeout or an APB failure during handoff or before the power request. `0x8051e002` indicates a missing `SC_POWER_STAT[7:4] == 6` power-off acknowledgement or a mandatory power or wake-source I/O failure after WFI. In the latter case the 8051 restores core power and waits for the rail to settle before accessing WDT0.
  - `0x7ff0..0x7ff7` (`MCU_WAKE_KEY_LO/HI`): matched IR frame, GPIO5 pin mask, or KeyLED code.
  - `0x7ff8` (`MCU_WAKE_REASON`): `0`=none, `1`=IR, `2`=Timer, `3`=CEC, `4`=ETH WoL, `5`=USB, `6`=GPIO5, `7`=KeyLED.
  - `0x7ffc` (`MCU_STANDBY_SEC`): 32-bit little-endian elapsed standby seconds consumed and cleared by `rtc-gk6323-pmoc.c`.

### 2.4 Factory 8051 Hardware IR Protocol Timing Tables (`0xf8001004..0xf8001018`)

Extracted from 802 `g_c51_code` at `0x464e` (four 24-byte big-endian entries for 24 MHz input clock, 10 us units):

| Protocol Type | `0x1004` (`CFG`) | `0x1008` (`LEADS`) | `0x100c` (`LEADE`) | `0x1010` (`SLEADE`) | `0x1014` (`B0`) | `0x1018` (`B1`) |
| --- | --- | --- | --- | --- | --- | --- |
| `0`: NEC Simple / Full | `0x00001f17` | `0x033c03cc` | `0x019e01e6` | `0x00b4010e` | `0x00270054` | `0x008700cb` |
| `1`: TC9012 | `0x00005f17` | `0x019e01e6` | `0x019e01e6` | `0x00000000` | `0x002d0043` | `0x008700cb` |
| `2`: NEC 2-Header | `0x00009f17` | `0x012a01b5` | `0x009300d8` | `0x00000000` | `0x0014003c` | `0x006400b4` |
| `3`: Sony 12-bit | `0x0000cb17` | `0x00c00120` | `0x00300048` | `0x00000000` | `0x00300048` | `0x00600090` |
| `>=4`: Raw SW Mode | `0x3e800197` | *(unused)* | *(unused)* | *(unused)* | *(unused)* | `0x1028 = 0x0f` |

#### Decoded standby wake

Offsets below are relative to the AON IR base `0xf8001000`. CM311-5 defaults to preset 0. The RTC driver can select one override before S3 or S5.

| Offset | Register | CM311-5 standby use |
| --- | --- | --- |
| `+0x00` | `IR_ENABLE` | Write `1` to enable reception and `0` to stop. The clock and reset are controlled by `0xf8000048[4:5]`. |
| `+0x04..+0x18` | `CFG`, `LEADS`, `LEADE`, `SLEADE`, `B0`, `B1` | Program the six words from the row above after `IR_BUSY` becomes zero. |
| `+0x1c` | `IR_BUSY` | Poll the low byte with a bounded retry before configuration. |
| `+0x20` | `IR_DATAH` | The current decoded standby path does not read this register. |
| `+0x24` | `IR_DATAL` | Read the decoded word. Discard stale data before arming. |
| `+0x28` | `IR_INTM` | Program `0x0007000e` for the current NEC decoded standby path. |
| `+0x2c` | `IR_INTS` | Poll `[19:16]`. Match a key only when the nibble is `1`. Discard and drain other nonzero values. |
| `+0x30` | `IR_INTC` | Write `0x0f` to acknowledge the decoded status bits. |
| `+0x34` | `IR_START` | Write `1` to start reception. Drain stale events before reporting readiness. |

The [CM311-5 board profile](../../../cmcc/cm311-5-mv033v02/board.toml) supplies eight NEC power words. The build validates the command byte and its complement but allows extended NEC addresses that use both address bytes. For example, `IR_DATAL = 0x23dcff00` corresponds to the bytes `00 ff dc 23` in register order and Linux scan code `0x00dc`. Standby compares the full register word against the configured list. On an IR wake it reports reason `1` and that word in `wake_key_lo`, with `wake_key_hi` set to zero. The board's [NEC keymaps](../../../cmcc/cm311-5-mv033v02/ir/README.md), TF-A assembler configuration (`src/trusted-firmware-a/plat/hisilicon/gk6323v100c/assemble.py`), and 8051 standby source (`src/trusted-firmware-a/plat/hisilicon/gk6323v100c/standby.asm`) define the current input and output format.

The 802 `g_c51_code` dispatch at `0x63b6..0x63c6` sends types 0 through 3 to the same decoded handler. At `0x49a3..0x49bf` it checks bit 16 of `IR_INTS` and reads `IR_DATAL`. At `0x49c5..0x49ff` it compares all 32 bits to the key table without a protocol-specific bit shift. It publishes a high word from the matched table record. The decoded path does not read `IR_DATAH`. Type 4 and above dispatch to the separate raw-pulse path starting at `0x4727`.

The optional TF-A builds now support `nec`, `tc9012`, `nec-2-header` and `sony-12`. Select the mode in the BSP board's `pmoc_ir_protocol` and supply actual full DATAL words in `pmoc_wake_keys`. Direct TF-A builds use `HISTB_PMOC_IR_PROTOCOL` and `HISTB_PMOC_KEYS`. The BSP verifies the non-default mode recorded in the generated firmware include. Every BSP preset requires one to eight distinct wake words. NEC checks the command complement and drains mixed status without waking. The auxiliary modes use the factory shared bit-16 gate and full-word compare, with the replacement mailbox reporting the matching low word. The emulator validates the programmed timings and matching. Only the supplied NEC handset has physical wake evidence.

#### Raw mode and verification

The awake Linux IR receiver driver (`src/linux/drivers/media/rc/ir-hix5hd2.c`) provides an independent raw-mode reference (`cm311_5_defconfig` enables all 11 upstream `rc-core` in-kernel protocol decoder modules — NEC, RC5, RC6, Sony, JVC, Sanyo, Sharp, MCE_KBD, XMP, iMON, and RC-MM — plus `CONFIG_LIRC=y` `/dev/lirc0` raw pulse delivery for vendor-specific protocols such as TC9012/Polsat while awake). On the CPU MMIO path it reads the FIFO count from `IR_DATAH[6:0]` and pops `IR_DATAL`. The low 16 bits of each raw word are pulse length and the high 16 bits are space length, both in 10 microsecond units. Its raw interrupt path observes receive, timeout, and overflow at `IR_INTS[26:24]` and acknowledges at `IR_INTC[18:16]`. The 802 `g_c51_code` table at `0x46ae` contains four pulse-distance and two Manchester profiles. The retail kernel lacks this standby symbol. Its `g_8051_code` image is for HDMI.

BL31 advertises version `0x49520001` at `0xf840705c`. On entry to S3 or
S5 Linux writes the low and high wire words to `0xf8407064/68`, then the
profile to `0xf8407060`. Zero selects the compiled power table. Values
1–4 select the decoded presets in table order. Values 5–8 select 12-,
32-, 48- or 40-bit pulse-distance matching. Values 9–10 select 14-bit
RC5 or 37-bit RC6 mode 6A. The board [IR instructions](../../../cmcc/cm311-5-mv033v02/ir/README.md)
give example wire words.

`pmoc_ir.c` computes the control and symbol counts at `0xf840706c` and
the timings at `0xf8407070`. Raw windows begin at offsets `0x7100` and
`0x7300`. The second sequence handles the alternate toggle. The 40-bit
profile has an extra header after 20 bits. `standby_ir.asm` retains
progress across FIFO batches, discards overflow and incomplete frames
and reports the configured full key on a match. The receiver uses
`IR_CFG=0x3e800197`, `IR_INTM=0x0f` and `IR_INTC=0x70000`.

[Host tests](../../../../tests/test_pmoc_ir.py) run the actual BL31 loader
and assembled 8051 logic. Replaying 23 measured NEC frames from 21
handset keys accepted each exact word and rejected every one-bit
change. An SRAM-only test on the physical 8051 matched all 54 expected
outcomes across 101 FIFO batches. This isolates instruction execution.
Optical timing, receiver interrupts and wake remain separate checks.


---

## 3. HDMI HDCP 1.4 TX Engine Register Map (`0xf8ce2000..0xf8ce20fc`)

Disassembled from `hdmi_tx_hdcp_regs_init` (`ioremap(0xf8ce2000, 0xfc)`), all 93 `hdmi_reg_hdcp1x_*` accessors, and `hal_hdmi_hdcp14_load_key`. This documents the non-secure hardware controller register interface only (if provisioned in OTP/storage, HDCP 1.4 device keys are loaded internally by hardware command and never exposed to software; CM311-5 MV033V02 `CA:0, TEE:0` factory storage provisions no HDCP 1.4 key data and uses the HDCP 2.2 8051 MCU exclusively).

| Offset from `0xf8ce2000` | Fields (Access & Bits) | Purpose |
| --- | --- | --- |
| `+0x0000` | `key_load` (W `[0]`), `key_cmd` (W `[5:1]`), `key_cmd_valid` (RW `[6]`), `cmd_done` (RW W1C `[7]`), `bist0_err` (RW W1C `[8]`), `bist1_err` (RW W1C `[9]`), `bist2_err` (RW W1C `[10]`) | Internal key-RAM load & BIST control |
| `+0x0004` | `key_aksv_byte0` (R `[7:0]`), `byte1` (R `[15:8]`), `byte2` (R `[23:16]`), `byte3` (R `[31:24]`) | Transmitter AKSV bytes 0..3 |
| `+0x0008` | `key_aksv_byte4` (R `[7:0]`) | Transmitter AKSV byte 4 |
| `+0x000c` | `vmute_ctrl` (RW `[0]`), `amute_ctrl` (RW `[2:1]`) | HDCP video/audio mute policy |
| `+0x001c` | `sec_enc_en` (RW `[0]`), `sec_rpt_on` (RW `[1]`) | Secondary encryption / repeater flags |
| `+0x0020` | `enc_en` (RW `[0]`), `an_stop` (RW `[1]`), `rpt_on` (RW `[2]`), `ri_trush` (RW `[3]`), `ri_hold` (RW `[4]`), `ri_comp` (RW `[11:5]`) | Cipher engine & Ri' compare control |
| `+0x0024` | `i_cnt` (R `[6:0]`), `bksv_err` (RW `[7]`), `ri_rdy` (R `[8]`) | Engine status & Ri' ready |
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
| `+0x008c` | `fsm_state` (R `[3:0]`) | HDCP 1.4 auto-check FSM state |
| `+0x00e0..+0x00f0` | `rpt_calc_vh0..rpt_calc_vh4` (RW/W `[31:0]`) | Locally calculated SHA-1 `V` words |
| `+0x00f4` | `sha_check` (W `[0]`) | Trigger hardware `V == V'` compare |
| `+0x00f8` | `sha_ok` (R `[0]`), `sha_invalid` (R `[1]`) | Hardware `V == V'` compare result |

- **Hardware Key-Load & BIST Sequence (`hal_hdmi_hdcp14_load_key`)**: Hold HDCP 2.2 MCU in reset (`MV310_PWD_RESET[10]=1`), clear `cmd_done`, assert `key_load=1`, poll `cmd_done` (up to 5 x 1 ms), clear `cmd_done`; then clear `bist0/1/2_err`, write `key_cmd=4`, `key_cmd_valid=1`, poll `cmd_done`, verify `bist0_err + bist1_err + bist2_err == 0`, clear `cmd_done` and `key_cmd=0`.

**CM311-5 MV033V02.** The factory `securestore` filesystem contained only
an empty `lost+found` directory. The archived `trustedcore` digest matched
20 MiB of zeros. With DRM protection undesired, the internal load and
BIST commands both completed and BIST reported failure. The retail reset
and authentication paths use `+0x1c[0]` to control encryption. The idle
engine had `+0x20[0]=1` even though `+0x1c[0]` and automatic checking were
clear. The test left both controls and the 2.2 reset state unchanged.
No private material was read or supplied. The 1.4 controller is present
but unusable on this unit with its factory provision.

The retail `libgk_msp` HDMI input at `0x32254` accepts up to 1024
bytes from its caller. The separate cipher input at `0xc76d8` checks
for a 332-byte record. Neither path supplies the original provision.
The retail recovery path reloads existing data. The working HDCP 2.2
MCU has a separate firmware and authentication path.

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

Annex-B start-code detector inside the VDEC cluster (`scd_hal_open @ 0x69d1e0`, `scd_hal_write_reg @ 0x69dfcc`, `scd_hal_start @ 0x69d5ac`, GIC SPI 104, routed through VDEC SMMU `0xf8c3d000` SPI 149; implemented and silicon-verified in `drivers/media/platform/hisilicon/gk-vdec/gk-vdec-scd.c`):

| Offset | Register Role (Silicon-Verified) |
| --- | --- |
| `+0x00` | `SCD_START` (`0` written before setup, `1` triggers scan) |
| `+0x04` | `SCD_IRQ_MASK` (`0` = unmask completion IRQ on SPI 104, `1` = mask) |
| `+0x08` | `SCD_IRQ_CLEAR` (`1` clears pending completion IRQ) |
| `+0x0c` | `SCD_IRQ_PENDING` (`BIT(0)` completion pending) |
| `+0x14` | `SCD_MODE` (`[3:0]` codec proto, `[6:4]` slice_check, `[8:7]` avs_flag, `[12:9]` mpeg4/h264 flags, `[13]` short_startcode) |
| `+0x18` | `SCD_PRE_LSB` (low 32 bits of 6-byte cross-chunk carry prefix) |
| `+0x1c` | `SCD_PRE_MSB` (high 16 bits `[15:0]` of 6-byte cross-chunk carry prefix + carry byte count `[19:16]`) |
| `+0x20` | `SCD_DN_MSG_ADDR` (down-message physical/IOVA address `>> 2`, word-addressed) |
| `+0x24` | `SCD_UP_MSG_ADDR` (up-message ring physical/IOVA base `>> 2`, word-addressed) |
| `+0x28` | `SCD_UP_WORDS` (output UP ring capacity in **32-bit words** = `3 * up_records`, NOT bytes) |
| `+0x2c` | `SCD_SEG_FIRST` (input segment ring start address `>> 2`) |
| `+0x30` | `SCD_SEG_LIMIT` (input segment ring end/limit address `>> 2`) |
| `+0x34` | `SCD_SEG_INIT` (initial byte cursor inside segment ring) |
| `+0x38` | `SCD_JOB_ZERO` (`0` written per job) |
| `+0x44` / `+0x48` / `+0x4c` | Readback status: `+0x44 << 2` 64B-aligned wrapped UP write pointer, `+0x48` last consumed input byte offset, `+0x4c` exact UP byte write pointer |

---

## 6. FMC100 Parallel Raw NAND Pad Timing & KeyLED External ICs

### 6.1 FMC100 Parallel Raw NAND Sync Timing (`gkfmc100_set_sync_timing @ 0x9e71b4`)

`gkfmc100_set_ifmode` selects `FMC_CFG[2:1]` = `0` (`ifmode=1`: SPI-NOR), `2` (`ifmode=2`: parallel NAND), `1` (`ifmode=3`: SPI-NAND) and sets `FMC_CFG[0] = 1` (1 ms settle). For synchronous ONFI/Toggle raw NAND, `gkfmc100_set_sync_timing` reprograms IOShare `0xf8a21000` bits `[8:4]` (`mask = 0x1f0`) on shared eMMC/NAND pins:

| IO Voltage (`get_nand_io_voltage`) | Sync Type (`flags`) | Pads `0x10..0x28` (D0..D6), `0x0c` | Pads `0x08`, `0x3c` | Pad `0x40` | Pad `0x30` (CLK) |
| --- | --- | --- | --- | --- | --- |
| `0` (`3.3 V`) | ONFI (`0x10`/`0x40`) | `0x1e0` (`480`) | *(unchanged)* | `0x1f0` (`496`) | `0x1d0` (`464`) |
| `1` (`1.8 V`) | ONFI (`0x10`/`0x40`) | `0x1b0` (`432`) | *(unchanged)* | `0x1b0` | `0x1b0` (`432`) |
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
- `0xf8a210f8`: `0x173` (PWM1 shared regulator on MV033V02) vs `0x174` (fixed rail on reference `_cm` profiles).

---

## 8. DVB Demux (`0xf9c00000`, SPI 82) RAM IPPort & Internal Queue MMU Contract

Retail CM311-5 `stock` (`vmlinux_4.9.bin`) compiles **zero** DMX symbols and leaves `CRG+0xfc = 0x01000000` (reset asserted, clock gated) because CM311-5 MV033V02 has no broadcast tuner. The complete register contracts below are extracted directly from `Ref802` (`kernel802.bin`) `DmxHalIPPort*` (`0x0088e190..0x0088ef3c`, `0x00892378..0x0089291c`, `0x008954ec..0x008955e4`) and `DmxHal*Mmu*` (`0x00894cc4..0x008953b0`).

Linux uses [IP port 0 for memory replay](media-vdec-vpss-dmx-crypto.md#memory-input-on-gk6323) on this board. The record queue and RAM port use the physical DMA bypass.

### 8.1 RAM IPPort Descriptor Ring & Backpressure (`0xf9c0c800 + port * 0x100`)

| Offset (from `0xf9c00000`) | Ref802 Symbol(s) | Bitfields & Semantics |
| --- | --- | --- |
| `+0xc800 + p*0x100` | `DmxHalIPPortDescSet` (`0x88e8f0` helper) | `IP_DESC_BASE`: descriptor ring base address (`[31:0]`). |
| `+0xc804 + p*0x100` | `DmxHalIPPortDescSet` | `IP_DESC_SIZE`: `[15:0]` descriptor ring depth. |
| `+0xc808 + p*0x100` | `DmxHalIPPortDescGetRead` (`0x88eda0`) | `IP_DESC_PTR` has the fetch index in bits 15..0 and the producer index in bits 31..16. Fetch precedes payload completion. |
| `+0xc810 + p*0x100` | `DmxHalIPPortDescAdd` (`0x88e950`) | `IP_DESC_ADD`: `[15:0]` number of newly submitted descriptors. |
| `+0xc818 + p*0x100` | `DmxHalIPPortSetIntCnt` (`0x88e9f8`) | `IP_INT_CNT`: `[3:0]` descriptor completion interrupt threshold. |
| `+0xc820 + p*0x100` | `DmxHalIPPortSetAttr` (`0x88e190`) | `IP_CFG` has the sync acquisition threshold in `[2:0]`, loss threshold in `[5:4]`, `[9:8]` descriptor/packet mode (`0x300` for raw mode). |
| `+0xc830 + p*0x100` | `DmxHalIPPortRateSet` (`0x88e7c4`) | `IP_RATE_CFG`: RAM IPPort playback rate pacing word. |
| `+0xc834 + p*0x100` | `DmxHalIPPortIsEnbled` / `__DmxHalIPPortStartStream` (`0x88e5dc`, `0x88e664`) | `IP_STOP`: `[0]` active-low RAM IPPort stream stop/enable (`0` = stream enabled/running, `1` = stopped/disabled). |
| `+0xc840 + p*0x100` | `DmxHalSetFlushIPPort` (`0x892378`) | `IP_FLUSH`: `[0]=1` flush in-flight RAM IPPort descriptors. |
| `+0xc880` / `+0xc884` / `+0xc888` (`+ p*0x100`) | `DmxHalIPPort{Enable,Disable,Get,Clear}*Int*` (`0x88ea8c..0x88ef3c`) | `IP_INT_CLR` / `IP_INT_ENA` / `IP_INT_STA`: `[0]` sync-lost IRQ, `[5]` output-desc IRQ, `[8]` port-level master IRQ enable (gated at top-level `+0xc104` bits `[23:20]` and `[30:28]` for ports `0..6`). |
| `+0xc890` / `+0xc898` / `+0xc89c` / `+0xc8a0` (`+ p*0x100`) | `DmxHalIPPortSetTsCountCtrl` / `Get*Cnt` (`0x88e3a8..0x88e554`) | `+0xc890[0]` TS counter enable; `+0xc898` TS packet count; `+0xc89c[23:16]` sync-byte error count; `+0xc8a0[23:16]` sync-lost count. |
| `+0xc8c0 + p*0x100` | `DmxHalIPPortSetSyncLen` / `SetAutoScanRegion` (`0x88e270`, `0x88e30c`) | `[7:0]` sync lock len, `[15:8]` sync lost len, `[23:16]` auto-scan len, `[25:24]` auto-scan step. |
| `+0xc200`, `+0xc220 + p*0x20 + w*4`, `+0xc340..+0xc3a4` | `DmxHalIPPortAutoClearBP` (`0x8925b8`), `DmxHal{Attach,Detach}IPBPFQ` (`0x8954ec`, `0x8955e4`), `DmxHal{Get,Clr}IP*BPStatus` (`0x892610..0x89291c`) | FQ-to-IPPort backpressure auto-clear (`+0xc200`), per-port FQ backpressure bitmask attach/detach (`+0xc220`), and backpressure status/clear banks (`+0xc340..+0xc3a4`). |

### 8.2 Internal Queue & RAM MMU (`+0xc700..+0xcf58`)

Unlike the 7 HiSTB SMMU v2 media blocks (`+0xf000` wrapper), GK6323 DMX integrates an internal queue/RAM MMU inside `0xf9c00000`:

| Offset (from `0xf9c00000`) | Ref802 Symbol(s) | Bitfields & Semantics |
| --- | --- | --- |
| `+0xc104` | `DmxHalEnableMmu` (`0x894cf8`) | Top-level DMX IRQ enable: `[0]=1` enables DMX MMU interrupt propagation to SPI 82. |
| `+0xc700` / `+0xc704` / `+0xc708` | `DmxHalEnableMmu` (`0x894cf8`), `DmxHal{Get,Clr}MmuIntStatus` (`0x894eac`, `0x894ef0`) | `MMU_INT_CLR` / `MMU_INT_ENA` / `MMU_INT_STA`: `[1:0]` = `0x3` (read/write MMU fault IRQ clear/enable/status; `+0xc704 \|= 0x3` is written exclusively inside `DmxHalEnableMmu`, whereas `DmxHalEnMmuInt` `0x894e44` / `DmxHalDisMmuInt` `0x894e78` / `DmxHalEnableGblMmu` `0x894cc4` are empty no-op stubs). |
| `+0xcf00` | `__DmxHalEnableRamMmu` (`0x8951c4`) | `RAM_MMU_EN_TRIG`: per-RAM-port write-1 MMU enable/start trigger (non-RMW store of `BIT(ram_port)` after clearing bypass in `+0xcf20`). |
| `+0xcf10 + w*4`, `+0xcf30 + w*4` | `DmxHal{Enable,Disable}OQMmu` (`0x894ffc`, `0x8950f0`) | `+0xcf30 + w*4`: active-high per-OQ MMU **bypass/disable** bitmask (`1` = disabled/bypass, `0` = enabled; cleared by `DmxHalEnableOQMmu`, set by `DmxHalDisableOQMmu`); `+0xcf10 + w*4`: per-OQ write-1 MMU enable/start trigger (non-RMW store of `BIT(oq & 31)` in `DmxHalEnableOQMmu`). |
| `+0xcf20` | `__DmxHal{Enable,Disable}RamMmu` (`0x8951c4`, `0x8952ec`) | Active-high per-RAM-port MMU **bypass/disable** bitmask (`1` = disabled/bypass, `0` = enabled; cleared by `__DmxHalEnableRamMmu`, set by `__DmxHalDisableRamMmu`). |
| `+0xcf40` / `+0xcf44` | `DmxHalEnableMmu` (`0x894cf8`) | `MMU_TTBR_RD` (`+0xcf40`) and `MMU_TTBR_WR` (`+0xcf44`): shared non-secure 1-level page-table physical base (`drv_smmu_get_page_table_addr`). |
| `+0xcf4c` | `DmxHalEnableMmu` (`0x894cf8`) | `MMU_CFG`: cleared to `0` on init. |
| `+0xcf50` / `+0xcf54` / `+0xcf58` | `DmxHalGetMmuErrAddr` (`0x894f48`), `DmxHalGetMmuErrInfo` (`0x894fb0`) | `+0xcf50[31:12]` faulting page frame number (20-bit PFN), `+0xcf54` faulting address word, `+0xcf58` fault channel/access info word. |
