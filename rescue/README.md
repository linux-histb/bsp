# HiSTB RAM rescue and updates

[Board profiles](../boards/README.md) · [Debian root filesystem](../rootfs/README.md)

The examples below describe the verified five-partition board. Other profiles derive identity, kernel, root and read-only diagnostic ranges from the [normalized layout](../boards/README.md). Both the host and RAM guard require a matching write policy. Rebuild old jobs with the matching host tools because the manifest now includes the policy digest.

RAM rescue boots entirely in memory from a FAT32 MBR USB drive and never modifies bootloader, environment, or identity partitions (`p1`–`p3` on five-partition profiles). Automated updates require the board's declared Linux layout on eMMC and only write the declared kernel and root partitions (`p4` and `p5` on the verified five-partition profile, bounded by `kernel_window_bytes` and `protected_ranges` on `emmc-sectors-v1`). First-time migration from a factory Android partition table is outside the scope of automated rescue; follow the board's manual migration guide (such as [CM311-5 ZG first-time migration](../boards/cmcc/cm311-5-mv033v02/docs/migration.md)).

## Prepare the identity image

Extract the board's factory MAC address and serial number from a verified full eMMC backup into a private copy of the board's `device.example.conf` outside Git. Generate and verify a 1 MiB `HISTB-HWCONFIG-v1` image offline:

```sh
export BOARD='<board>'
umask 077
conf="$HOME/private/device.conf"
hwcfg="$HOME/private/hwconfig.img"
python3 scripts/hwconfig_tool.py "$conf" --output "$hwcfg"
python3 scripts/hwconfig_tool.py "$conf" --compare "$hwcfg"
```

`HISTB-HWCONFIG-v1` stores human-readable `mac=` and `serial=` fields at the start of sector 0 alongside binary records at byte offsets `160` (6-byte MAC) and `168` (32-byte serial). Daily Debian reads legacy headers with a warning, whereas guarded rescue flashing requires an exact `HISTB-HWCONFIG-v1` header and matching dual records.

## Run read-only diagnostics

1. Build `make BOARD=<board> diagnostic` and `make BOARD=<board> verify-diagnostic`. Copy the rescue image from `out/$BOARD/diagnostic/dist/` (named by `usb_file` in the board's `layout.toml`) to the root of the first FAT32 primary partition on a dedicated MBR USB drive.
2. Open-source U-Boot loads the USB rescue image directly via `fatload`; an active U-Boot environment takes precedence. On five-partition boards, `bootargs-emmc.img` boots eMMC only, while `bootargs-usb-rescue.img` stages three `0x540000` low-memory chunks (up to `15.75 MiB`) for compatibility with non-relocated vendor bootloaders. If USB loading fails, U-Boot falls back to the board's daily kernel and root partition.
3. The diagnostic image omits the flash job and verifies read-only block flags on `mmcblk0` and every partition declared in `/etc/histb-parts` before starting network services. Verify the ephemeral host key fingerprint on the serial console, connect via Dropbear on port `2222` using the build-time private key, and run `histb-diag storage` (and `histb-diag trng` on boards with `has_trng = true`):

```sh
ssh -i ~/.ssh/id_ed25519 -p 2222 -o UserKnownHostsFile=./rescue_known_hosts root@<box-ip>
```

## Run a guarded kernel / rootfs update

Stage an update directory on the host from verified `make release` outputs:

```sh
python3 scripts/flash_plan.py ./new-job --id update-001 \
  --kernel "out/$BOARD/dist/kernel.img" --rootfs "$HOME/private/rootfs.img"
```

- Copy the generated job files together with the normal `out/$BOARD/dist/` rescue image onto the FAT32 USB root. Without a trigger file on a single unambiguous USB volume, rescue stays idle and performs zero writes.
- By default `flash_plan.py` writes `FLASH_PLAN`, which loads and hashes all payloads in RAM, flashes red/green LEDs rapidly, and waits 5 seconds for two distinct NEC remote button presses at least 150 ms apart before writing. Passing `--force-file` generates `FORCE_FLASH` instead for unattended power-on flashing. The two trigger files are mutually exclusive.
- Before writing, the guard verifies the declared minimum eMMC user area (512-byte logical sectors, any eMMC vendor), exact partition offsets and sizes from `layout.toml`, board DTB compatible strings, uImage CRCs, write-policy digest, and identity records.
- For kernel-only updates, rescue temporarily mounts the declared root partition with `ro,noload` to confirm `/usr/lib/modules/<release>/modules.dep` exists and unmounts cleanly before consuming the trigger. Rootfs updates overwrite existing user data and require a 4 KiB-aligned ext4 image matching the board's `root_label` within `layout.toml` bounds.
- Rescue renames the trigger to `INPROGRESS_<id>` and flushes FAT metadata before writing (rootfs first, then kernel), verifies full direct-I/O readback SHA-256 digests, and marks `FLASHED_OK_<id>` with a solid green LED on completion. Power loss during flashing is not atomic; if `INPROGRESS_<id>` remains, inspect `/run/flash.log` from read-only diagnostic mode rather than blindly re-running.
