# 详细构建、安装与回滚指南

本文面向已拥有受支持 StellaVita（ARMv7 / 官方 2.0.36）且具备**合法授权 SSH 与免密 `sudo`** 的用户，说明如何从零复现完整安装包、安全安装、验收确认以及一键还原。

---

## 一、环境与安全前提

1. **Windows 电脑**：Windows 10/11，已安装系统自带 OpenSSH Client（PowerShell 运行 `Get-Command ssh.exe` 可找到）以及 Python 3.9+。
2. **受支持的 StellaVita 版本**：仅支持以下两个精确 ARMv7 官方 `2.0.36` 构建（其他版本会被自动拒绝）：
   - `old2036`：`as_core` SHA-256 `77874f56dcb45b926a0d78ad462e64117febf6dc03d78a7fa41285b65da9ed18`
   - `new2036`：`as_core` SHA-256 `ec7c9c6e1c410baafa451813309ab50c5ecac2915782950bb31555b10929979d`
3. **SSH 凭据与指纹**：
   - 如果你的盒子尚未配置 SSH 公钥，请先阅读 [`docs/cm4-ssh-setup.md`](./cm4-ssh-setup.md)，使用树莓派官方 `rpiboot`（参照 [`open-astro/openastro-touptek-stellavita`](https://github.com/open-astro/openastro-touptek-stellavita) 的 CM4 载板说明）为自己盒子的 `pi` 账号写入个人 SSH 公钥，并顺手获取主机公钥与原厂基础文件；
   - 必须准备经可信渠道核对过的 `known_hosts` 文件，`Install-NX1.ps1` 强制启用 `StrictHostKeyChecking=yes`，会拒绝未知主机指纹；
   - 支持 SSH 私钥（`-IdentityFile`）或终端交互式密码登录（省略 `-IdentityFile`）。切勿将私钥或密码复制到代码仓库中。
4. **设备状态**：安装前断开相机 USB，保持盒子空闲与供电稳定，不要在试运行倒计时临近结束时开始长曝光。

---

## 二、准备三个开源 `.so` 驱动

### 方式 A：直接下载 Release 单包版 Windows 安装包（推荐）

从本仓库的 **Releases** 页面下载 `NX1-Windows-Installer-OSS-v1.0.0.zip` 与 `SHA256SUMS.txt`，校验哈希后解压。压缩包内已经带齐安装脚本、本地 `as_core` 补丁器以及 3 个编译好的开源驱动 `.so`（位于 `installer\drivers\`）：

- `ptp2-nx1.so`（LGPL-2.1-or-later，Samsung NX1 后端）
- `nx1-only.so`（MIT，仅暴露 Samsung NX1 的隔离适配器）
- `stock-ptp.so`（MIT，透传盒子原厂 `ptp2.so` 的隔离适配器）

如果只需要单独下载 3 个 `.so`，也可下载同页面的 `nx1-lgpl-drivers-armhf-v1.0.0.tar.gz`。

### 方式 B：在 Linux / WSL 中从源码自行交叉编译

安装 ARMv7 交叉编译器（Ubuntu/Debian：`sudo apt install gcc-arm-linux-gnueabihf patch`），准备：
- 上游 `libgphoto2` 源码（`git clone https://github.com/gphoto/libgphoto2 && git checkout c657244`）；
- 一份 ARMv7 `sysroot`（包含 `libgphoto2`、`libgphoto2_port`、`libxml2`、`libjpeg` 的头文件与库文件，可从盒子对应系统库与 Debian armhf 开发包提取）。

然后运行仓库自带的编译脚本：

```bash
SYSROOT=/path/to/armhf-sysroot \
LIBGPHOTO2_SRC=/path/to/libgphoto2 \
bash libgphoto2/build-ptp2-nx1.sh ./drivers

SYSROOT=/path/to/armhf-sysroot \
bash adapter/build-adapters.sh ./drivers
```

---

## 三、从自己的盒子提取原厂基础文件并本地打包

本仓库不分发任何图谱原厂文件，你需要先从**自己的盒子**读取原厂 `as_core`、`/etc/init.d/as` 和原厂 camlib 目录，再在本地完成补丁与打包。

### 快捷方式：一键自动拉取并打包（推荐）

在解压后的 `installer` 目录中运行一条命令（密码登录时删掉 `-IdentityFile`）：

```powershell
cd installer
.\Prepare-FromBox.ps1 `
  -BoxAddress <盒子IP> `
  -KnownHostsFile <known_hosts路径> `
  -IdentityFile <私钥路径>
```

脚本会通过一次只读 SSH 拉取你盒子的原厂文件到 `work-stock\`，自动调用 `prepare_bundle.py` 与 `core-patcher\patch_as_core.py` 完成校验与补丁，并输出可直接安装的 `dist\` 目录。

### 手动方式（例如已在 eMMC 挂载时拷好原厂文件）

```powershell
mkdir .\box-files\camlibs -Force

# 按你的实际 SSH 连接参数替换 <known_hosts>、<key>、<盒子IP>
scp -o StrictHostKeyChecking=yes -o UserKnownHostsFile=<known_hosts> -i <key> `
  pi@<盒子IP>:/usr/local/astrostation/bin/as_core .\box-files\as_core

scp -o StrictHostKeyChecking=yes -o UserKnownHostsFile=<known_hosts> -i <key> `
  pi@<盒子IP>:/etc/init.d/as .\box-files\as

scp -o StrictHostKeyChecking=yes -o UserKnownHostsFile=<known_hosts> -i <key> `
  "pi@<盒子IP>:/usr/local/lib/arm-linux-gnueabihf/libgphoto2/2.5.32.1/*.so" .\box-files\camlibs\
```

随后运行本地打包脚本（它会自动调用 `core-patcher/patch_as_core.py` 校验并补丁你的 `as_core`，自动给 `as` 启动脚本注入 `CAMLIBS` 环境变量，并打包生成 `installer\dist`）：

```powershell
python installer\prepare_bundle.py `
  --stock-core .\box-files\as_core `
  --stock-init .\box-files\as `
  --drivers-dir .\drivers `
  --stock-camlibs .\box-files\camlibs `
  --output .\installer\dist
```

如需同时确认 `patch_as_core.py` 也可以从汇编源码重新生成模板，在装有 `arm-linux-gnueabihf-gcc` 的 Linux/WSL 上可附加 `--assemble` 运行 `core-patcher/patch_as_core.py`。

---

## 四、分步安装、验证与永久确认

进入生成的 `installer\dist` 目录打开 PowerShell（如遇本机脚本执行策略限制，可仅对当前窗口执行 `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`）：

```powershell
cd installer\dist

# 统一定义你的连接参数（密码登录时删掉 IdentityFile 一行）
$conn = @{
  BoxAddress     = '10.0.10.1'
  KnownHostsFile = 'C:\Keys\my-box-known_hosts'
  IdentityFile   = 'C:\Keys\my-box-private-key'
}
```

### 第 1 步：只读检查（`Check`）

```powershell
.\Install-NX1.ps1 @conn -Action Check
```

检查不会修改盒子程序、不会停服务。确认返回 JSON 中：
- `"phase": "ELIGIBLE"`
- `"selected_build"` 为 `old2036` 或 `new2036`
- 记录输出的 `serial` 与 `core_sha256`

### 第 2 步：安装并进入 10 分钟试运行（`Install`）

```powershell
$serial = '<上一步输出的 serial>'
$stock  = '<上一步输出的 core_sha256>'

.\Install-NX1.ps1 @conn -Action Install `
  -ApproveChange `
  -ConfirmSerial $serial `
  -ConfirmCoreSha256 $stock
```

说明：
- 安装动作在盒子本机的 `systemd` 服务内执行，并请求一次普通重启；
- 若 SSH 返回 `255` 或连接断开，通常是重启已触发，**请不要重复运行 `Install`**，等待约 40–60 秒后执行 `Status`。

### 第 3 步：查看试运行状态并实机测试（`Status`）

```powershell
.\Install-NX1.ps1 @conn -Action Status
```

看到 `"phase": "TRIAL"` 且 `seconds_remaining` 正常递减即表示已进入 10 分钟试运行保护窗口。此时记录新输出的 `core_sha256`（即已打补丁的新 Core 哈希），接上 Samsung NX1（设为 RAW-only），打开原厂手机 App 验证：
1. 选择并连接 `DSLR / Samsung NX1`；
2. 试拍一张 2 秒曝光，确认自动下载并在 App 中正常显示；
3. 进入星图界面，确认出现相机视野框。

### 第 4 步：明确确认永久保留（`Commit`）

仅在验证通过且 `TRIAL` 尚未超时时执行：

```powershell
$candidate = '<Status 输出的新 core_sha256>'

.\Install-NX1.ps1 @conn -Action Commit `
  -ApproveChange `
  -ConfirmSerial $serial `
  -ConfirmCoreSha256 $candidate

.\Install-NX1.ps1 @conn -Action Status
```

看到 `"phase": "COMMITTED"` 即表示自动回退定时器与临时启动挂钩已清理，NX1 支持会随正常开机永久保留。建议在相机空闲时再手动正常重启一次盒子，复查 `Status` 仍为 `COMMITTED`。

---

## 五、随时还原回原厂程序（`Restore`）

安装器将目标盒子原有的 `as_core`、`/etc/init.d/as` 和空目录对象完整保存在 `/var/lib/stellavita-nx1-update/slots`。如需还原：

1. 停止拍摄并断开相机 USB；
2. 运行 `Status` 获取当前 `serial` 和 `core_sha256`；
3. 执行：
   ```powershell
   .\Install-NX1.ps1 @conn -Action Restore `
     -ApproveChange `
     -ConfirmSerial $serial `
     -ConfirmCoreSha256 $candidate
   ```

控制器会校验备份完整性、原子换回原厂文件并触发一次普通重启。若后续官方 OTA 或人工操作修改了系统文件或备份，控制器会拒绝覆盖未知内容并保留现场记录，避免破坏系统。
