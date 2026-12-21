# HiSTB board profiles

| BOARD | Verified hardware | SoC |
| --- | --- | --- |
| `cm311-5-mv033v02` | [China Mobile CM311-5 ZG (MV033V02)](cmcc/cm311-5-mv033v02/README.md) | [GK6323V100C](goke/gk6323v100c/README.md) |
| `e900v20d-mbg01` | [Skyworth E900V20D (5800-2AMBG01)](skyworth/e900v20d-mbg01/README.md) | [GK6323V100C](goke/gk6323v100c/README.md) |

Select `BOARD=<board>` to resolve `boards/<vendor>/<board>/`. `board.toml` selects the kernel and U-Boot defconfigs, DTB, module assertions, GPIO line names, remote control map, and optional runtime services. `layout.toml` defines the eMMC partition map and USB rescue filename. Files under `fragments/` define Kconfig contracts for release and rescue builds.

## Adding a profile

Choose a globally unique board ID. Put the profile in `boards/<vendor>/<id>/` and shared SoC data in `boards/<soc_vendor>/<soc>/soc.toml`. Start with `maturity = "experimental"` and `flash_enabled = false`. Run `make BOARD=<id> plan` and `make check`. CI resolves every profile and builds the boards marked `verified`. Promote a profile only after physical verification.

- The SoC supplies memory windows, the trampoline, DT vendor, hardware paths, clocks, driver bindings and DMA limits. The board selects links, active devices, LED wiring, wake keys and boot arguments. An empty `uboot_defconfig` keeps the stock bootloader. An empty `rc_map` expects `rc-empty` and allows a userspace map in the board overlay.
- Choose `kind = "emmc-5part"` for the legacy map or `kind = "emmc-sectors-v1"` for numbered entries with `start_lba` and `num_sectors`. The latter binds kernel, root, identity and optional environment roles explicitly. All LBAs count 512-byte sectors. The kernel write window and identity offset use bytes. The kernel tail is protected automatically.
- `outer_container` selects a standalone uImage or an Android v1 wrapper with 16 KiB pages. `allow_daily_initrd` requires an explicit `rdinit=/init` and adds a small root validation archive. Both daily paths require the selected root partition.
- Add optional source pins in `sources.lock`, then select them by name in `external_modules`. Pin overrides receive independent checkouts. Ordered component patches under `patches/` are applied only in the selected board's output tree.
- The flash policy covers the vendor, board ID, compatible list, SoC vendor and chip, and normalized layout including protected ranges. Copying a profile or changing a write boundary invalidates approval. Review the map and the matching hardware before granting authorization. Keep all per-unit device identifiers outside Git.

## Boot and recovery contract

Run `make BOARD=<id> plan` to inspect `out/<id>/plan.json`. Each board has a build lock, objects, optional patch trees and a separate `diagnostic/` directory. Shared component checkouts must match the selected commit and tree. Source overrides use separate checkouts. A board overlay takes precedence over the common root filesystem overlay.

| Profile setting | Effect |
| --- | --- |
| `kind = "emmc-5part"` | The verified layout keeps the bootloader, environment and identity on p1 through p3. The daily image occupies p4 and the root filesystem occupies p5. |
| `kind = "emmc-sectors-v1"` | List `[[partitions]]` in increasing LBA order with unique `index`, `name`, `start_lba` and `num_sectors`. Choose `disk_sectors` for exact capacity or `min_sectors` for a lower bound. Set distinct `kernel_partition`, `root_partition` and `identity_partition`. Sparse numbering requires native discovery. |
| `kernel_window_bytes`, `protected_ranges` | Limit the write from the start of the kernel partition. The unused tail stays protected. Explicit protected ranges use disk-relative 512-byte sectors. The guard and host tools use the same normalized map. |
| `env_format`, `identity_offset` | Choose `none`, `uboot-single` or `uboot-redundant`. Declare the environment partition and record size when used. The identity offset counts bytes from the start of its partition. |
| `outer_container` | `uimage` uses the standalone image directly. `android-v1-16k` puts the inner uImage at byte 16384 and stages the header one page below `inner_load`. The complete wrapper must fit the kernel window. |
| `allow_daily_initrd` | Defaults to false. Enabling it requires `rdinit=/init` alongside the selected root device. The inner bundle carries a minimal archive that checks geometry, label and installed layout before switching root. Rescue always uses an initramfs. |

### Standby and DDR inputs

- `pmoc_wake_keys` becomes `HISTB_PMOC_KEYS` when nonempty. GK6323 accepts one to eight unique NEC words with complementary command bytes. `pmoc_led_mode = "retain"` sends `HISTB_PMOC_LED_MODE=0` and leaves GPIO alone.
- GPIO mode sends `HISTB_PMOC_LED_MODE=1`. GK6323 accepts only `HISTB_PMOC_LED_BANK=5`. The power and status bits form `HISTB_PMOC_LED_MASK`. `HISTB_PMOC_LED_STANDBY` selects status and `HISTB_PMOC_LED_WAKE` selects power. The build refreshes TF-A objects when these inputs change.
- For a local `UBOOT_DONOR`, the packer checks the p1 length and the SoC's training slice digest. `uboot_main_reg` selects `--main-reg` and `uboot_reg_slots` supplies unique `N=filename` entries via repeated `--slot`. An empty list requests `--no-multireg`. Paths are relative to the packer. Keep the donor and resulting boot image private.

The synthetic profiles in [the isolation tests](../tests/test_multi_board_isolation.py) demonstrate both layouts. Their numbers are test data and must never be used to partition hardware.
