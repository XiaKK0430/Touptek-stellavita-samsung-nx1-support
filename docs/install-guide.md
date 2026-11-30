# 安装、升级重装与还原指南

本文介绍如何准备安装包、完成安装与试运行验收，以及官方固件升级后重装或一键还原的方法。

---

## 一、环境准备

1. **Windows 电脑**：Windows 10/11（自带 `ssh.exe`）与 Python 3.9+。
2. **StellaVita 盒子**：ARMv7（`armhf`）架构的 2.x 固件。本地补丁器会自动匹配兼容版本的目标位置，遇到不兼容的结构差异会自动拒绝。
   - 如果后续官方固件更换了 `libgphoto2` 版本目录（默认 `2.5.32.1`），`Prepare-FromBox.ps1` 会给出提示，此时用 `STOCK_PTP2_PATH=<新路径> bash adapter/build-adapters.sh` 重新编译 `stock-ptp.so` 即可。
3. **SSH 连接**：
   - 如尚未配置 SSH 公钥，先按 [`docs/cm4-ssh-setup.md`](./cm4-ssh-setup.md) 完成配置并拿到 `known_hosts`；
   - 支持私钥登录（`-IdentityFile`）或终端密码登录（省略 `-IdentityFile`）。
4. **NX1 连接与机内设置**：
   - 使用 **USB 转 Micro-USB 3.0 数据线**连接盒子与 NX1；
   - 相机机内设置中的 **USB 连接** 需选择 **远程访问**，拍摄模式设为 **M 档 B 门（Bulb）**，画质设为 **RAW**；
   - 执行安装前先断开相机 USB，保持盒子供电稳定，待进入试运行后再接上测试。

---

## 二、获取驱动文件

### 方式 A：下载 Release 安装包（推荐）

