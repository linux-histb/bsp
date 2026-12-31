# HiSTB board profiles

| BOARD | Verified hardware | SoC |
| --- | --- | --- |
| `cm311-5-mv033v02` | [China Mobile CM311-5 ZG (MV033V02)](cmcc/cm311-5-mv033v02/README.md) | [GK6323V100C](goke/gk6323v100c/README.md) |

Select `BOARD=<board>` to resolve `boards/<vendor>/<board>/`. `board.toml` selects the kernel and U-Boot defconfigs, DTB, module assertions, GPIO line names, remote control map, and optional runtime services. `layout.toml` defines the eMMC partition map and USB rescue filename. Files under `fragments/` define Kconfig contracts for release and rescue builds.

## Adding a profile

Choose a globally unique board ID. Put the profile in `boards/<vendor>/<id>/` and shared SoC data in `boards/<soc_vendor>/<soc>/soc.toml`. Start with `maturity = "experimental"` and `flash_enabled = false`. Run `make BOARD=<id> plan` to validate the new profile. Run `make BOARD=<board> prepare` for each verified board before `make BOARD=<id> check`. The check runs lint under the selected board's output lock and exercises all verified profiles on the host. The host tests use the selected source revisions and board patches. A missing required source fails the suite. CI uses the changed paths to select verified boards for builds. After source preparation and a release build, each board's `post_build_tests` list runs against the prepared sources and linked BL31, including the AIAO tests on GK6323 profiles. Promote a profile only after physical verification.

- The SoC supplies memory windows, the trampoline, DT vendor, hardware paths, clocks, driver bindings and DMA limits. The board selects links, active devices, LED wiring, wake keys and boot arguments. An empty `uboot_defconfig` keeps the stock bootloader. An empty `rc_map` expects `rc-empty` and allows a userspace map in the board overlay.
- Choose `kind = "emmc-5part"` for the legacy map or `kind = "emmc-sectors-v1"` for numbered entries with `start_lba` and `num_sectors`. The latter binds kernel, root, identity and optional environment roles explicitly. All LBAs count 512-byte sectors. The kernel write window and identity offset use bytes. The kernel tail is protected automatically.
- `outer_container` selects a standalone uImage or an Android v1 wrapper with 16 KiB pages. `allow_daily_initrd` requires an explicit `rdinit=/init` and adds a small root validation archive. Both daily paths require the selected root partition.
- Add optional source pins in `sources.lock`, then select them by name in `external_modules`. Pin overrides receive independent checkouts. Ordered component patches under `patches/` are applied only in the selected board's output tree.
- The flash policy covers the vendor, board ID, compatible list, SoC vendor and chip, and normalized layout including protected ranges. Copying a profile or changing a write boundary invalidates approval. Review the map and the matching hardware before granting authorization. Keep all per-unit device identifiers outside Git.

## Release and rescue verification

Compilation invalidates the previous completion record before changing
objects. A successful build publishes `pinned.json` only after the input
snapshots match. `make package` checks the source snapshot and SHA-256 of
the compiled outputs against that release record. `dist/provenance.json`
keeps the original compiler versions separate from packaging-time versions.
Keep unrelated files out of `dist/`. Packaging rejects extra files and
verification checks the exact board-specific file set and `SHA256SUMS`.

Run `make uboot` before `make release` so the release pin binds the default
bootloader. `make verify` checks the offline rescue, its board-specific
USB filename, the disk policy and the absence of keys and network services.
`make bundle` requires a release pin and verifies the default `uboot/`
if the board builds U-Boot. It never substitutes `uboot-local/`. Stock
profiles omit U-Boot files. The archive in `bundles/` uses the board ID
and first 12 BSP commit digits. It contains one `<board>/` directory with
its own `manifest.json`, `provenance.json` and `SHA256SUMS`. Keep private
identity and root filesystem images outside the public build directories.
When upgrading from an older artifact layout, move the old `dist/` aside
before building. `make clean` preserves published files.

The planner creates a private job directory (`0700`) with `0600` files.
It uses `debugfs` to verify an executable `/sbin/init` inside every rootfs
image, resolving symlinks within the image. For paired jobs it also checks
the root filesystem for a nonempty module index matching the kernel in the
job. Boards with a daily initramfs also require `/etc/histb-layout` to match
the resolved board layout. Both checks precede publication of the trigger.

