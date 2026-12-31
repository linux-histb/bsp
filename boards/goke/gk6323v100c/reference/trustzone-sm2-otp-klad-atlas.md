# GK6323V100C Complete TrustZone BL31, SM2, RSA, OTP v200, ADVCA/KLAD & Multicipher HDCP Hardware Atlas

**Scope**: Clean-room, disassembly-verified forensic closure of the final remaining silicon registers and firmware layers in factory GK6323V100C images (`stock` CM311-5 dump, reference `802`, `bl31.bin`, `fastboot.ub`, `vendor`, and `system`): EL3 BL31 platform initialization, TEE absence proof, hardware SM2 elliptic-curve coprocessor (`0xf9a38000`), RSA hardware table metadata (`0xf9a30000`), OTP v200 controller (`0xf8ab0000`), ADVCA/KLAD keyladder (`0xf8a90000`), and Multicipher HDCP key-RAM engine (`0xf9a00000`).

**Safety notice**: This specification documents hardware register interfaces for open-source completeness and archival hardware preservation. It contains zero device-specific identifiers, keys, or secrets. OTP programming registers permanently blow on-chip eFuses (irreversible one-time writes) and must never be enabled in unattended or default kernel drivers.

---

## 1. TrustZone EL3 (`BL31`) & TEE Forensic Closure

### 1.1 Factory `BL31` (`p7` / `bl31.bin`, 55,296 bytes)

Full AArch64 disassembly of factory `bl31.bin` (`v2.0(debug):b05835d-dirty`, matching the first 55,296 bytes of retail `p7` byte-for-byte) proves it is upstream ARM Trusted Firmware v2.0 with four small Goke platform routines and **zero** proprietary SiP SMC handlers:

| Routine / Offset | Physical MMIO Accessed | Exact Behavior | Open-Source TF-A Parity |
| --- | --- | --- | --- |
| Media & Security Unlock (`0x1a6c..0x1ac4`) | `0xf8ca0820`, `0xf8ca0860`, `0xf8ca08a0`, `0xf8ca08e0` (`\|= 0x00040040`); `0xf8a80010` (`= 0`, then `= 0x3eb6f7bc`) | Enables non-secure access for media/display masters and unlocks non-secure peripheral masks | **100% implemented** in `plat/hisilicon/gk6323v100c/` |
| SMP Secondary CPU Bring-up (`0x1b74..0x1c20`) | `0xf8a80030 = 0xf` (`REG_PERI_CPU_AARCH_MODE`); `0xf8a80034 = entry` (`REG_PERI_A53_RVBARADDR`); `0xf5040014 + cpu*0x1c` (PMC power state `== 3`); `0xf5810000 + cpu*4` (`GK6323_CPU_CTRL_BASE`, `BIT(2)` clear, `BIT(0)` set) | Releases secondary Cortex-A55 cores into EL3 warm entry | **100% implemented** |
| GIC-600 & CPU Power-Down (`0x1904..0x19e0`) | `0xf1040024 + cpu*0x20000` (`GICR_PWRR = 0`, wait `BIT(3) == 0`) | Standard ARM GIC-600 redistributor wake and PSCI CPU suspend/off | **100% implemented** |
| System Reset (`0x1b10..0x1b70`) | `0xf8a22178` (`BIT(4)=0, BIT(0)=1`), `0xf8a2cc00 = 0x1acce551`, `0xf8a2c000 = 0x100`, `0xf8a2c008 = 3` | Enables SP805 WDT0 and triggers cold reset | **100% implemented** (plus 8051 S3 & deep-off, whereas factory `bl31.bin` leaves `System Off` unimplemented) |
| Runtime SMCs (`0x2688..0x2720`, `0x52b4..0x5534`) | None | Standard ARM SMCCC StdSvc (`0x8400ff00..ff03`), PSCI, and upstream dummy `tspd` (`0xf200xxxx` / `0xbf00ff01..ff03`) | **100% implemented** (PSCI + SMCCC) |

### 1.2 Proof of Zero TEE / OP-TEE / TrustedCore Binary in Factory Firmware

