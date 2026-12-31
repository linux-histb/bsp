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

Stage any optional peripheral firmware (such as Realtek UART Bluetooth below) into `$ROOT` after building `make BOARD=$BOARD release`, then run `assemble_p5.py` as `root` to preserve numeric ownership:

```sh
sudo env BOARD="$BOARD" SOURCE_DATE_EPOCH=1700000000 \
  python3 assemble_p5.py --rootfs "$ROOT" \
  --modules "../out/$BOARD/dist/modules.tar.zst" \
  --authorized-keys "$KEYS" --output "$HOME/private/rootfs.img"
```

The image belongs to root and has mode `0600`. As the invoking user,
take ownership of the image, return from `rootfs/` to the BSP root and
confirm that you can read it before running `scripts/flash_plan.py`.

```sh
sudo chown "$(id -u):$(id -g)" "$HOME/private/rootfs.img" &&
  chmod 0600 "$HOME/private/rootfs.img" &&
  cd .. && test -r "$HOME/private/rootfs.img"
```

Stop if any step fails. The assembler checks that `/sbin/init` resolves
to an executable regular file in the staged tree and in the ext4 image.

`--rootfs` accepts either a staged directory or a trusted tarball. Archive extraction skips the root `/dev` entries and preserves package paths such as `/usr/lib/aarch64-linux-gnu/dhcpcd/dev/udev.so`. The assembler validates `modules.tar.zst`, installs `/usr/lib/modules/<release>`, installs static SoC firmware shipped directly in Git under `boards/goke/gk6323v100c/firmware/` and verified against `soc.toml` (`gk6323-hdcp22-mcu-8051.bin` into `/usr/lib/firmware/goke/gk6323-hdcp22-mcu-8051.bin` on GK6323 boards, alongside U-Boot's `ddr-auxcode-48k.bin`), applies the shared `overlay/` and then `boards/<vendor>/<board>/overlay/` when present, clears `/etc/machine-id`, refuses preinstalled SSH host private keys, and creates a 4 KiB-block ext4 image labelled with the selected `root_label` (default `1024 MiB`, configurable via `--size-mib` from `32` to `1024`). Per-unit identity (`MAC`, `SERIAL`, `hwconfig.img`), SSH keys, full factory backups, and personalized `rootfs.img` outputs stay outside Git. On first boot, `x-systemd.growfs` expands the filesystem to fill the selected root partition. Pass `--uuid` with `SOURCE_DATE_EPOCH` when deterministic filesystem metadata is required for testing.

## Networking and login

`histb-hwconfig.service` compares the first DT compatible and partition start with `/etc/histb-layout` before networking. It reads the configured `HISTB-HWCONFIG-v1` identity record and uses the binary MAC at offset `160` and serial at offset `168`. On CM311-5 the daily helper silently uses a valid binary MAC without validating the text header. Only an invalid binary MAC triggers fallback to the text MAC and serial. An invalid serial is recorded as `unknown`. If neither address is valid, the helper warns and retains the current address.

A quiet Debian boot does not prove that `p3` can authorize an update. The RAM guard requires the exact `HISTB-HWCONFIG-v1` header and agreement between the text and binary records. [Verify the installed identity independently](../rescue/README.md#prepare-the-identity-image) before relying on guarded updates.

Debian `ifupdown` configures `lo` and DHCP on `eth0` or `end0`.

Omitting `--authorized-keys` preserves any existing `/root/.ssh/authorized_keys` in the staged root. The assembler always enables `ssh.service` and installs the common overlay's `/etc/ssh/sshd_config.d/05-histb.conf`. This policy enables public-key authentication and disables password and keyboard-interactive authentication, including root password login. For headless access, provision and verify a working public key before cutover.

When the Ed25519 host key is absent on first boot, `histb-ssh-hostkeys.service` runs `ssh-keygen -A` before `sshd` starts.

## Runtime services and peripherals

- Compressed RAM swap (`histb-zram.service`, LZ4 on `zram0`, sized by `zram_size` in `board.toml` or scaled to 25% of RAM) is enabled automatically when `zram = true`.
- Audio uses standard Debian `alsa-utils`; board-specific overlays (such as `/etc/asound.conf`) map the board's ALSA PCM outputs, and mixer levels persist with `alsactl store 0`.
- Matching kernel modules autoload `rc-core` keymaps, HDMI CEC (`/dev/cec0`), DRM render nodes (`/dev/dri/renderD128`), and hardware RNG (`/sys/class/misc/hw_random/rng_current`). Grant local accounts only the required `video`, `render`, or `audio` groups.
- Build and install the optional [headless Mesa Lima runtime](mesa/README.md) for GBM/EGL/GLES2 rendering without X11, Wayland, or LLVM.

## UART Bluetooth and Object Push

For the CM311-5 MV033V02 with UART2 `cts-override`, extract both RTL8761B
files from Debian trixie `firmware-realtek=20250410-2` (non-free-firmware)
unchanged. Run the following verification from the rootfs recipe directory.

```sh
list="$PWD/packages/rtl8761b.sha256"
(cd "$ROOT" && sha256sum -c "$list")
```

An older installation may have a derived `rtl8761b_config.bin`. Replace
it with the verified Debian file when installing the matching kernel and
device tree. The legacy `prepare_bluetooth.py` clears the flow-control bit
and is only for boards or releases that explicitly require three-wire
mode. On those releases, installing the unmodified config can block TX
while the controller is asleep.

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
