<div align="center">

# Linux HiSTB BSP

**面向海思与国科微 arm64 设备的开源引导、固件、内核与 Debian 平台。**

[English](README.md) | 简体中文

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

将 `<board>` 替换为下表中的板型标识，并指定用于内存救援临时 SSH 登录的 Ed25519 公钥：

```sh
git clone https://github.com/linux-histb/bsp.git
cd bsp
export BOARD='<board>'
export HISTB_DEV_PUB="$HOME/.ssh/id_ed25519.pub"
make prepare
make check
make release
make verify
make uboot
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
| 构建并校验不带刷写任务的只读诊断救援镜像 | `make BOARD=<board> diagnostic && make BOARD=<board> verify-diagnostic` |
| 构建不含私有微码的 `u-boot.bin` | `make BOARD=<board> uboot` |
| 结合本地 `p1` 备份合成私有 BootROM 引导镜像 | `UBOOT_DONOR=/path/to/p1.img make BOARD=<board> uboot` |
| 基于本地修改过的源码树增量验证 | `make BOARD=<board> dev` |
| 清理编译中间对象以便重新执行正式构建 | `make BOARD=<board> clean` |

构建产物位于 `out/$BOARD/`：日常与常规救援产物在 `dist/`，只读诊断镜像在 `diagnostic/dist/`，通用引导器载荷在 `uboot/`，带 `UBOOT_DONOR` 生成的私有引导镜像在 `uboot-local/`。

## 启动链路总览

```text
BootROM (SoC)
  └─► U-Boot 2026.10 PIE (p1：开源 DDR 寄存器表 + 本地 Auxcode)
        ├─► USB FAT32 救援 (CM311RSC.IMG / E900RSC.IMG) ──► 只读硬件诊断 / 受控分区更新
        └─► eMMC 日常内核包 (p4 / p15)
              └─► AArch32 至 AArch64 交接跳板
                    └─► TF-A BL31（含开源 8051 NEC 红外待机/唤醒固件）
                          └─► Linux 6.18.y（设备树与内核模块）
                                └─► Debian 13 根盘（p5 / p25 + 原机网卡地址恢复）
```

## 核心能力

- `boards/<vendor>/<board>/` 声明式配置将具体机型参数与平台构建、测试和根盘脚本完全解耦。
- `sources.lock` 锁定 U-Boot、TF-A、Linux 提交与源码树及 Debian arm64 救援包哈希，并输出 `build-provenance.json` 分段溯源摘要。
- 提供 AArch32 至 AArch64 BL31 启动交接跳板与开源 8051 NEC 红外待机唤醒固件。
- 支持按板独立构建、共享只读源码、精确到扇区的分区表和板级根文件系统覆盖层。
- 已验证板型支持纯内存只读硬件诊断（`histb-diag`）以及带双键红外确认或显式单次触发的内核/根分区（五分区 `p4`/`p5` 或扇区保留布局 `p15`/`p25`）受控更新。
- 独立提供基于 `mmdebstrap` 的 Debian 13（`trixie`）arm64 根盘装配流程（支持板级卷标与 `HISTB-HWCONFIG-v1` 或原厂 `skyworth-macid-v1` 网卡地址恢复）。

## 已验证设备

| BOARD | 设备 | SoC | 已验证软件栈 |
| --- | --- | --- | --- |
| `cm311-5-mv033v02` | [China Mobile CM311-5 ZG (MV033V02)](boards/cmcc/cm311-5-mv033v02/README.md) | [GK6323V100C](boards/goke/gk6323v100c/README.md) | U-Boot 2026.10、TF-A BL31 + 8051 PMOC、Linux 6.18.y、Debian 13 |
| `e900v20d-mbg01` | [Skyworth E900V20D (5800-2AMBG01)](boards/skyworth/e900v20d-mbg01/README.md) | [GK6323V100C](boards/goke/gk6323v100c/README.md) | U-Boot 2026.10、TF-A BL31 + 8051 PMOC、Linux 6.18.y、Debian 13 |

CI 检查所有板级配置，自动构建已验证的配置。此处只列出经过实机验证的硬件版本。

## 安全与数据边界

所有构建命令只输出宿主机普通文件，不会写入任何块设备。原机引导备份、48 KiB DDR 训练 `Auxcode`、`HISTB-HWCONFIG-v1` 本机身份档案、SSH 密钥及个性化引导镜像必须存放在仓库外，并由 `scripts/privacy_scan.py` 强制拦截。内存救援使用端口 `2222` 的公钥认证；在已验证的五分区配置下仅更新 `p4` 与 `p5`，扇区布局（`emmc-sectors-v1`）按声明的内核与根分区写入并保护其余范围；原厂 Android 首次迁移及引导、身份分区写入须另行处理，详见英文[救援文档](rescue/README.md)。

## 项目状态与英文文档

- [Board profiles](boards/README.md)：板级目录结构、`board.toml` / `layout.toml` 字段与新设备接入规范。
- [Goke GK6323V100C SoC](boards/goke/gk6323v100c/README.md)：AArch32 standalone 引导协议与物理内存窗口。
- [China Mobile CM311-5 ZG](boards/cmcc/cm311-5-mv033v02/README.md)：实板硬件基线、五分区映射、引导器合成与外设验证说明。
- [CM311-5 ZG 原厂安卓首次迁移指南](boards/cmcc/cm311-5-mv033v02/docs/migration.md)：串口接线、强制全盘备份、内存试启动与五分区切换步骤。
- [Skyworth E900V20D (5800-2AMBG01)](boards/skyworth/e900v20d-mbg01/README.md)：实板硬件基线、25 分区原位保留映射、引导器合成与外设验证说明。
- [Skyworth E900V20D MBG01 原厂安卓首次迁移指南](boards/skyworth/e900v20d-mbg01/docs/migration.md)：`JU01` 贴片串口接线、强制全盘备份、只读内存诊断与原位切换步骤。
- [RAM rescue and updates](rescue/README.md)：`HISTB-HWCONFIG-v1` 身份文件生成、只读诊断与 U 盘受控更新流程。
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
