# ToupTek StellaVita Samsung NX1 Support

为图谱天文盒子（ToupTek StellaVita，ARMv7 / 2.0.36）增加 **Samsung NX1** 相机支持的开源驱动、本地补丁工具与防变砖安装方案，原厂手机 App 无需修改即可连接控制与出图。

> **免责与合规说明**：本项目为独立社区开源项目，与图谱光电（ToupTek）及三星（Samsung）无隶属或官方合作关系。仓库仅包含自主编写的代码、上游 `libgphoto2` 开源补丁、构建脚本与文档，**不包含**图谱原厂闭源程序（`as_core`、`as_daemon`）、官方固件包、手机 APK、任何私钥/设备隐私数据，也不提供解锁、绕过认证或硬件改造工具。

---

## 实测支持的功能

在 **StellaVita 官方 2.0.36（ARMv7）+ 原厂手机 App 2.0.27 + Samsung NX1（机身 RAW-only）** 实机上已验证：

- **自动识别与连接**：原厂 App 主相机列表选择 `DSLR / Samsung NX1` 即可连接。
- **ISO 控制与 B 门长曝光**：支持设置 ISO、调用主机计时 B 门曝光及曝光中途停止（Stop）后同连接恢复继续拍摄。
- **RAW-only 自动下载与显示**：拍摄完成后自动从 NX1 拉取完整 SRW 原始数据，经盒子原生流程转为 6480×4320 16-bit FITS 与预览图并在 App 中显示，无需开启相机 JPEG。
- **星图视野框（FOV）**：为 `Samsung NX1` 提供 3.63 µm 像元尺寸元数据（6480×4320 对应约 23.52×15.68 mm），原厂 App 星图界面可正常显示相机视野框。
- **零侵入隔离**：其他品牌相机（Canon / Nikon / Sony 等）继续走盒子原厂 `ptp2.so`，行为保持不变。
- **防变砖与一键回滚**：安装采用 10 分钟自动回退保护，验证通过后再明确执行 `Commit` 永久保留；原厂文件完整备份在盒子上，随时可一键 `Restore` 还原。

---

## 项目做了什么（核心架构）

让 StellaVita 稳定驱动 Samsung NX1，需要打通三个环节：

```text
原厂手机 App (无需修改)
        │  gRPC
        ▼
StellaVita as_core  ◀── core-patcher/ 本地补丁：仅对 "Samsung NX1" 开启 B 门优先 + 返回 3.63 µm 像元尺寸
        │  CAMLIBS=/opt/stellavita-nx1/camlibs
        ▼
┌──────────────────────────────┐
│  adapter/ 隔离层 (RTLD_DEEPBIND) │
├──────────────────────────────┤
│ • nx1-only.so  ──▶ ptp2-nx1.so (libgphoto2/ 私有 Samsung NX PTP 后端，仅接管 04e8:140c)
│ • stock-ptp.so ──▶ 盒子原厂 ptp2.so (所有其他相机原样透传)
│ • 其他原厂 camlibs (*.so)
└──────────────────────────────┘
```

1. **`libgphoto2/`（LGPL-2.1-or-later）**：基于上游 `libgphoto2`（commit `c657244`）实现的 Samsung NX1 私有 PTP/MTP 驱动（`samsung-nx.c` 及解析/SRW 边界校验头文件），覆盖状态轮询、ISO 读写、B 门快门控制、RAW-only 捕获路径与数据拉取。
2. **`adapter/`（MIT）**：基于 `dlopen(..., RTLD_NOW | RTLD_LOCAL | RTLD_DEEPBIND)` 的双适配器 `adapter.c`，把 `Samsung NX1`（USB `04e8:140c`）与盒子原厂 `ptp2.so` 彻底隔离，避免符号冲突或影响其他相机。
3. **`core-patcher/`（MIT）**：两段精简的 ARMv7 汇编代码（`predicates.S`、`pixel35.S`）与独立的 Python ELF 补丁器 `patch_as_core.py`。用户在自己电脑上读取自己盒子的原厂 `as_core`，校验精确 SHA-256 后生成补丁版本，仅在相机名严格等于 `"Samsung NX1"`（11 字节）时生效，其他机型直接跳回原厂逻辑。
4. **`installer/`（MIT）**：Windows PowerShell + Python 安全安装套件，包含本地打包工具 `prepare_bundle.py`、带 10 分钟 systemd 定时回退与原子文件交换（`RENAME_EXCHANGE`）的控制器 `pc42.py` / `portable37.py` / `fs37.py`，以及完整单元测试。

