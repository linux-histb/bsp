# Skyworth E900V20D (`5800-2AMBG01`)

`BOARD=e900v20d-mbg01` · `5800-2AMBG01` · [GK6323V100C](../../goke/gk6323v100c/README.md) · [Board diagram](docs/board.svg) · [First-time migration](docs/migration.md)

![5800-2AMBG01 JU01 UART and USB layout](docs/board.svg)

## Hardware baseline

| Component | Verified hardware |
| --- | --- |
| Mainboard | Skyworth `5800-2AMBG01` (`2E08460A1` / `KB6160A`), physical power switch `SP01` |
| SoC | Goke `GK6323V100C` (quad Cortex-A55 @ 1.2 GHz, Mali-450 GPU, non-CA unlocked BootROM) |
| Memory | `2 GiB` 32-bit LPDDR4 (`Rayson RS512M32LO4`, `1792 MiB` exposed to Linux) |
| Storage | `8 GiB` (`7396 MiB`, `15,147,008` sectors) 1.8 V eMMC 5.1 (`SiliconGo SGM8000C-S27B8G`, MLC, `HS400 100 MHz`) |
| Network & Radio | Internal 100M Fast Ethernet PHY (`U&T H16A01` magnetics) + `Realtek RTL8761AT` H5 UART Bluetooth 5.1 (`ttyAMA1`, `GPIO4_2` enable; no Wi-Fi) |
| Media & I/O | HDMI 2.0 + CEC + S/PDIF audio, Tianlai stereo AV DAC, 2x USB 2.0 Type-A, NEC IR (`JU02`), 3x GPIO5 indicators (`power`, `ir`, `net`) |

## Storage and boot architecture (`emmc-sectors-v1`)

Unlike 5-partition conversions, `e900v20d-mbg01` preserves the complete 25-partition factory sector map (`layout.toml`) and leaves factory calibration and carrier identity partitions (`p2..p14`, `p16..p24`) read-only inside `protected_ranges`:

- `p1` (`fastboot`, `1 MiB` @ LBA `0`): Open-source `U-Boot 2026.10` (`gk6323v100c_e900v20d_defconfig`) built with `gk6323v100c-mbg01-lpddr4-2g.reg.txt` (primary header + multi-register slots `0` and `7`). `e900boot` checks both USB ports for `E900RSC.IMG`, then validates `p15` (`android-v1-16k`) and runs two-stage hardware mix-mode `HS400 100 MHz` calibration (`0xf9830118` edge detector + `SAP_DLL CMD21` sweep) before handing off to `0x12000000`.
- `p15` (`boot`, `15 MiB` active window inside `20 MiB` @ LBA `229376`): `E900DAY.IMG` (`android-v1-16k` outer header + standalone gzip bundle carrying open-source `TF-A BL31`, 6-key `8051` standby firmware, `Linux 6.18.68-e900v20d`, DTB, and `daily-init` root validation initramfs).
- `p17` (`macid`, `8 MiB` @ LBA `286720`, read-only): Native `skyworth-macid-v1` factory identity record (32-byte ASCII serial at byte `4` and 6-byte binary MAC at byte `132`), consumed directly by `histb-hwconfig` and RAM rescue `guard --mac` without modifying factory storage.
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

To synthesize a BootROM-ready `1 MiB` `out/e900v20d-mbg01/uboot-local/fastboot-open.img` outside Git, pass your local `p1` backup (or donor containing the verified 48 KiB DDR training `Auxcode`) via `UBOOT_DONOR=/path/to/p1.bin make BOARD=e900v20d-mbg01 uboot`.

For boards with `RTL8761AT` UART Bluetooth (`hci_ver=0x06`, `hci_rev=0x000a`, `lmp_subver=0x8761`), copy `rtl8761at_fw.bin` and `rtl8761at_config.bin` from your unit's factory `/vendor/etc/firmware/` backup into `/lib/firmware/rtl_bt/` when assembling the private root filesystem.