## Boot and recovery contract

Run `make BOARD=<id> plan` to inspect `out/<id>/plan.json`. Each board has a build lock, objects, optional patch trees and independent `uboot/`, `dist/` and `bundles/` outputs. Shared component checkouts must match the selected commit and tree. Source overrides use separate checkouts. A board overlay takes precedence over the common root filesystem overlay.

| Profile setting | Effect |
| --- | --- |
| `kind = "emmc-5part"` | The verified layout keeps the bootloader, environment and identity on p1 through p3. The daily image occupies p4 and the root filesystem occupies p5. |
| `kind = "emmc-sectors-v1"` | List `[[partitions]]` in increasing LBA order with unique `index`, `name`, `start_lba` and `num_sectors`. Choose `disk_sectors` for exact capacity or `min_sectors` for a lower bound. Set distinct `kernel_partition`, `root_partition` and `identity_partition`. Sparse numbering requires native discovery. |
| `kernel_window_bytes`, `protected_ranges` | Limit the write from the start of the kernel partition. The unused tail stays protected. Explicit protected ranges use disk-relative 512-byte sectors. The guard and host tools use the same normalized map. |
| `daily_file`, `usb_file` | Choose distinct image names, avoiding reserved artifacts and job files case-insensitively. The host emits `rescue.img`. Only the FAT32 copy uses the uppercase 8.3 `usb_file` name. |
| `env_format`, `identity_offset` | The build emits one USB-first `bootargs.img` unless the format is `none`. Choose `none`, `uboot-single` or `uboot-redundant`. Declare the environment partition and record size when used. The identity offset counts bytes from the start of its partition. |
| `outer_container` | `uimage` uses the standalone image directly. `android-v1-16k` puts the inner uImage at byte 16384 and stages the header one page below `inner_load`. The complete wrapper must fit the kernel window. |
| `allow_daily_initrd` | Defaults to false. Enabling it requires `rdinit=/init` alongside the selected root device. The inner bundle carries a minimal archive that checks geometry, label and installed layout before switching root. Rescue always uses an initramfs. |

### Standby and DDR inputs

- Each board must supply one to eight distinct 32-bit receiver words in `pmoc_wake_keys`. The build passes them as `HISTB_PMOC_KEYS`. An omitted or empty list fails plan validation. The default `pmoc_ir_protocol = "nec"` requires complementary command bytes. The `tc9012`, `nec-2-header` and `sony-12` presets compare the full `IR_DATAL` word on receive without the NEC complement check. `pmoc_led_mode = "retain"` sends `HISTB_PMOC_LED_MODE=0` and leaves GPIO alone.
- GPIO mode sends `HISTB_PMOC_LED_MODE=1`. GK6323 accepts only `HISTB_PMOC_LED_BANK=5`. The power and status bits form `HISTB_PMOC_LED_MASK`. `HISTB_PMOC_LED_STANDBY` selects status and `HISTB_PMOC_LED_WAKE` selects power. The build refreshes TF-A objects when these inputs change.
- `soc.toml` declares the bundled SoC microcode files (`ddr-auxcode-48k.bin` and `gk6323-hdcp22-mcu-8051.bin`, shipped directly in Git under `boards/goke/gk6323v100c/firmware/`) and verifies their byte lengths and SHA-256 digests. `make BOARD=<board> uboot` builds both `u-boot.bin` and BootROM-ready `bootloader.img` out of the box from the bundled `Auxcode`; setting `UBOOT_DONOR` optionally overrides that input with a local `p1` carrier or raw training slice matching the SoC length and digest. `uboot_main_reg` selects `--main-reg` and `uboot_reg_slots` supplies unique `N=filename` entries via repeated `--slot`. An empty list requests `--no-multireg`. Paths are relative to the packer. Keep per-unit identity (`MAC`, `SERIAL`, `hwconfig.img`), SSH keys, full factory eMMC backups, and personalized images outside Git.

The synthetic profiles in [the isolation tests](../tests/test_multi_board_isolation.py) demonstrate both layouts. Their numbers are test data and must never be used to partition hardware.