1. Retail CM311-5 `p17` (`trustedcore`, 20,971,520 bytes) is **100% zero-filled** (`0x00`).
2. Reference `802` `update.zip` contains **no** `tee.img` or `trustedcore.img` partition image.
3. Factory `bl31.bin` contains upstream ARM test dispatcher `services/spd/tspd/` which prints `"No TSP provided by BL2 boot loader, Booting device without TSP initialization. SMC's destined for TSP will return SMC_UNK"`.
4. Both `stock` and `802` Linux kernels contain zero `optee`/`tzdriver`/`tc_client` drivers: `drv_tee_common_init`, `drv_osal_tee_open_session`, and `drv_osal_tee_close_session` return `0` immediately; `drv_osal_tee_command` logs `"Unsupport communication with TEE"` and returns `-1`; `drv_sec_mmz_alloc` immediately frees and returns `-1`.
5. `vendor` and `system` partitions contain zero `.ta` or `.sec` Trusted Application binaries.

---

## 2. Crypto Hardware Table (`hard_info_table` vs `nsec_hard_info_table`)

Disassembled from `hard_info_table` (`stock @ 0x1653c08`, 10 x 40-byte entries) and `nsec_hard_info_table` (`0x1653d98`). At boot, `module_addr_map` calls `drv_symc_is_secure()`, which toggles `0xf9a00304[0]` (`SEC_CHN_CFG`) and reads it back: if the write does not stick (Non-Secure CPU), `hard_info_table` is overwritten with `nsec_hard_info_table`.

