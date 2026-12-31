<div align="center">

# Linux HiSTB BSP

**面向海思与国科微 arm64 设备的开源引导、固件、内核与 Debian 平台。**

[English](README.md) | 简体中文

[![CI](https://github.com/linux-histb/bsp/actions/workflows/ci.yml/badge.svg)](https://github.com/linux-histb/bsp/actions/workflows/ci.yml)
[![License](https://img.shields.io/github/license/linux-histb/bsp)](LICENSE)

</div>

这是本仓库唯一的中文入口。板级档案、内存救援、根文件系统与贡献指南统一以英文维护。

Linux HiSTB BSP 基于声明式板级配置构建 [U-Boot](https://github.com/linux-histb/u-boot)、含开源 8051 待机固件的 [TF-A](https://github.com/linux-histb/trusted-firmware-a)、[Linux](https://github.com/linux-histb/linux)、配套内核模块与内存救援系统。`sources.lock` 按提交、源码树与 SHA-256 锁定全部源码与 Debian 救援包；日常 Debian 根文件系统在 `rootfs/` 下独立装配。

每个 `BOARD` 分别选择芯片、分区表和根文件系统覆盖层，并拥有独立的构建锁和输出目录。[板级配置](boards/README.md)说明如何使用精确到扇区的 eMMC 布局、Android v1 容器和可选的日常启动内存盘。[GK6323V100C 驱动说明](boards/goke/gk6323v100c/README.md)列出默认启用的功能与仍需实机验证的模块。

## 快速开始

需要 Ubuntu 24.04 x86-64（或 WSL2）区分大小写的文件系统，检出路径不得包含空格。

```sh
sudo apt-get update
sudo apt-get install -y --no-install-recommends \
  git curl build-essential python3 python3-dev python3-pytest python3-setuptools \
  python3-pyelftools pipx swig gcc-aarch64-linux-gnu libc6-dev-arm64-cross \
  gcc-arm-linux-gnueabihf libc6-dev-armhf-cross clang-18 clang-format-18 llvm-18 \
  lld-18 flex bison libssl-dev libelf-dev libgnutls28-dev libncurses-dev bc \
  device-tree-compiler kmod cpio e2fsprogs zstd dwarves qemu-user openssh-client \
  ccache shellcheck shfmt
pipx install ruff==0.12.12
export PATH="$HOME/.local/bin:/usr/lib/llvm-18/bin:$PATH"
```

### 构建已验证板型

将 `<board>` 替换为[已验证设备](#已验证设备)中的板型标识。构建无需 SSH 密钥或单机档案。

```sh
git clone https://github.com/linux-histb/bsp.git
cd bsp
export BOARD='<board>'
make prepare
make check
make uboot
make release && make verify && make bundle
```

离线构建时设置 `OFFLINE=1`，将 `HISTB_MIRROR` 指向包含带注释基线标签的本地裸仓目录，并将 `HISTB_VAULT` 指向含已校验 `debs/` 缓存的私有目录。

### 常用构建目标

| 目的 | 命令 |
| --- | --- |
| 查看解析后的板级与分区参数 | `make BOARD=<board> plan` |
| 拉取锁定源码并校验软件包摘要 | `make BOARD=<board> prepare` |
| 执行代码静态检查、隐私扫描与模拟测试 | `make BOARD=<board> check` |
| 冷编译日常内核、模块与内存救援镜像 | `make BOARD=<board> release` |
| 校验镜像结构、CRC、DTB 与模块依赖闭包 | `make BOARD=<board> verify` |
| 校验编译产物后重新生成 `dist/`，无需重新编译内核 | `make BOARD=<board> package` |
| 校验并归档已锁定的正式构建 | `make BOARD=<board> bundle` |
| 使用随仓芯片级 `Auxcode` 构建 `u-boot.bin` 与可直接引导的 `bootloader.img` | `make BOARD=<board> uboot` |
| 可选：以本地 `p1` 或切片覆盖随仓 `Auxcode` 构建引导镜像 | `UBOOT_DONOR=/path/to/p1.img make BOARD=<board> uboot` |
| 基于本地修改过的源码树增量验证 | `make BOARD=<board> dev` |
| 清理编译中间对象以便重新执行正式构建 | `make BOARD=<board> clean` |

`out/$BOARD/` 下的 `uboot/`、`dist/` 与 `bundles/` 均不含单机密钥或身份信息。先执行 `make uboot`，让 `make release` 记录默认引导器的摘要。`make bundle` 生成 `bundles/<board>-<BSP 提交前 12 位>.tar.zst` 和同名 `.sha256` 校验文件。解包后在 `<board>/` 中执行 `sha256sum -c SHA256SUMS`。本地 `UBOOT_DONOR` 覆盖产物单独存放在 `uboot-local/`，不会进入发布包。

归档内的 `manifest.json`（格式 1）记录源码提交与目录树、板卡兼容性、SoC 固件、存储布局、策略和 `/etc/histb-layout` 摘要。分区镜像标明写入范围，内核还提供补零至写入范围后的 SHA-256 摘要。[离线救援](rescue/README.md)仍只允许写入已授权的内核和根文件系统。

在 CM311-5 上，将 `out/$BOARD/dist/rescue.img` 复制到 MBR 格式 U 盘的第一个 FAT32 主分区根目录，命名为 `CM311RSC.IMG`。`dist/bootargs.img` 是优先从 U 盘启动、失败时回退到 eMMC `p4` 的 `p2` 环境。已保存的仅 eMMC 启动命令会覆盖默认行为。救援系统完全离线，只有单独准备的[受控更新任务](rescue/README.md)才能触发写入。若引导器损坏，通过 [J307 串口](boards/cmcc/cm311-5-mv033v02/docs/migration.md#1-connect-the-uart-serial-console)进入 BootROM，用 `uboot/bootloader.img` 在内存中恢复引导。

## 启动链路总览

```text
BootROM (SoC)
  └─► U-Boot 2026.10 PIE (p1：开源 DDR 寄存器表 + 随仓芯片级 Auxcode)
        ├─► USB FAT32 救援 (CM311RSC.IMG) ──► 离线受控分区更新
        └─► eMMC 日常内核包 (p4)
              └─► AArch32 至 AArch64 交接跳板
                    └─► TF-A BL31（含开源 8051 NEC 红外待机/唤醒固件）
                          └─► Linux 6.18.y（设备树与内核模块）
                                └─► Debian 13 根盘（p5 + 原机网卡地址恢复）
```

## 核心能力

- 独立的板级与 SoC 声明式配置、精确到扇区的分区表、按板隔离的构建锁与共享只读源码缓存；存储与启动契约详见[板级配置](boards/README.md)。
- `sources.lock` 可复现地锁定 U-Boot、TF-A、Linux 及 Debian arm64 救援包摘要，并输出 `provenance.json` 组件溯源记录。
- 提供 AArch32 至 AArch64 BL31 启动交接跳板与开源 8051 NEC 红外待机唤醒固件。
- 支持带双键红外确认或显式单次触发的 U 盘受控恢复（更新五分区配置的 `p4`/`p5` 或扇区布局中声明的内核/根槽位）。
- 独立提供基于 `mmdebstrap` 的 Debian 13（`trixie`）arm64 根文件系统装配流程，支持按板设置根卷标与 `HISTB-HWCONFIG-v1` 网卡地址恢复。

## 已验证设备

| BOARD | 设备 | SoC | 已验证软件栈 |
| --- | --- | --- | --- |
| `cm311-5-mv033v02` | [China Mobile CM311-5 ZG (MV033V02)](boards/cmcc/cm311-5-mv033v02/README.md) | [GK6323V100C](boards/goke/gk6323v100c/README.md) | U-Boot 2026.10、TF-A BL31 + 8051 PMOC、Linux 6.18.y、Debian 13 |

CI 检查所有板级配置，自动构建已验证的配置。此处只列出经过实机验证的硬件版本。

## 安全与数据边界

- 所有构建目标仅输出宿主机普通文件，绝不直接写入任何块设备。
- 芯片级静态微码（`ddr-auxcode-48k.bin` 与 `gk6323-hdcp22-mcu-8051.bin`）直接在 `boards/goke/gk6323v100c/firmware/` 下随 Git 仓库分发（由 `soc.toml` 中的 SHA-256 摘要校验）；仅单机身份（`MAC`、`SERIAL`、`HISTB-HWCONFIG-v1` 档案、`hwconfig.img`）、SSH 密钥、原厂全盘 eMMC 备份以及个性化 `rootfs.img`保留在 Git 仓库外，并由 `scripts/privacy_scan.py` 拦截误提交。
- 内存救援不启动网络或 SSH 服务。通过串口和指示灯查看进度。
- 自动 U 盘恢复仅写入声明的内核与根分区（在已验证的五分区配置下为 `p4`/`p5`，在 `emmc-sectors-v1` 布局下为声明的内核/根槽位），同时将其余分区全部锁定为只读；从原厂 Android 首次迁移及引导器写入均为独立流程。

## 项目状态与英文文档

- [Board profiles](boards/README.md)：板级目录结构、`board.toml` / `layout.toml` 字段与新设备接入规范。
- [Goke GK6323V100C SoC](boards/goke/gk6323v100c/README.md)：引导 ABI、物理内存窗口、驱动覆盖范围与实机测试边界。
- [China Mobile CM311-5 ZG](boards/cmcc/cm311-5-mv033v02/README.md)：实板硬件基线、五分区映射、引导器构建与外设验证说明。
- [CM311-5 ZG 原厂安卓首次迁移指南](boards/cmcc/cm311-5-mv033v02/docs/migration.md)：串口接线、强制全盘备份、内存试启动与五分区切换步骤。
- [RAM rescue and updates](rescue/README.md)：`HISTB-HWCONFIG-v1` 身份文件生成与离线 U 盘受控更新流程。
- [Debian root filesystem](rootfs/README.md)：`mmdebstrap` 暂存、根分区装配、UART 蓝牙与 [无桌面 Mesa Lima](rootfs/mesa/README.md)。

## 致谢

- GK6323/Hi3798 Linux 6.18.y 基础驱动与设备树、TF-A `gk6323v100c` BL31 平台以及 AArch32 启动跳板承接自 `hiper25` 与 [HiSilicon-Development](https://github.com/HiSilicon-Development) 社区的先导工作（含 [HiSilicon-Development/build](https://github.com/HiSilicon-Development/build/tree/9d27eff02cb7bfa9f3f530ee76ae10c024a49608)）。
- 依托上游 [U-Boot](https://docs.u-boot.org/)、[Trusted Firmware-A](https://www.trustedfirmware.org/)、[Linux](https://www.kernel.org/)、[Mesa](https://www.mesa3d.org/)（Lima）与 [Debian](https://www.debian.org/) 开源社区。

Linux HiSTB 是独立开源项目，与海思、国科微、中国移动及任何终端硬件厂商不存在隶属、授权、背书或官方代表关系。

## 参与贡献

日常使用与适配问答请前往 [GitHub Discussions](https://github.com/linux-histb/bsp/discussions)；参与开发前请阅读英文[贡献指南](CONTRIBUTING.md)，安装仓库钩子并执行统一验证入口：

```sh
bash scripts/install_hooks.sh
make BOARD=<board> check
```

BSP 脚本、跳板代码、救援工具与系统配置采用 [GPL-2.0-only](LICENSE) 许可，各上游组件仓库保留原有署名与许可证。
