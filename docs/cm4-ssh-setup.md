# 为 CM4 架构的 StellaVita 配置本机 SSH 公钥（基于官方 rpiboot）

图谱 StellaVita 内部采用 **Raspberry Pi Compute Module 4（CM4）** 与载板设计，出厂固件默认已带标准 Raspberry Pi OS 的 SSH 服务与 `pi` 账号的免密 `sudo`，但默认没有写入你的 SSH 公钥。

如果你还没有该设备的 SSH 登录权限，可以通过树莓派官方的 CM4 USB 启动工具（`rpiboot`）挂载自己盒子的 eMMC，写入**你自己生成的 SSH 公钥**并读取主机指纹。整个过程不改系统密码、不改 `sudoers`、不改 `sshd_config`，随时删除 `/home/pi/.ssh/authorized_keys` 即可恢复原状。

> **风险提示**：此步骤需要拆开设备外壳并短接 CM4 载板上的 `nRPIBOOT` 触点，属于对自有硬件的底层维护操作，可能影响官方保修。请务必在断电防静电条件下操作，并在写入任何文件之前先对整块 eMMC 做完整备份。

---

## 参考上游开源资料

- **载板布局与 `nRPIBOOT` 位置**：[`open-astro/openastro-touptek-stellavita`](https://github.com/open-astro/openastro-touptek-stellavita)（开源社区整理的 StellaVita CM4 载板硬件说明）
- **树莓派官方 USB 挂载工具**：[`raspberrypi/usbboot`](https://github.com/raspberrypi/usbboot)（官方 `rpiboot` 与 `mass-storage-gadget64`）

---

## 操作步骤

### 第 1 步：准备本地 SSH 密钥对

在你的电脑上生成一对全新的、仅用于维护这台盒子的 Ed25519 密钥（私钥永远留在自己电脑上，只把 `.pub` 公钥写入盒子）：

```powershell
mkdir C:\Keys -Force
ssh-keygen -t ed25519 -f C:\Keys\stellavita_ed25519 -C "stellavita-owner"
```

生成后会得到：
- 私钥：`C:\Keys\stellavita_ed25519`（妥善保管，勿上传或分享）
- 公钥：`C:\Keys\stellavita_ed25519.pub`

### 第 2 步：通过官方 `rpiboot` 将 CM4 eMMC 挂载到电脑

1. 断开盒子 12V 电源与所有相机 USB。
2. 参照 [`open-astro/openastro-touptek-stellavita`](https://github.com/open-astro/openastro-touptek-stellavita) 的硬件说明，定位 `Astro_Station_V101`（或对应版本）载板上的 CM4 `nRPIBOOT` 启动选择触点并短接。
3. 使用数据线连接电脑与盒子的 USB 刷机口，再接通电源；电脑设备管理器应识别到 `BCM2711 Boot`（USB `0A5C:2711`）。
4. 运行树莓派官方 [`raspberrypi/usbboot`](https://github.com/raspberrypi/usbboot) 的 `rpiboot` 加载 `mass-storage-gadget64`（例如 Windows 下安装官方 `usbboot` 后运行 `rpiboot -d mass-storage-gadget64`），等待系统把盒子的 eMMC 识别为一块外部磁盘。
5. **强烈建议先完整备份整块 eMMC 镜像**（只读方式导出），以备万一。

### 第 3 步：挂载 Linux 根分区、写入自己的公钥并顺手拷出原厂文件

StellaVita 的系统根分区是 Linux `ext4`（eMMC 第 2 分区），建议在 **Linux 主机** 或 **Windows WSL2**（管理员 PowerShell 中用 `wsl --mount \\.\PHYSICALDRIVE<N> --bare` 将磁盘直通给 WSL2）下挂载读写。

以 Linux / WSL2 中设备为 `/dev/sdX`（请先用 `lsblk` 核对容量约 29 GiB、含 `boot` + `rootfs` 两个分区的设备名，切勿选错系统盘）为例：

```bash
sudo mkdir -p /mnt/sv-root
sudo mount -t ext4 -o rw,nosuid,nodev,noexec /dev/sdX2 /mnt/sv-root

# 1. 仅写入你自己的公钥（uid/gid 1000 对应 pi 用户）
sudo mkdir -p -m 700 /mnt/sv-root/home/pi/.ssh
sudo chown 1000:1000 /mnt/sv-root/home/pi/.ssh
cat /path/to/stellavita_ed25519.pub | sudo tee /mnt/sv-root/home/pi/.ssh/authorized_keys >/dev/null
sudo chmod 600 /mnt/sv-root/home/pi/.ssh/authorized_keys
sudo chown 1000:1000 /mnt/sv-root/home/pi/.ssh/authorized_keys

# 2. 读取盒子原厂 SSH 主机公钥，用来离线构造可信 known_hosts
cat /mnt/sv-root/etc/ssh/ssh_host_ed25519_key.pub

# 3. 顺手拷出本地打包需要的原厂基础文件（避免之后再 scp）
mkdir -p ./box-files/camlibs
cp /mnt/sv-root/usr/local/astrostation/bin/as_core ./box-files/as_core
cp /mnt/sv-root/etc/init.d/as ./box-files/as
cp /mnt/sv-root/usr/local/lib/arm-linux-gnueabihf/libgphoto2/2.5.32.1/*.so ./box-files/camlibs/

# 4. 刷盘并安全卸载
sync
sudo umount /mnt/sv-root
```

如果使用 Windows，把第 2 步输出的 `ssh-ed25519 AAAA...` 整行加上盒子 IP（或自定义别名），保存为 `C:\Keys\stellavita_known_hosts`：

```text
<盒子IP> ssh-ed25519 AAAA...你的盒子主机公钥...
```

### 第 4 步：撤掉短接并验证 SSH 登录

1. 断开电源与 USB，**移除 `nRPIBOOT` 短接**，装回外壳。
2. 正常给盒子接通 12V 供电启动，待手机或电脑连上盒子所在局域网后，在 Windows PowerShell 测试 SSH 与免密 `sudo`：

```powershell
ssh -F NUL -i C:\Keys\stellavita_ed25519 `
  -o StrictHostKeyChecking=yes `
  -o UserKnownHostsFile=C:\Keys\stellavita_known_hosts `
  pi@<盒子IP> "sudo -n true && echo SSH_AND_SUDO_OK"
```

看到 `SSH_AND_SUDO_OK` 后，即可直接回到 [`install-guide.md`](./install-guide.md) 执行本地打包与安全安装。
