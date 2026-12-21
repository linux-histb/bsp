# Skyworth E900V20D (`5800-2AMBG01`)

`BOARD=e900v20d-mbg01` · `5800-2AMBG01` · [GK6323V100C](../../goke/gk6323v100c/README.md) · [Board diagram](docs/board.svg) · [First-time migration](docs/migration.md)

![5800-2AMBG01 JU01 UART and USB layout](docs/board.svg)

Verified hardware uses `2 GiB` single-channel 32-bit LPDDR4 (`1792 MiB` exposed to Linux), `8 GB` (`7396 MiB`) MLC eMMC 5.1, `100 Mb/s` Ethernet, and `Realtek RTL8761AT` Bluetooth 4.1 on `UART2`. WLAN and `SDIO1` are unpopulated and disabled. Verify both the `5800-2AMBG01` PCB marking and non-CA BootROM status before deploying boot images.

## Hardware baseline

| Subsystem | Verified configuration |
| --- | --- |
| Mainboard | Skyworth `5800-2AMBG01` (`2E08460A1` / `KB6160A`), physical rear power switch `SP01`, staggered 4-pad `JU01` `3.3 V` UART (`115200 8N1`) |
| Boot | `U-Boot 2026.10` (`gk6323v100c_e900v20d_defconfig`, PIE entry at `0x00c10000` eMMC and `0x01010000` UART), `TF-A BL31`, 6-key `8051` PMOC, `Linux 6.18.68-e900v20d` |
| Memory & `.reg` strap | `2 GiB` LPDDR4 (`Rayson RS512M32LO4`); factory `p1` carries a primary `.reg` at `0x04b0` plus five multi-register slots (`0, 1, 4, 6, 7`) at `0x5ea00`, and `MBG01` hardware strap selects slot `7` (`0x6ca00`, `gk6323v100crbb_gk6323v100c_LPDDR4-2133_4GB_32bitx1_2layers.reg`) |
| Power rails | `IOShare 0xf8a210f8 = 0x174` (mode 4, not `0x173` `PMC_PWM0`), keeping fixed BootROM CPU/GPU supply rails (`regulator@f8a2301c` disabled) |
| Storage | `SiliconGo SGM8000C-S27B8G` (`15,147,008` sectors = `7396 MiB`), 8-bit `1.8 V HS400` at `100 MHz` (~`126 MB/s` sequential read) with automatic fallback to `50 MHz` high-speed SDR |
| Controls | Active-high `GPIO5_0` (`power`), `GPIO5_1` (`ir`), and `GPIO5_4` (`net`) indicator LEDs (verified from stock `sky-power` `GPIO5_DIR |= 0x13`), active-high Bluetooth enable `GPIO4_2`, and no hardware audio mute GPIO (`persist.gkaudio.hardware.mute=false`) |
| Network & Radio | Internal `100 Mb/s` Fast Ethernet PHY (`MII` addr `2`, `U&T H16A01` magnetics) + `Realtek RTL8761AT` H5 UART Bluetooth 4.1 on `UART2` (`ttyAMA1`, `2 Mbaud` with hardware flow control; ROM `hci_ver=0x06`, `hci_rev=0x000a`, `lmp_subver=0x8761`) |
| Infrared | `rc-e900v20d` NEC keymap ([216 distinct scan codes](ir/README.md)); `8051` standby firmware retains LED state and wakes via cold reset on six power codes |
| Audio & Media | Concurrent ALSA playback across HDMI (`PCM 0`, internal S/PDIF IEC 61937) and Tianlai V730 stereo analog DAC (`PCM 1`); Mali-450 [headless Mesa Lima](../../../rootfs/mesa/README.md), V4L2 TDE (`gk-tde`), HDMI 2.0 + interrupt-driven CEC (`GICv3` ID `179`), and HiVXE-2.0 `VDEC / VPSS / VENC / JPGD / PNG` (`384 MiB` reusable CMA below `1 GiB`) |
| Runtime | `384 MiB` LZ4 zram, 37-bit SoC hardware ID, USB2 manual role switch + DWC2 gadget UDC (both Type-A ports wire `5 V` VBUS directly; isolate VBUS before device-mode tests), hardware RNG `f8005200.rng`, and Multicipher DMA (`AES` & `SHA`) |

## Storage and boot architecture (`emmc-sectors-v1`)

Unlike 5-partition conversions, `e900v20d-mbg01` preserves the complete 25-partition factory sector map (`layout.toml`) and keeps factory calibration and carrier identity partitions (`p2..p14`, `p16..p24`, `boot0`, `boot1`) read-only inside `protected_ranges`:

- `p1` (`fastboot`, `1 MiB` @ LBA `0`): Open-source `U-Boot 2026.10` built with `gk6323v100c-mbg01-lpddr4-2g.reg.txt` (primary header + multi-register slots `0` and `7`). `e900boot` checks both USB ports for `E900RSC.IMG`, then validates `p15` (`android-v1-16k`) and runs two-stage hardware mix-mode `HS400 100 MHz` calibration (`0xf9830118` edge detector + `SAP_DLL CMD21` sweep) before handing off to `0x12000000`.
- `p15` (`boot`, `15 MiB` active window inside `20 MiB` @ LBA `229376`): `E900DAY.IMG` (`android-v1-16k` outer header + standalone gzip bundle carrying open-source `TF-A BL31`, 6-key `8051` standby firmware, `Linux 6.18.68-e900v20d`, DTB, and `daily-init` root validation initramfs).
- `p17` (`macid`, `8 MiB` @ LBA `286720`, read-only): Native `skyworth-macid-v1` factory identity record (`magic_u32=0x000022ea`, 32-byte ASCII serial at byte `4`, and 6-byte binary MAC at byte `132`), consumed directly by `histb-hwconfig` and RAM rescue `guard --mac` without modifying factory storage.
- `p25` (`userdata`, `4002 MiB` @ LBA `6950912`): Writable `ext4` Debian 13 (`trixie`) root filesystem labeled `E900_ROOT`.

## Build and verification

```sh
export BOARD=e900v20d-mbg01
export HISTB_DEV_PUB="$HOME/.ssh/id_ed25519.pub"
make prepare
make check
make uboot
make release
make verify
make diagnostic && make verify-diagnostic
```

To synthesize a BootROM-ready `1 MiB` `out/e900v20d-mbg01/uboot-local/fastboot-open.img` outside Git, pass your local `p1` backup (or donor containing the verified `48 KiB` DDR training `Auxcode`) via `UBOOT_DONOR=/path/to/p1.bin make BOARD=e900v20d-mbg01 uboot`.

For boards fitted with `RTL8761AT` UART Bluetooth, stage `rtl8761at_fw.bin` and the H5 `rtl8761at_config.bin` (`2 Mbaud` with hardware flow control) from your unit's factory `/vendor/etc/firmware/` backup into `/lib/firmware/rtl_bt/` when assembling the private root filesystem; see [Debian root filesystem](../../../rootfs/README.md) and `scripts/cec_verify_tool.py` for runtime peripheral verification.
