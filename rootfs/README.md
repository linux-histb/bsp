# Debian root filesystem for HiSTB

[Board profiles](../boards/README.md) · [RAM rescue](../rescue/README.md) · [Headless Mesa Lima](mesa/README.md)

## Stage Debian 13

Run from `rootfs/` on an arm64 host or an Ubuntu 24.04 x86-64 host with registered arm64 `binfmt` support. Install `mmdebstrap`, `debian-archive-keyring`, `e2fsprogs`, `zstd`, `openssh-client`, and Python 3.12. Point `SNAPSHOT` to an authenticated, dated Debian `trixie` mirror and combine the package lists needed by the target board:

```sh
export BOARD='<board>'
export WORK="$HOME/private/histb-root"
export KEYS="$HOME/.ssh/id_ed25519.pub"
install -d -m 0700 "$WORK"
export ROOT="$WORK/stage"
: "${SNAPSHOT:?set an authenticated dated Debian mirror}"
packages=$(cat packages/base.list packages/bluetooth.list packages/peripherals.list | paste -sd, -)
sudo mmdebstrap --variant=minbase --architectures=arm64 --include="$packages" \
  --aptopt='APT::Install-Recommends "false"' \
  --customize-hook='chroot "$1" sh -ec "rm -f /etc/ssh/ssh_host_*_key /etc/ssh/ssh_host_*_key.pub"' \
  trixie "$ROOT" "$SNAPSHOT"
```

## Assemble the root partition

Stage any optional firmware into `$ROOT` after building `make BOARD=$BOARD release`, then run `assemble_p5.py` as `root` to preserve numeric ownership:

```sh
sudo env BOARD="$BOARD" SOURCE_DATE_EPOCH=1700000000 \
  python3 assemble_p5.py --rootfs "$ROOT" \
  --modules "../out/$BOARD/dist/modules.tar.zst" \
  --authorized-keys "$KEYS" --output "$WORK/rootfs.img"
```

`--rootfs` accepts either a staged directory or a trusted tarball. The assembler validates `modules.tar.zst`, installs `/usr/lib/modules/<release>`, applies the shared `overlay/` and then `boards/<vendor>/<board>/overlay/` when present, clears `/etc/machine-id`, refuses preinstalled SSH host private keys, and creates a 4 KiB-block ext4 image labelled with the selected `root_label` (default `1024 MiB`, configurable via `--size-mib` from `32` to `1024`). On first boot, `x-systemd.growfs` expands the filesystem to fill the selected root partition. Pass `--uuid` with `SOURCE_DATE_EPOCH` when deterministic filesystem metadata is required for testing.

## Networking and login

`histb-hwconfig.service` compares the first DT compatible and partition start with `/etc/histb-layout` before networking. It reads the configured identity record and uses the binary MAC and serial at the offsets declared by the board's identity format (`160`/`168` on `HISTB-HWCONFIG-v1`, or `132`/`4` on native `skyworth-macid-v1`). The dual-record format permits a text fallback for daily use. Missing or invalid data logs a warning and leaves the existing address in place. Debian `ifupdown` configures `lo` and DHCP on `eth0` or `end0`.

`--authorized-keys` is optional; omit it to preserve the staged root's login policy. When the Ed25519 host key is absent on first boot, `histb-ssh-hostkeys.service` runs `ssh-keygen -A` before `sshd` starts.

## Runtime services and peripherals

- Compressed RAM swap (`histb-zram.service`, LZ4 on `zram0`, sized by `zram_size` in `board.toml` or scaled to 25% of RAM) is enabled automatically when `zram = true`.
- Audio uses standard Debian `alsa-utils`; board-specific overlays (such as `/etc/asound.conf`) map the board's ALSA PCM outputs, and mixer levels persist with `alsactl store 0`.
- Matching kernel modules autoload `rc-core` keymaps, HDMI CEC (`/dev/cec0`), DRM render nodes (`/dev/dri/renderD128`), and hardware RNG (`/sys/class/misc/hw_random/rng_current`). Grant local accounts only the required `video`, `render`, or `audio` groups.
- Build and install the optional [headless Mesa Lima runtime](mesa/README.md) for GBM/EGL/GLES2 rendering without X11, Wayland, or LLVM.

## UART Bluetooth and Object Push

For boards with Realtek RTL8761B UART Bluetooth, extract the two firmware files listed in `packages/rtl8761b.sha256` from authenticated Debian `trixie` `firmware-realtek=20250410-2` (`non-free-firmware`) into `$ROOT`, then derive the hardware-flow-control-free H5 configuration:

```sh
sudo python3 prepare_bluetooth.py "$ROOT"
```

For boards fitted with `RTL8761AT` silicon (such as `e900v20d-mbg01`, `lmp_subver=0x8761`, `hci_rev=0x000a`), stage `rtl8761at_fw.bin` and the board's H5 `rtl8761at_config.bin` (`2 Mbaud` with hardware flow control) from a verified factory `/vendor/etc/firmware/` backup into `$ROOT/lib/firmware/rtl_bt/`.

To build the optional headless Object Push package without desktop dependencies, supply the authenticated Debian BlueZ `5.82` original source tarball together with arm64 GLib, D-Bus, and systemd development headers:

```sh
bash opp/build.sh bluez_5.82.orig.tar.gz bluez-obexd-histb.deb
```

Copy `bluez-obexd-histb.deb` and `opp/histb_push.py` to the target and enable `histb-opp.service`:

```sh
apt-get install --no-install-recommends ./bluez-obexd-histb.deb
systemd-sysusers histb-opp.conf
systemd-tmpfiles --create histb-opp.conf
systemctl daemon-reload
systemctl enable --now histb-opp.service
install -Dm755 histb_push.py /usr/local/bin/histb-push
```

`histb-opp.service` runs unprivileged on a private session bus, accepts `PUT` transfers only from paired and trusted peers into `/var/lib/bluetooth/inbox` (`0700`, files `0600`), and denies reads or overwrites. Send files from the board with `histb-push <file>`.