| Slot | Name (Secure Table) | Base / Size | CRG Reg | Clk / Rst Bits | GIC SPI | Version Reg / Expected | Non-Secure Table (`nsec_hard_info_table`) |
| ---: | --- | --- | --- | --- | ---: | --- | --- |
| `0` | `cipher` (SYMC) | `0xf9a00000` / `0x4000` | `0xf8a223c0` | clk `0`, rst `4` | `126` (`0x7e`) | `+0x308` = `0x20170928` | `multicipher` (`0xf9a00000`, SPI `75` / `0x4b`, `flags = 0x3c`: omits `BIT(0)` reset & `BIT(1)` clk gate in factory NS mode) |
| `2` | `cipher` (HASH) | `0xf9a00000` / `0x4000` | `0xf8a223c0` | clk `0`, rst `4` | `126` (`0x7e`) | *(none)* | `multicipher` (`0xf9a00000`, SPI `75`, `+0x308` = `0x20161031`, `flags = 0x34`: `BIT(3)` `is_crg_map` clear vs Slot 0's `0x3c` because Slot 0 maps shared CRG `0xf8a223c0`; full `+4` mask: `BIT(0)=is_reset`, `BIT(1)=is_clock`, `BIT(2)=is_reg_map`, `BIT(3)=is_crg_map`, `BIT(4)=is_ver_check`, `BIT(5)=is_irq`) |
| `3` | `rsa` | `0xf9a30000` / `0x1000` | `0xf8a80060` | clk `16`, rst `15` | `79` (`0x4f`) | `+0x90` = `0x20160907` | Zeroed (absent in NS; Linux uses SW `mbedtls_rsa_*`) |
| `5` | `trng` | `0xf8005200` / `0x0100` | *(always-on)* | -- | *(polled)* | -- | Zeroed in `nsec_hard_info_table` (`stock @ 0x1653e60`; factory `stock` retains `hard_info_table[5]` on `TEE:0` CM311-5 because BL31 unlocks TZPC, and Linux accesses `0xf8005200` directly via `histb-rng.c`) |
| `6` | `sm2` | `0xf9a38000` / `0x1000` | `0xf8a80060` | clk `12`, rst `9` | `157` (`0x9d`) | `+0x88` = `0x00000009` | Zeroed in NS table (full HW driver compiled in kernel) |

**RSA proof**: Zero instructions in `stock` or `802` access module 3 (`0xf9a30000`); `rsa_no_padding` (`0x571e08`) calls `mbedtls_rsa_public` / `mbedtls_rsa_private` in software.

---

## 3. Hardware SM2 Elliptic-Curve Coprocessor (`0xf9a38000`, SPI 157)

Disassembled from all 22 `drv_sm2_*` functions (`0x569f24..0x56c290`) and `sm2_interrupt_isr` (`0x569fb4`). Clock/reset live in `0xf8a80060` (bit `12` clock gate, bit `9` soft reset).

### 3.1 Control, Interrupt & Side-Channel Masking Registers

| Offset | Name | Bitfields & Semantics |
| --- | --- | --- |
| `+0x000` | `SM2_BUSY` | `[0]` `1` = engine busy, `0` = idle (`drv_sm2_wait_free` polls up to 5000 x 1 ms). |
| `+0x004` | `SM2_WORK_MODE` | `[3:0]` operation mode; `[14:8]` operand length / sub-mode (`4` for normal ops, or explicit sub-mode such as `0x1f` when `[3:0] == 0xf`). |
| `+0x008` | `SM2_START` | Write `0x5` to start execution (`drv_sm2_start`). |
| `+0x020` | `SM2_INT_EN` | Read-modify-write `\|= 0x80000003` (`BIT(31)` global enable, `BIT(1:0)` done/err enable). |
| `+0x024` | `SM2_INT_STATUS` | Read in `sm2_interrupt_isr`. |
| `+0x028` | `SM2_INT_RAW` | Done condition: `([7:4] == 0x5) \|\| ([3:0] == 0xc)`. Clear by writing `[7:0] = 0x11` (`W1C`). |
| `+0x088` | `SM2_VERSION` | Expected hardware version `0x00000009` after reset release. |
| `+0x08c` | `SM2_KEY_RAND1` | Byte-swapped (`rev32`) odd-word random mask `r1` for DPA key masking. |
| `+0x090` | `SM2_KEY_CRC` | 16-bit CRC-16/CCITT (poly `0x1021`, init `0`, MSB-first) over masked key bytes (reversed word pairs) + `[r0, r1]` + `pad` zero bytes (`0` for `mul_mod`, `56` for `mul_dot`). |
| `+0x09c` | `SM2_KEY_MASK_MODE` | Write `0x5` when random key masking is active, or `0x0a` for unmasked scalar key. |
| `+0x100` | `SM2_KEY_RAND0` | Byte-swapped (`rev32`) even-word random mask `r0` for DPA key masking. |

### 3.2 Operand RAM Addressing & Byte Order

- **RAM offset formula (`drv_sm2_set_ram` / `drv_sm2_get_ram`)**:
  - `offset(bank, slot, word) = 0x200 + (bank << 10) + (slot * 0x60) + (word * 4)`.
  - Each 256-bit operand is 8 x 32-bit words written **in reverse word order** (`in[7]` -> word `0`, ..., `in[0]` -> word `7`) with per-word `rev32` byte-swap (big-endian bytes to hardware LSW-first little-endian words).
  - When `zero_pad != 0` (`drv_sm2_mul_dot`), remaining words up to 96 bytes (`+0x20..+0x5c` within the `0x60`-byte slot) are zero-filled.
  - Reading `bank == 0` (`drv_sm2_mul`) reads 16 words (512-bit product); all other banks read 8 words (256-bit result).

### 3.3 Hardware Operation Modes

| Operation | `WORK_MODE[3:0]` | Inputs (`bank`, `slot`) | Output (`bank`, `slot`) |
| --- | ---: | --- | --- |
| `add_mod` `(a + b) mod m` | `3` | `(0,0)=a`, `(1,0)=m`, `(2,0)=b` | `(3,0)` |
| `sub_mod` `(a - b) mod m` | `5` | `(0,0)=a`, `(1,0)=m`, `(2,0)=b` | `(3,0)` |
| `mul_modp` / `mul_modn` | `6` | `(0,0)=a`, `(1,0)=sm2p/sm2n`, `(2,0)=masked_b` (`set_key` pad=0) | `(3,0)` |
| `inv_mod` `a^-1 mod m` | `7` | `(0,0)=a`, `(1,0)=m` | `(3,0)` |
| `mod` `a mod m` | `8` | `(0,0)=a`, `(1,0)=m` | `(3,0)` |
| `mul` `a * b` (512-bit) | `9` | `(2,0)=a`, `(3,0)=b` | `(0,0)` (16 words) |
| `mul_dot` `k * P` (EC scalar mult) | `12` | `(0,0)=Px`, `(0,1)=Py`, `(0,2)=sm2n`, `(0,3)=sm2b`, `(2,0)=masked_k` (`set_key` pad=56), `(2,1)=sm2p`, `(2,2)=sm2a`, `(2,3)=sm2gx`, `(2,4)=sm2gy` (all `zero_pad=1`) | `(3,0)=Rx`, `(3,1)=Ry` |
| `add_dot` `P + Q` (EC point add) | `13` | `(0,0)=Px`, `(0,1)=Py`, `(2,1)=sm2p`, `(2,2)=sm2a`, `(2,3)=Qx`, `(2,4)=Qy` | `(3,0)=Rx`, `(3,1)=Ry` |
| `clean_ram` (zeroize RAM) | `15` (sub `0x1f`) | *(none)* | Clears all internal operand RAM |

- Embedded standard GM/T 0003.2 SM2 curve constants (`stock @ 0x9819e8..0x981b60`, big-endian byte arrays):
  - `p  = FFFFFFFEFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF00000000FFFFFFFFFFFFFFFF`
  - `n  = FFFFFFFEFFFFFFFFFFFFFFFFFFFFFFFF7203DF6B21C6052B53BBF40939D54123`
  - `a  = FFFFFFFEFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF00000000FFFFFFFFFFFFFFFC`
  - `b  = 28E9FA9E9D9F5E344D5A9E4BCF6509A7F39789F515AB8F92DDBCBD414D940E93`
  - `Gx = 32C4AE2C1F1981195F9904466A39C9948FE30BBFF2660BE1715A4589334C74C7`
  - `Gy = BC3736A2F4F6779C59BDCEE36B692153D0A9877CC62A474002DF32E52139F0A0`

---

## 4. Hardware OTP v200 Controller (`0xf8ab0000`, CRG `0xf8a220c0[10]`)

Disassembled from `hal_otp_v200_*`, `otp_v200_*`, `hal_otpc_*`, and `drv_otp_*` (`0x591cb0..0x593900`, `0x5ebe84..0x60c438`). Total OTP space is 4096 bytes (`0x000..0xfff`).

### 4.1 Controller Registers (`0xf8ab0000`)

| Offset | Name | Bitfields & Semantics |
| --- | --- | --- |
| `+0x000` | `OTP_CTRL` | `[1:0]` mode select (`2` = normal CPU read/write access). |
| `+0x004` | `OTP_MODE` | Read sets `[0]=0, [1]=1, [5:4]=2` (`(val & ~0x31) \| 0x22`); Write sets `[5:4]=1, [2]=1, [0]=1` (`(val & ~0x35) \| 0x15`). |
| `+0x008` | `OTP_WSTART` | Write `[0] = 1` to start fuse programming cycle (irreversible). |
| `+0x00c` | `OTP_STATUS` | `[0]` `1` = controller ready/idle; `[1]` `1` = write error (`"write OTP failed!"`); `[4]` `1` = read/access error (enforced as `-EACCES` in `hi3798mv310-otp.c:47-50,76-77`). |
| `+0x010` | `OTP_RDATA` | 32-bit word read from `OTP_RADDR`. |
| `+0x014` | `OTP_WDATA` | 32-bit word to burn at `OTP_WADDR`. |
| `+0x018` | `OTP_RADDR` | 4-byte aligned OTP byte address for read trigger. |
| `+0x01c` | `OTP_WADDR` | 4-byte aligned OTP byte address for write. |
| `+0x020` | `OTP_TIMING` | Program/read timing setup: RMW `\|= 0x34f` (`844 \| 3`). |
| `+0x024` | `OTP_CRC_STAT` | Hardware OTP CRC completion/status (`hal_otpc_crc_finish`). |
| `+0x170..0x17c, +0x1d0` | `OTP_DIE_ID` & `OTP_PHY_TRIM` | Factory non-secure `drv_sys_get_die_id[_64bit]` (`stock` `0x407048..0x4072e0`) reads per-die wafer/lot/coordinate ID words from `+0x170..0x17c` and `+0x1d0`; `hi3798mv310-otp.c` maps only `[0xf8ab0178, 0xf8ab017c)` (`GENMASK(30, 16)` FEPHY date selector) and intentionally omits per-die `DIE_ID` exposure. |
| `+0x1e4` | `OTP_SOFT_RST` | Write `1`, delay `10000` cycles, write `0`, delay `10000` (`otp_v200_set_reset`). CRG reset is `0xf8a220c0[10]` (1 ms pulse via `hal_advca_reset_otp`). |

### 4.2 Fuse Offset Map Summary (4 KiB Array)

- `0x000`: SP KLAD level, SM4/TDES disable, OTP global lock flags.
- `0x004`: DD+/DTS codec flags, secure chip flag, TZ enable, LPC enable/master, TS out disable, boot sel ctrl, DCAS/MISC/GG KLAD disable, bootload enc disable, runtime check, wakeup DDR check, version/MSID check, MC/PVR DPA clock enable.
- `0x008`: DDR scramble enable, CSA2/CSA3/R2R KLAD levels, low-power disable, boot sel/mode locks, DVB/R2R/SP/CSA3 KLAD locks, TS CW/SP/CSA3 deactive & hard-only flags, link-protect disable, bootload decrypt enable, global lock lock-bit.
- `0x00c`: Lock bits for `0x004` fuses (TS out, LPC, secure chip, boot sel, runtime check, wakeup DDR check, version/MSID check, DCAS/MISC/GG KLAD).
- `0x010`: Lock bits for HDCP root key, STB root key, vendor ID, chip ID, market ID, ID word, version ID, RSA root key, SCS/JTAG/right-ctrl backups.
- `0x014`: Root key lock bits (R2R, SP, CSA3, JTAG key).
- `0x018`: SCS active, CSA2/CSA3/R2R/SP deactive, CSA3 enable, JTAG read disable, debug disable, right ctrl enable, self-test disable, boot info disable, checksum read disable.
- `0x01c`: Root key lock status, self-boot disable backup, TZ area lock.
- `0x068`: Chip ID; `0x0a8`: ID word; `0x0ac`: Vendor ID; `0x0ad..0x0af`: SCS / JTAG / right-ctrl backup bytes.
- `0x2d0..0x2d1`: RSA root key CRC; `0x404`: USB disable; `0x420..0x424`: CSA2/R2R/SP/CSA3/JTAG root key CRCs; `0x42c..0x430`: Root key / HDCP root key / STB root key & CRC lock control.
- Calibration & trim offsets read by Linux `hi3798mv310-otp.c` (`gk6323v100c.dtsi`): `0x178` (`fephy_trim`), `0x258` (`temp_calibration`), `0x44c..0x44f` (`cpu-1200m`, `core`, `cpu-800m`, `gpu` HPM trims), and `0x4fc` (`chip_trim0`, dual-bound as HDMI IO trim and `"fephy-otp"` FEPHY base trim in `gk6323v100c-cm311-5.dts:271-272` / `hisi_femac.c:1108-1138`, see `chip-phy-timer.md:67-69`). (Other fuse words such as `vdec-sku` are not exposed by `hi3798mv310-otp.c`.)

---

## 5. Hardware ADVCA / KLAD Keyladder Controller (`0xf8a90000`, CRG `0xf8a220c0[8]`)

Disassembled from all 61..70 `hal_advca_*` functions (`0x5e81c8..0x5ee0a8`). Soft reset is `CRG+0xc0` (`0xf8a220c0`) bit `8` (assert `1`, clear `0`).

| Offset | Name | Bitfields & Semantics |
| --- | --- | --- |
| `+0x000` | `CA_CFG_STATUS` | `[0]` `vld` -- must read `1` before starting keyladder operations. |
| `+0x004` | `CSA2_CTRL` | `[1:0]` level, `[2]` alg (TDES/DES), `[3]` last-level flag, `[7]` AES (`alg==2`), `[8]` odd/even, `[15:9]` keyslot addr. |
| `+0x008` | `R2R_CTRL` | `[1:0]` level, `[2]`/`[7]` alg, `[15:8]` `(addr << 1)`. |
| `+0x00c` | `SP_CTRL` | `[1:0]` level (or `0x10` for lvl 4), `[2]`/`[7]` alg, `[3]` decrypt target, `[5]` last-level, `[15:8]` addr+odd, `[23:16]` descrambler mode. |
| `+0x010` | `CSA3_CTRL` | `[20]=1`, `[1:0]` level, `[2]`/`[7]` alg, `[3]` last-level, `[8]` odd/even, `[15:9]` keyslot addr. |
| `+0x014` | `LP_CTRL` | `[1:0]` level, `[2]` alg (for lvl 1), `[7]` AES; 128-bit result in `+0x050..+0x05c`. |
| `+0x018` | `SWPK_DEC_CTRL` | `[7]` AES, `[15:8]` keyslot addr; consumes `KLAD_DIN`. |
| `+0x01c` | `SWPK_ENC_CTRL` | `[0]=1`, `[7]` AES; 128-bit output in `+0x060..+0x06c`. |
| `+0x038` | `CA_STATE` | `[31]` busy (`< 0` while busy, poll up to 5000 iterations); `[3:0]` `err_state` (`0` = OK). |
| `+0x040` | `SECRET_KEY_CRC_FLAG` | Hardware secret key OTP checksum status bits. |
| `+0x050..+0x05c` | `LP_DOUT[0..3]` | 128-bit Link Protection output words. |
| `+0x060..+0x06c` | `SWPK_DOUT[0..3]` | 128-bit SWPK encryption output words. |
| `+0x070`, `+0x0d0..+0x0dc` | `DEVKEY_ENC_CTRL` & `DOUT` | Device key encryption trigger and 128-bit output words. |
| `+0x074`, `+0x080..+0x08c` | `DCAS_CTRL` & `DOUT` | `[3:0]` level (`4`/`5`/`9`), `[4]`/`[7]` alg, `[24]` odd/even, `[31:25]` addr; mode `9` returns 128-bit output at `+0x080..+0x08c`. |
| `+0x0c0` | `MISC_CTRL` | `[1:0]`/`[4]` level, `[2]`/`[7]` alg, `[3]` target, `[15:8]` addr, `[23:16]` mode. |
| `+0x0cc`, `+0x0f0..+0x0fc` | `CHIP_CONF_CMAC_CTRL` & `DOUT` | Write `1` to compute 128-bit chip-config CMAC into `+0x0f0..+0x0fc`. |
| `+0x100` | `TA_KLAD_CTRL` | `[1:0]` level, `[8]` clear, `[9]` alg select; streams 16-byte blocks via `KLAD_DIN`. |
| `+0x10c` | `IRDETO_CSA3_ACT_CTRL` | `[0]` alg bit; loads activation code from `KLAD_DIN`. |
| `+0x110` | `HCA_CTRL` | `[7:0]` HCA keyladder command. |
| `+0x144` | `LPC_DISABLE` | Read by PMOC S3 on ADVCA-fused boards (`get_lpc_disable`). |
| `+0x184` | `STB_ROOTKEY_CTRL` | `[7:0]` `(addr << 1)`, `[8]=1` (`0x100`). |
| `+0x198` | `SEC_STORE_CTRL` | `[7:0]` addr, `[8]` alg. |
| `+0x1a0..+0x1ac` | `KLAD_DIN[0..3]` | 128-bit (4 x 32-bit) encrypted keyladder input block. |
| `+0x338` | `MISC_RK_SEL` | `[1:0]` MISC root key selector (`0..3`). |

---

## 6. Multicipher HDCP Key-RAM & Secure Channel Config (`0xf9a00000`)

Disassembled from `drv_hdcp_encrypt` (`0x56982c`), `drv_symc_is_secure` (`0x5652d8`), `drv_symc_enable_secure` (`0x5648cc`), and `drv_hash_enable_secure` (`0x5681f8`). On CM311-5 MV033V02 (`CA:0, TEE:0`, factory `p17 trustedcore` is 20 MiB of `0x00` and factory `p6 securestore` is empty), no HDCP 1.4 key blob is provisioned in factory storage; HDMI content protection uses the in-tree HDCP 2.2 8051 MCU microcode (`boards/goke/gk6323v100c/firmware/gk6323-hdcp22-mcu-8051.bin`) instead, and only per-unit `MAC`/`SERIAL` identities and full factory backups remain outside Git:

| Offset | Name | Bitfields & Semantics |
| --- | --- | --- |
| `+0x000..+0x00c` | `CHAN0_IV[0..3]` | 128-bit IV for channel 0 HDCP AES-CBC (zeroed before key load). |
| `+0x080..+0x08c` | `CHAN0_DOUT[0..3]` | 128-bit AES-CBC output words (read after `CHAN0_CIPHER_CTRL[0]` clears). |
| `+0x100..+0x10c` | `CHAN0_KEY[0..3]` | 128-bit SW key when `keysel == 2`. |
| `+0x290` | `HDCP_CLEAR` | Write `0` before loading HDCP key stream. |
| `+0x300` | `HDCP_MODE_CTRL` | `[0]` enable, `[2:1]` `keysel` (root/keyslot/SW), `[6:4]` HDMI read enable (`0x70` set on completion, `[4,0]` cleared), `[9:8]` `ramsel` (target HDCP RAM bank). |
| `+0x304` | `SEC_CHN_CFG` | `[7:0]` SYMC channel secure mask, `[23:16]` HASH channel secure mask (bit `17` = HASH chn 1). Read-only in Non-Secure EL1 when TZPC restricts Multicipher (locked/TEE mode); writable from NS EL1 on `TEE:0` silicon after open-source BL31 unlocks TZPC (`0xf8a80010 = 0x3eb6f7bc`, used by `gk6323-multicipher-core.c` to write `0x00010001` = `MC_SEC_CH0_ONLY`). |
| `+0x318` | `HDCP_KSV_CRC` | `[15:12]` 4-bit hardware KSV CRC readback after key load. |
| `+0x398` | `HDCP_KEY_SEC_CFG` | `[15:0]` `\|= 0x2` on secure CPU during HDCP key load. |
| `+0x3a4`, `+0x3a8` | `SPACC_EVEN/ODD_KEY_TABLE_ADDR_SEC_CFG` | `[7:0]` per-channel secure even/odd key table flags. |
| `+0x400` | `CHAN0_CIPHER_CTRL` | `[0]` start (write `1`, poll until `0`), `[3:1]` alg (`1`=AES), `[6:4]` mode (`2`=CBC), `[7]` decrypt, `[15]` first-block IV load (`1` on block 0, cleared to `0` for subsequent blocks). |
| `+0x420..+0x42c` | `CHAN0_DIN[0..3]` | 128-bit input block for each 16-byte HDCP key chunk. |
| `+0x478` | `CHAN0_HDCP_MISC` | Cleared to `0` on secure HDCP setup. |

---

## 7. Bootloader (`fastboot.ub`) & Userspace (`vendor`/`system`) Complete Closure

- **Factory `fastboot.ub` (879,712 bytes)**: Full 32-bit MMIO literal census confirmed every hardware page touched (`SYSCTRL 0xf8000000`, `IR 0xf8001000`, `Timer0 0xf8002000`, `GPIO5 0xf8004000`, `8051 SRAM 0xf8400000`, `PERI_CTRL 0xf8a20000`, `IOShare 0xf8a21000`, `CRG 0xf8a22000`, `SP804 0xf8a29000`, `WDT0 0xf8a2c000`, `MDDRC/DMC/DDRPHY 0xf8a30000..0xf8a3c000`, `DDRT 0xf8a50000`, `SEC/CPU 0xf8a80000`, `ADVCA 0xf8a90000`, `OTP 0xf8ab0000`, `UART0 0xf8b00000`, `I2C 0xf8b10000/2000`, `GPIO0..8 0xf8b20000..8000`, `TDE 0xf8c10000`, `JPGD 0xf8c40000`, `VDP 0xf8cc0000`, `AIAO 0xf8cd0000`, `HDMI 0xf8ce0000..4000`, `eMMC 0xf9830000`, `USB2 PHY/EHCI/DWC2 0xf9865000..0xf9960000`, `FEMAC 0xf9c30000`) is 100% covered across open-source U-Boot, TF-A, Linux, and this reference archive.
- **Userspace `vendor` & `system` partitions**: Zero proprietary SoC microcodes beyond the in-tree BootROM DDR Auxcode (`boards/goke/gk6323v100c/firmware/ddr-auxcode-48k.bin`, `49,152` B / `48 KiB`) and HDMI HDCP 2.2 8051 microcode (`boards/goke/gk6323v100c/firmware/gk6323-hdcp22-mcu-8051.bin`, `17,668` B), plus standard companion Bluetooth/Wi-Fi radio firmware (`rtl_bt/rtl8761b_fw.bin` and `rtl_bt/rtl8761b_config.bin` for CM311-5's `RTL8761BTV` H5 controller). All 8 vendor `.ko` modules (`ehci-platform`, `ohci-platform`, `gk_sdio_detect`, `rtk_btusb`, `rtl8822cs`, `uwe5621_*`) are standard host USB/SDIO/radio modules.