从 [Releases](https://github.com/XiaKK0430/Touptek-stellavita-samsung-nx1-support/releases) 下载 `NX1-Windows-Installer-OSS-v1.0.0.zip` 并解压。包内已带好全部安装脚本、本地补丁器和 3 个编译好的驱动文件（位于 `installer\drivers\`）：

- `ptp2-nx1.so`：Samsung NX1 驱动后端
- `nx1-only.so`：仅暴露 Samsung NX1 的隔离适配器
- `stock-ptp.so`：透传原厂 `ptp2.so` 的隔离适配器

如果已克隆仓库只需驱动文件，可单独下载 `nx1-lgpl-drivers-armhf-v1.0.0.tar.gz`。

### 方式 B：从源码交叉编译（Linux / WSL）

安装 `gcc-arm-linux-gnueabihf` 和 `patch`，准备好上游 `libgphoto2`（`git checkout c657244`）与 ARMv7 `sysroot`（含 `libgphoto2`、`libgphoto2_port`、`libxml2`、`libjpeg` 头文件与库），执行：

```bash
SYSROOT=/path/to/armhf-sysroot \
LIBGPHOTO2_SRC=/path/to/libgphoto2 \
bash libgphoto2/build-ptp2-nx1.sh ./drivers

SYSROOT=/path/to/armhf-sysroot \
bash adapter/build-adapters.sh ./drivers
```

---

## 三、拉取本机原厂文件并本地打包

### 快捷方式：一键拉取并打包（推荐）

在解压后的 `installer` 目录中运行（密码登录时去掉 `-IdentityFile`）：

```powershell
cd installer
.\Prepare-FromBox.ps1 `
  -BoxAddress <盒子IP> `
  -KnownHostsFile <known_hosts路径> `
  -IdentityFile <私钥路径>
```

脚本会从你的盒子读取 `as_core`、`/etc/init.d/as` 和原厂 camlib 到 `work-stock\`，自动完成校验与补丁，并生成可直接安装的 `dist\` 目录。

### 手动方式（适合已在 eMMC 挂载时拷好文件的情况）

```powershell
mkdir .\box-files\camlibs -Force

scp -o StrictHostKeyChecking=yes -o UserKnownHostsFile=<known_hosts> -i <key> `
  pi@<盒子IP>:/usr/local/astrostation/bin/as_core .\box-files\as_core

scp -o StrictHostKeyChecking=yes -o UserKnownHostsFile=<known_hosts> -i <key> `
  pi@<盒子IP>:/etc/init.d/as .\box-files\as

scp -o StrictHostKeyChecking=yes -o UserKnownHostsFile=<known_hosts> -i <key> `
  "pi@<盒子IP>:/usr/local/lib/arm-linux-gnueabihf/libgphoto2/2.5.32.1/*.so" .\box-files\camlibs\
```

再执行本地打包：

```powershell
python installer\prepare_bundle.py `
  --stock-core .\box-files\as_core `
  --stock-init .\box-files\as `
  --drivers-dir .\drivers `
  --stock-camlibs .\box-files\camlibs `
  --output .\installer\dist
```

---

## 四、安装、验证与永久确认

进入 `installer\dist` 目录打开 PowerShell（如系统禁止运行本地脚本，可仅对当前窗口执行 `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`）：

```powershell
cd installer\dist

# 统一设置连接参数（密码登录时删掉 IdentityFile 一行）
$conn = @{
  BoxAddress     = '10.0.10.1'
  KnownHostsFile = 'C:\Keys\stellavita_known_hosts'
  IdentityFile   = 'C:\Keys\stellavita_ed25519'
}
```

### 1. 检查兼容性（`Check`）

```powershell
.\Install-NX1.ps1 @conn -Action Check
```

此步骤为只读检查。确认返回内容中：
- `"phase": "ELIGIBLE"`
- `"selected_build"` 为 `old2036`、`new2036` 或 `custom`
- 记下输出的 `serial` 和 `core_sha256`

### 2. 安装并进入 10 分钟试运行（`Install`）

```powershell
$serial = '<上一步输出的 serial>'
$stock  = '<上一步输出的 core_sha256>'

.\Install-NX1.ps1 @conn -Action Install `
  -ApproveChange `
  -ConfirmSerial $serial `
  -ConfirmCoreSha256 $stock
```

安装完成后盒子会自动重启。如果终端提示连接断开或 SSH 返回 `255`，说明重启已经触发，**不要重复运行 `Install`**，等 40–60 秒后执行 `Status` 即可。

### 3. 查看状态并实拍测试（`Status`）

```powershell
.\Install-NX1.ps1 @conn -Action Status
```

看到 `"phase": "TRIAL"` 且 `seconds_remaining` 正常倒计时后，记下新输出的 `core_sha256`。确认 NX1 机内 **USB 连接已设为“远程访问”**、拍摄模式为 **M 档 B 门**、画质为 **RAW**，用 **USB 转 Micro-USB 3.0 数据线**接上盒子并开机，然后打开原厂手机 App 测试：
1. 选择并连接 `DSLR / Samsung NX1`；
2. 拍一张 2 秒曝光，确认照片自动下载并显示；
3. 打开星图界面，确认相机视野框正常出现。

### 4. 确认永久生效（`Commit`）

测试通过且仍在 10 分钟倒计时内时执行：

```powershell
$candidate = '<Status 输出的新 core_sha256>'

.\Install-NX1.ps1 @conn -Action Commit `
  -ApproveChange `
  -ConfirmSerial $serial `
  -ConfirmCoreSha256 $candidate

.\Install-NX1.ps1 @conn -Action Status
```

返回 `"phase": "COMMITTED"` 即表示自动回退已解除，之后每次正常开机都会保留 NX1 支持。如果 10 分钟内没有执行 `Commit`，盒子会自动还原原厂程序并重启。

---

## 五、一键还原回原厂（`Restore`）

安装器把原厂 `as_core` 和 `/etc/init.d/as` 完整保存在 `/var/lib/stellavita-nx1-update/slots/`。如需恢复原厂：

1. 停止拍摄并断开相机 USB；
2. 运行 `Status` 获取当前 `serial` 和 `core_sha256`；
3. 执行还原：
   ```powershell
   .\Install-NX1.ps1 @conn -Action Restore `
     -ApproveChange `
     -ConfirmSerial $serial `
     -ConfirmCoreSha256 $candidate
   ```

完成后盒子会自动换回原厂程序并重启。

---

## 六、官方固件升级后重新安装

官方 OTA 升级会覆盖 `as_core` 并恢复原厂程序。升级后如需重新启用 NX1 支持：

1. 将旧的安装记录目录移走归档：
   ```bash
   sudo mkdir -p /var/lib/stellavita-nx1-history
   sudo mv /var/lib/stellavita-nx1-pc42 /var/lib/stellavita-nx1-update /var/lib/stellavita-nx1-history/
   ```
2. 重新执行第三步的 `Prepare-FromBox.ps1`；
3. 重新执行第四步的 `Check` → `Install` → 试拍验证 → `Commit`。