---

## 为什么采用电脑安装而不是 SD 卡固件包？

项目早期曾按官方快速指南打包了 `.aspkg` 放在 SD 卡根目录，但实机插卡后 App 未弹出升级提示。为了确认原因，我们对**未做任何修改的官方 `2.0.36/PATCH1` 原包**做了严格对照实验：

- 临时切换回满足升级条件的较旧官方 2.0.36 程序，将官方原包单独放在 exFAT SD 卡根目录；
- 盒子已挂载 SD 卡并识别外置存储，但 Core 连续 17 次查询均返回 `is_upgrade_available = false`，原厂 App 2.0.27 也未自动提示，手动点击“检查更新”仅走在线 Changelog 检查与手机私有缓存。

因此，在已验证的这组官方版本下，SD 卡自动升级入口不可用，项目转为电脑侧安全安装路线。完整实验过程与技术踩坑见 [`docs/journey.md`](./docs/journey.md)。

---

## 使用前提（请先确认）

在动手前，请核对以下条件：

1. **受支持的盒子版本**：ARMv7（`armhf`）+ `systemd` 的 StellaVita，且系统程序精确匹配以下两种官方 `2.0.36` 构建之一（安装器会校验 Core、daemon、启动脚本、服务文件及 88/100 个系统依赖的 SHA-256，不匹配会直接拒绝，不会强行覆盖）：
   - `old2036`：`as_core` SHA-256 `77874f56...`、`as_daemon` SHA-256 `a13c9aef...`
   - `new2036`：`as_core` SHA-256 `ec7c9c6e...`、`as_daemon` SHA-256 `f8219a15...`
