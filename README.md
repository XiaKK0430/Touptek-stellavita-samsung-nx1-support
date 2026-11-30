# ToupTek StellaVita Samsung NX1 Support

为图谱天文盒子（ToupTek StellaVita，ARMv7 2.x 固件）提供 **Samsung NX1** 相机支持的开源驱动、自适应本地补丁工具与防变砖安装方案，原厂手机 App 无需修改即可连接控制与出图。

> **开源与免责说明**：独立社区开源项目，与图谱光电（ToupTek）及三星（Samsung）无隶属关系。仓库与 Release 仅包含自主编写的代码、上游 `libgphoto2` 开源补丁、开源驱动构建产物与文档，**不包含**任何图谱原厂闭源程序（`as_core`、`as_daemon`）、官方固件包、APK 或隐私凭据。

---

## 支持的功能

在 **StellaVita（ARMv7 2.x）+ 原厂手机 App + Samsung NX1（机身 RAW-only）** 实机上已验证：

- **自动识别与连接**：原厂 App 主相机列表选择 `DSLR / Samsung NX1` 即可连接。
- **ISO 控制与 B 门长曝光**：支持设置 ISO、主机计时 B 门曝光以及曝光中途 Stop 后同连接恢复继续拍摄。
- **RAW-only 自动下载与显示**：拍摄完成后自动从 NX1 拉取完整 SRW 原始数据，经盒子原生流程转为 6480×4320 16-bit FITS 与预览图并在 App 中显示，无需开启相机 JPEG。
- **星图视野框（FOV）**：为 `Samsung NX1` 提供 3.63 µm 像元尺寸元数据（6480×4320 对应约 23.52×15.68 mm），原厂 App 星图界面正常显示相机视野框。
- **零侵入隔离**：其他品牌相机（Canon / Nikon / Sony 等）继续走盒子原厂 `ptp2.so`，行为保持不变。
- **防变砖与一键回滚**：支持 10 分钟试运行自动回退，确认通过后执行 `Commit` 永久保留；原厂文件完整备份在盒子上，随时可 `Restore` 还原。

---

## 最终方案架构

```text
原厂手机 App (无需修改)
        │  gRPC
        ▼
StellaVita as_core  ◀── core-patcher/ 本地补丁：仅对 "Samsung NX1" 开启 B 门 + 返回 3.63 µm 像元尺寸
        │  CAMLIBS=/opt/stellavita-nx1/camlibs
        ▼
┌──────────────────────────────────┐
│  adapter/ 隔离层 (RTLD_DEEPBIND) │
├──────────────────────────────────┤
│ • nx1-only.so  ──▶ ptp2-nx1.so (libgphoto2/ 私有 Samsung NX PTP 后端，仅接管 04e8:140c)
│ • stock-ptp.so ──▶ 盒子原厂 ptp2.so (所有其他相机原样透传)
│ • 其余原厂 camlibs (*.so)
└──────────────────────────────────┘
```

详细技术细节见 [`docs/architecture.md`](./docs/architecture.md) 与 [`docs/samsung-nx1-ptp-protocol.md`](./docs/samsung-nx1-ptp-protocol.md)。

---

## 适用版本与使用前提

1. **受支持的硬件与固件**：ARMv7（`armhf`）+ `systemd` 的 StellaVita 2.x 固件。
   - `patch_as_core.py` 通过 ARMv7 特征指令与虚表唯一匹配自动定位补丁点，可适配兼容的 2.x 固件版本（其中 2.0.36 `old2036` / `new2036` 已完成实机验收；其他兼容 2.x 版本或官方后续小版本升级后，重新运行 `Prepare-FromBox.ps1` 即可自动生成对应补丁，不兼容的结构会自动拒绝并保持系统原样）。
