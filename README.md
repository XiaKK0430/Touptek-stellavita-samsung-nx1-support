# ToupTek StellaVita — Samsung NX1 支持

让图谱天文盒子（ToupTek StellaVita，ARMv7 2.x）直接驱动 **Samsung NX1** 相机。安装后，原厂手机 App 即可像使用官方支持机型一样连接、长曝光、自动出图和在星图中查看视野框。

---

## 核心功能

- **原厂 App 直接连接**：主相机列表选择 `DSLR / Samsung NX1`，手机 App 无需任何修改。
- **ISO 与 B 门长曝光**：支持调整 ISO、任意时长主机计时 B 门曝光，以及曝光中途停止（Stop）后继续拍摄。
- **纯 RAW 拍摄自动出图**：机身设为 RAW-only 即可自动回传完整 SRW 并转为 6480×4320 16-bit FITS 与预览图，无需同时存 JPEG。
- **星图视野框（FOV）**：为 NX1 补齐 3.63 µm 像元尺寸（6480×4320 对应约 23.52×15.68 mm），星图正常显示相机视野框。
- **不影响其他相机**：通过隔离层把 NX1 与原厂 `ptp2.so` 分开，Canon / Nikon / Sony 等原有相机继续走原厂驱动。
- **自动回退与一键还原**：首次安装后有 10 分钟试运行保护，确认无误再永久生效；盒子原厂文件完整备份，随时可一键恢复。

---

## 工作原理

```text
原厂手机 App
      │  gRPC
      ▼
StellaVita as_core  ◀── core-patcher：仅对 "Samsung NX1" 开启 B 门 + 3.63 µm 像元尺寸
      │  CAMLIBS=/opt/stellavita-nx1/camlibs
      ▼
┌────────────────────────────────┐
│  adapter 隔离层 (RTLD_DEEPBIND) │
├────────────────────────────────┤
│ • nx1-only.so  ──▶ ptp2-nx1.so (Samsung NX 私有 PTP 驱动，仅接管 04e8:140c)
│ • stock-ptp.so ──▶ 盒子原厂 ptp2.so (其余品牌相机原样透传)
│ • 其余原厂 camlibs (*.so)
└────────────────────────────────┘
```

更多技术细节见 [`docs/architecture.md`](./docs/architecture.md) 和 [`docs/samsung-nx1-ptp-protocol.md`](./docs/samsung-nx1-ptp-protocol.md)。

---

## 准备条件

1. **盒子**：ARMv7（`armhf`）架构的 StellaVita 2.x 固件。安装脚本会根据你盒子当前的程序自动匹配补丁点，官方固件升级后重跑一遍安装流程即可。
2. **SSH 访问**：需要能用 SSH 登录盒子并执行免密 `sudo`（`pi` 账号出厂默认支持）。如果还没开过 SSH，按 [`docs/cm4-ssh-setup.md`](./docs/cm4-ssh-setup.md) 通过树莓派官方 `rpiboot` 写入自己的 SSH 公钥即可。
3. **电脑**：Windows 10/11（自带 `ssh.exe`）+ Python 3.9+。
4. **NX1 连接与机内设置**：
   - **数据线**：使用 **USB 转 Micro-USB 3.0 数据线**连接盒子与 Samsung NX1；
   - **机内 USB 设置**：进入相机设置菜单，将 **USB 连接** 设为 **远程访问**；
   - **拍摄模式**：转盘切到 **M 档**，快门调至 **B 门（Bulb）**；
   - **画质格式**：设为 **RAW**（无需同时开启 JPEG）。

---

## 快速上手

详细命令、升级后重装及还原方法见 [`docs/install-guide.md`](./docs/install-guide.md)。

1. **配置 SSH（首次需要）**：如盒子尚未写入 SSH 公钥，先按 [`docs/cm4-ssh-setup.md`](./docs/cm4-ssh-setup.md) 完成配置。
2. **下载安装包**：到 [Releases](https://github.com/XiaKK0430/Touptek-stellavita-samsung-nx1-support/releases) 下载 `NX1-Windows-Installer-OSS-v1.0.0.zip` 并解压（内含安装脚本、本地补丁器和编好的开源驱动 `.so`）。
3. **一键拉取并生成本机安装包**：
   ```powershell
   cd installer
   .\Prepare-FromBox.ps1 -BoxAddress <盒子IP> -KnownHostsFile <known_hosts路径> [-IdentityFile <私钥路径>]
   ```
   脚本会读取你盒子当前的原厂文件，在本地完成补丁和打包，输出到 `installer\dist`。
4. **检查并安装**：
   ```powershell
   cd dist
   .\Install-NX1.ps1 -Action Check -BoxAddress <盒子IP> -KnownHostsFile <known_hosts路径> [-IdentityFile <私钥路径>]
   ```
   看到 `phase=ELIGIBLE` 后，填入返回的 `serial` 和 `core_sha256` 执行 `-Action Install`，盒子会自动重启进入 10 分钟试运行。
5. **实拍测试并永久确认**：在原厂 App 里连上 NX1 拍一张 RAW、确认星图视野框正常后，执行 `-Action Commit` 即可永久生效。如果 10 分钟内未确认，盒子会自动恢复原厂程序。

---

## 目录结构

```text
├── README.md
├── LICENSE / LICENSE-MIT / COPYING.LGPL-2.1
├── docs/
│   ├── architecture.md              # 架构与回滚机制说明
│   ├── cm4-ssh-setup.md             # CM4 写入个人 SSH 公钥指南
│   ├── install-guide.md             # 完整安装、升级重装与还原教程
│   └── samsung-nx1-ptp-protocol.md  # Samsung NX1 私有 PTP 协议笔记
├── libgphoto2/                      # Samsung NX1 libgphoto2 驱动源码、补丁与交叉编译脚本
├── adapter/                         # RTLD_DEEPBIND 双适配器源码与编译脚本
├── core-patcher/                    # as_core 汇编补丁源码与自适应本地补丁器
└── installer/                       # Windows 安装入口、本地打包工具、自动回退控制器与测试
```

---

## 本地测试

```bash
# Linux / WSL（53 项 Python 测试）
NX1_TEST_ROOT=/tmp python3 -B -m unittest discover -s core-patcher -p "test_*.py" -v
NX1_TEST_ROOT=/tmp python3 -B -m unittest discover -s installer/tests -p "test_*.py" -v
```

```powershell
# Windows PowerShell（17 项脚本校验）
.\installer\tests\Test-Entry42.ps1
.\installer\tests\Test-PrepareFromBox42.ps1
```

---

## 免责声明

- 本项目为个人与社区发起的开源项目，与图谱光电（ToupTek）及三星（Samsung）无官方关联，所涉商标归各自权利人所有。
- 仓库及 Release 仅包含开源代码、补丁工具与文档，不分发任何厂商闭源程序、官方固件或隐私数据；安装前需由用户自行备份并处理自己设备上的原厂文件。
- 涉及拆机、eMMC 读写或修改系统程序的操作可能影响官方保修并存在硬件/数据风险，请务必提前做好完整备份，使用本项目产生的一切风险由使用者自行承担。

---

## 许可证

- `libgphoto2/`：`LGPL-2.1-or-later`（[`COPYING.LGPL-2.1`](./COPYING.LGPL-2.1)）
- 其余原创代码与文档：`MIT`（[`LICENSE-MIT`](./LICENSE-MIT)）