2. **SSH 管理权限**：目标盒子需要配置好你自己的 SSH 登录方式、经核对的 `known_hosts` 主机指纹以及可用的免密 `sudo`（`sudo -n`）。由于 StellaVita 基于树莓派 CM4 载板，出厂系统已带标准 SSH 服务与 `pi` 账号的免密 `sudo`；如果尚未配置 SSH 公钥，可参考 [`docs/cm4-ssh-setup.md`](./docs/cm4-ssh-setup.md)（结合 [`open-astro/openastro-touptek-stellavita`](https://github.com/open-astro/openastro-touptek-stellavita) 硬件说明与树莓派官方 [`raspberrypi/usbboot`](https://github.com/raspberrypi/usbboot)）写入你自己的公钥。
3. **电脑环境**：Windows 10/11（自带 `ssh.exe`）+ Python 3.9+；如需从源码自行编译 `.so`，另需 Linux / WSL 与 `arm-linux-gnueabihf-gcc`。

---

## 快速开始

完整命令与故障处理请阅读 [`docs/install-guide.md`](./docs/install-guide.md)，这里列出主干步骤：

0. **首次配置 CM4 SSH 公钥**（如盒子尚未配置 SSH）：按 [`docs/cm4-ssh-setup.md`](./docs/cm4-ssh-setup.md) 使用树莓派官方 `rpiboot` 挂载自己盒子的 eMMC，做好完整备份后写入自己的 SSH 公钥，并顺手拷出 `as_core`、`/etc/init.d/as` 和原厂 camlib 目录。
1. **获取开源驱动 `.so`**（任选其一）：
   - 直接从本仓库 **Releases** 下载 `nx1-lgpl-drivers-armhf-v1.0.0.tar.gz` 并核对 `SHA256SUMS.txt`，解压得到 `ptp2-nx1.so`、`nx1-only.so`、`stock-ptp.so`；
   - 或参考 [`libgphoto2/build-ptp2-nx1.sh`](./libgphoto2/build-ptp2-nx1.sh) 与 [`adapter/build-adapters.sh`](./adapter/build-adapters.sh) 从源码自行交叉编译。
2. **从自己的盒子提取原厂基础文件**：通过已授权的 SSH 复制你盒子上的 `/usr/local/astrostation/bin/as_core`、`/etc/init.d/as` 以及 `/usr/local/lib/arm-linux-gnueabihf/libgphoto2/2.5.32.1/*.so` 到本地工作目录。
3. **本地生成安装包**：
   ```powershell
   python installer\prepare_bundle.py `
     --stock-core .\box-files\as_core `
     --stock-init .\box-files\as `
     --drivers-dir .\drivers `
     --stock-camlibs .\box-files\camlibs `
     --output .\installer\dist
   ```
4. **只读检查兼容性**：
   ```powershell
   cd installer\dist
   .\Install-NX1.ps1 -Action Check -BoxAddress <盒子IP> -KnownHostsFile <known_hosts路径> [-IdentityFile <私钥路径>]
   ```
5. **安装并进入 10 分钟试运行**：确认上一步输出 `phase=ELIGIBLE` 后，填入 `serial` 与 `core_sha256` 执行 `Install`；盒子会自动重启进入试运行。
6. **实机测试并永久确认**：用原厂 App 连接 NX1 试拍一张 RAW 并确认视野框正常，然后执行 `Commit` 解除自动回退；若未在 10 分钟内确认，盒子会自动还原回原厂程序并重启。

---

## 目录结构

```text
├── README.md
├── LICENSE / LICENSE-MIT / COPYING.LGPL-2.1
├── docs/
│   ├── cm4-ssh-setup.md             # 基于官方 rpiboot 的 CM4 SSH 公钥配置指南
│   ├── journey.md                   # 项目完整历程与关键决策记录
│   ├── samsung-nx1-ptp-protocol.md  # Samsung NX1 私有 PTP/MTP 协议笔记
│   └── install-guide.md             # 详细构建、安装、验收与回滚指南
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
│   ├── patch_as_core.py             # 本地 ELF 补丁与完整性校验工具
│   └── test_patch_as_core.py        # 补丁器单元测试
└── installer/
    ├── Install-NX1.ps1              # Windows 安全安装入口
    ├── prepare_bundle.py            # 本地打包工具（结合用户原厂文件生成安装包）
    ├── bootstrap42.py / pc42.py     # 远端校验引导与 10 分钟自动回退控制器
    ├── portable37.py / fs37.py      # 原子交换安装器与 fsync 基础库
    ├── select38.py                  # old2036 / new2036 构建自动识别
    ├── profiles/                    # 受支持版本的依赖校验基线（仅哈希清单）
    └── tests/                       # 52 项 Python 单元测试 + 10 项 PowerShell 校验
```

---

## 运行本地测试

在 Linux / WSL 中运行全部 Python 单元测试（52 项）：

```bash
NX1_TEST_ROOT=/tmp python3 -B -m unittest discover -s core-patcher -p "test_*.py" -v
NX1_TEST_ROOT=/tmp python3 -B -m unittest discover -s installer/tests -p "test_*.py" -v
```

在 Windows PowerShell 中运行安装入口安全校验（10 项）：

```powershell
.\installer\tests\Test-Entry42.ps1
```

---

## 开源许可

- `libgphoto2/` 目录下的修改与新增文件采用 **LGPL-2.1-or-later**（见 [`COPYING.LGPL-2.1`](./COPYING.LGPL-2.1)）。
- `adapter/`、`core-patcher/`、`installer/`、`docs/` 等原创代码与文档采用 **MIT License**（见 [`LICENSE-MIT`](./LICENSE-MIT)）。
