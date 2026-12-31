# HiSTB RAM rescue and updates

[Board profiles](../boards/README.md) · [Debian root filesystem](../rootfs/README.md)

The examples below describe the verified five-partition board. Other profiles derive identity, kernel and root ranges from the [normalized layout](../boards/README.md). Both the host and RAM guard require a matching write policy. Always use the host planner from the same checkout as the rescue image. Regenerate old jobs, including the checksummed release list required for rootfs-only updates.

RAM rescue boots entirely in memory from a FAT32 MBR USB drive and never modifies bootloader, environment, or identity partitions (`p1`–`p3` on five-partition profiles). Automated updates require the board's declared Linux layout on eMMC and only write the declared kernel and root partitions (`p4` and `p5` on the verified five-partition profile, bounded by `kernel_window_bytes` and `protected_ranges` on `emmc-sectors-v1`). First-time migration from a factory Android partition table is outside the scope of automated rescue; follow the board's manual migration guide (such as [CM311-5 ZG first-time migration](../boards/cmcc/cm311-5-mv033v02/docs/migration.md)).

## Prepare the identity image

Extract the board's factory MAC address and serial number from a verified full eMMC backup into a private copy of the board's `device.example.conf` outside Git. Generate and verify a 1 MiB `HISTB-HWCONFIG-v1` image offline:

```sh
export BOARD=cm311-5-mv033v02
umask 077
conf="$HOME/private/device.conf"
hwcfg="$HOME/private/hwconfig.img"
python3 scripts/hwconfig_tool.py "$conf" --output "$hwcfg"
python3 scripts/hwconfig_tool.py "$conf" --compare "$hwcfg"
```

On CM311-5, sector 0 has a `HISTB-HWCONFIG-v1` text header, `mac=` and
`serial=` lines, a six-byte binary MAC at offset `160` and a 32-byte serial
at `168`. Daily Debian accepts a valid binary MAC without checking the header
or warning about a text mismatch. Only an invalid binary MAC triggers a
fallback to the text fields. An invalid serial becomes `unknown`. The RAM
guard requires the exact header and matching text and binary records.

A quiet Debian boot cannot establish that `p3` will arm the guard. Compare
a private readback of the installed `p3` with the device profile using
`python3 scripts/hwconfig_tool.py "$conf" --compare "$HOME/private/p3-readback.img"`.
On boot, `guard --mac` checks the installed identity without displaying it.
A missing or inconsistent record disables flashing.

## Boot offline from USB

```sh
export BOARD=cm311-5-mv033v02
make uboot
make release && make verify && make bundle
```

1. Copy `out/$BOARD/dist/rescue.img` to the root of the first primary FAT32 partition of a dedicated MBR USB drive as `CM311RSC.IMG`. This name comes from `layout.toml` and is stored in `/etc/rescue-file`. For a RAM boot alone, omit both triggers.
2. U-Boot tries USB by default. A saved environment overrides this command. On CM311-5 the supplied `dist/bootargs.img` for `p2` stages three `0x540000` chunks through low memory for stock bootloader compatibility and falls back to the eMMC daily kernel. An older eMMC-only environment skips USB. If U-Boot fails, use [J307 UART](../boards/cmcc/cm311-5-mv033v02/docs/migration.md#1-connect-the-uart-serial-console) and BootROM to load `uboot/bootloader.img` in RAM.
3. Init waits up to 15 seconds for storage. A write-disabled profile locks the whole disk and all partitions read-only. An approved profile protects both boot areas and every partition except the kernel and root targets. Only a valid identity can start the job, once per boot. No network service, SSH key or per-unit profile is included. Follow the LEDs and UART console.

## Run a guarded kernel / rootfs update

Stage an update directory on the host from verified `make release` outputs:

```sh
python3 scripts/flash_plan.py "$HOME/private/update-001" --id update-001 \
  --kernel "out/$BOARD/dist/kernel.img" --rootfs "$HOME/private/rootfs.img"
```

- Copy the generated job files together with `rescue.img` renamed to `CM311RSC.IMG` onto the FAT32 USB root. Without a trigger file on a single unambiguous USB volume, rescue stays idle and performs zero writes.
- By default `flash_plan.py` writes `FLASH_PLAN`, which loads and hashes all payloads in RAM, flashes red/green LEDs rapidly, and waits 5 seconds for two distinct NEC remote button presses at least 150 ms apart before writing. Passing `--force-file` generates `FORCE_FLASH` instead for unattended power-on flashing. The two trigger files are mutually exclusive.
- The host planner opens the **candidate kernel DTB** and checks its compatible list, chosen board ID and boot arguments. The RAM guard checks the first compatible string of the **running rescue DTB**, write-policy digest, identity records, 512-byte sectors, minimum eMMC user area and exact partition geometry. For a staged kernel it checks the uImage header, CRCs, daily name and zero padding. It does not parse the candidate DTB.
- A kernel-only update mounts the installed root temporarily with `ro,noload` to check for a nonempty `/usr/lib/modules/<release>/modules.dep`, then unmounts it before consuming the trigger.
- Rootfs updates overwrite existing user data. The host checks for a 4 KiB-aligned ext4 image within the board's size limit, the declared `root_label` and an executable `/sbin/init`. For paired jobs it verifies a nonempty module index for the staged kernel. For rootfs-only jobs the planner lists indexed releases in `ROOTFS_KRELS` in `job.env`, covered by `SHA256SUMS` and `FLASH_MANIFEST`. The guard validates the retained daily uImage header and requires an exact release match before writing. If the header is unreadable or incompatible, stage a paired `--kernel` and `--rootfs` update.
- Rescue renames the trigger to `INPROGRESS_<id>` and flushes FAT metadata before writing (rootfs first, then kernel). It verifies every byte and the SHA-256 digest by direct readback, then publishes `FLASHED_OK_<id>` and lights a solid green LED.

## Recover after power loss

If `INPROGRESS_<id>` remains, keep the marker and original USB drive
intact. Preserve the trusted host copies of `FLASH_MANIFEST` and `SHA256SUMS`.
Do not rearm the job or boot the installed root. Save any persistent USB
`FLASH_ERROR.LOG` and previously captured UART output. Each boot creates a
fresh `/run` in RAM.

Use a trusted offline maintenance environment with eMMC unmounted.
Check the manifest and
checksum list against the trusted job. For each declared target, hash
exactly the written span from the start of its eMMC partition and compare
against the corresponding image digest in `SHA256SUMS`. On CM311-5 this
means `rootfs_bytes` for `p5` and the entire padded 16 MiB for `p4`.
Check that every read returns the requested length. Use the readback results and the verified offline
backup to decide which targets need recovery before staging a new job.