2. **SSH 管理权限**：盒子需配置好你自己的 SSH 登录方式、经核对的 `known_hosts` 主机指纹以及可用的免密 `sudo`（`sudo -n`）。StellaVita 基于树莓派 CM4 载板，出厂系统已带标准 SSH 服务与 `pi` 账号免密 `sudo`；如尚未配置 SSH 公钥，按 [`docs/cm4-ssh-setup.md`](./docs/cm4-ssh-setup.md) 通过树莓派官方 [`raspberrypi/usbboot`](https://github.com/raspberrypi/usbboot)（参考 [`open-astro/openastro-touptek-stellavita`](https://github.com/open-astro/openastro-touptek-stellavita) 硬件说明）写入个人公钥即可。
3. **电脑环境**：Windows 10/11（自带 `ssh.exe`）+ Python 3.9+；如需从源码自行交叉编译 `.so`，另需 Linux / WSL 与 `arm-linux-gnueabihf-gcc`。

---

## 快速开始

完整命令与回滚方法见 [`docs/install-guide.md`](./docs/install-guide.md)，主干流程如下：

0. **首次配置 CM4 SSH 公钥**（如盒子尚未配置 SSH）：按 [`docs/cm4-ssh-setup.md`](./docs/cm4-ssh-setup.md) 挂载 CM4 eMMC 做好备份并写入自己的 SSH 公钥与主机指纹。
1. **下载单包版 Windows 安装工具**：从 **Releases** 下载 `NX1-Windows-Installer-OSS-v1.0.0.zip`（内含安装脚本、本地补丁器与 3 个已编译好的开源驱动 `.so`）并解压。如需自行编译 `.so`，可运行 [`libgphoto2/build-ptp2-nx1.sh`](./libgphoto2/build-ptp2-nx1.sh) 与 [`adapter/build-adapters.sh`](./adapter/build-adapters.sh)。
2. **一键拉取本机原厂文件并本地打包**：
   ```powershell
   cd installer
   .\Prepare-FromBox.ps1 -BoxAddress <盒子IP> -KnownHostsFile <known_hosts路径> [-IdentityFile <私钥路径>]
   ```
   脚本只读拉取你盒子的原厂 `as_core`、`/etc/init.d/as` 和原厂 camlib，在本地自动校验、打补丁并输出到 `installer\dist`。
3. **只读检查兼容性**：
   ```powershell
   cd dist
   .\Install-NX1.ps1 -Action Check -BoxAddress <盒子IP> -KnownHostsFile <known_hosts路径> [-IdentityFile <私钥路径>]
   ```
4. **安装并进入 10 分钟试运行**：确认输出 `phase=ELIGIBLE` 后，填入 `serial` 与 `core_sha256` 执行 `Install`，盒子将重启进入试运行。
5. **实机测试并永久确认**：用原厂 App 连接 NX1 试拍一张 RAW 并确认星图视野框正常，然后执行 `Commit` 解除自动回退；若未在 10 分钟内确认，盒子自动还原为原厂程序并重启。
6. **后续官方固件升级后**：正常升级官方固件后，重新执行第 2–5 步即可自动为新版本固件生成补丁并恢复 NX1 支持。

---

## 目录结构

```text
├── README.md
├── LICENSE / LICENSE-MIT / COPYING.LGPL-2.1
├── docs/
│   ├── architecture.md              # 最终技术架构与防变砖机制说明
│   ├── cm4-ssh-setup.md             # 基于官方 rpiboot 的 CM4 SSH 公钥配置指南
│   ├── samsung-nx1-ptp-protocol.md  # Samsung NX1 私有 PTP/MTP 协议笔记
│   └── install-guide.md             # 详细构建、安装、升级重装与回滚指南
├── libgphoto2/
│   ├── libgphoto2-nx1.patch         # 针对上游 libgphoto2@c657244 的补丁
│   ├── build-ptp2-nx1.sh            # ARMv7 交叉编译脚本
│   └── camlibs/ptp2/                # Samsung NX1 后端源码与边界校验头
├── adapter/
│   ├── adapter.c                    # RTLD_DEEPBIND 双适配器源码
│   └── build-adapters.sh            # 编译 nx1-only.so 与 stock-ptp.so
├── core-patcher/
│   ├── predicates.S                 # ARMv7 B 门优先级/标量 getter 汇编
│   ├── pixel35.S                    # ARMv7 3.63 µm 像元尺寸汇编
│   ├── patch_as_core.py             # 自适应本地 ELF 补丁与完整性校验工具
│   └── test_patch_as_core.py        # 补丁器单元测试
└── installer/
    ├── Prepare-FromBox.ps1          # 一键只读拉取本机原厂文件并本地打补丁打包
    ├── Install-NX1.ps1              # Windows 安全安装入口
    ├── prepare_bundle.py            # 本地打包工具（支持已知 2.0.36 与兼容 2.x 固件）
    ├── bootstrap42.py / pc42.py     # 远端校验引导与 10 分钟自动回退控制器
    ├── portable37.py / fs37.py      # 原子交换安装器与 fsync 基础库
    ├── select38.py                  # 构建自动识别
    ├── profiles/                    # 已实机验收的 2.0.36 完整依赖基线
    └── tests/                       # 53 项 Python 单元测试 + 17 项 PowerShell 校验
```

---

## 运行本地测试

在 Linux / WSL 中运行全部 Python 单元测试（53 项）：

```bash
NX1_TEST_ROOT=/tmp python3 -B -m unittest discover -s core-patcher -p "test_*.py" -v
NX1_TEST_ROOT=/tmp python3 -B -m unittest discover -s installer/tests -p "test_*.py" -v
```

在 Windows PowerShell 中运行安装入口与打包入口安全校验（17 项）：

```powershell
.\installer\tests\Test-Entry42.ps1
.\installer\tests\Test-PrepareFromBox42.ps1
```

---

## 开源许可

- `libgphoto2/` 目录下的修改与新增文件采用 **LGPL-2.1-or-later**（见 [`COPYING.LGPL-2.1`](./COPYING.LGPL-2.1)）。
- `adapter/`、`core-patcher/`、`installer/`、`docs/` 等原创代码与文档采用 **MIT License**（见 [`LICENSE-MIT`](./LICENSE-MIT)）。
