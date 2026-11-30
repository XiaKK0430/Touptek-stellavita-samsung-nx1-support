# 为 StellaVita（CM4）配置 SSH 公钥

StellaVita 内部使用 **Raspberry Pi Compute Module 4（CM4）**，出厂系统已开启标准 SSH 服务并支持 `pi` 账号免密 `sudo`。首次使用前，通过树莓派官方 `rpiboot` 把 eMMC 挂载到电脑，写入自己的 SSH 公钥即可登录。

> **注意**：拆机短接 `nRPIBOOT` 触点可能影响保修。请在断电状态下操作，并在修改前先对整块 eMMC 做好备份。

---

## 参考资料

- 载板与 `nRPIBOOT` 触点位置：[`open-astro/openastro-touptek-stellavita`](https://github.com/open-astro/openastro-touptek-stellavita)
- 树莓派官方 USB 挂载工具：[`raspberrypi/usbboot`](https://github.com/raspberrypi/usbboot)

---

## 步骤

### 1. 在电脑上生成 SSH 密钥

```powershell
mkdir C:\Keys -Force
ssh-keygen -t ed25519 -f C:\Keys\stellavita_ed25519 -C "stellavita"
```

私钥留在 `C:\Keys\stellavita_ed25519`，只需把公钥 `stellavita_ed25519.pub` 写入盒子。

### 2. 用 `rpiboot` 挂载盒子 eMMC

1. 断开盒子电源与相机 USB。
2. 参照 [`open-astro/openastro-touptek-stellavita`](https://github.com/open-astro/openastro-touptek-stellavita) 短接载板上的 `nRPIBOOT` 触点。
3. 用数据线连接电脑与盒子的 USB 刷机口并通电，电脑会识别到 `BCM2711 Boot`。
4. 运行树莓派官方 `rpiboot -d mass-storage-gadget64`，系统会将盒子 eMMC 识别为外部磁盘。
5. 建议先只读备份整块 eMMC 镜像。

### 3. 写入公钥并读取主机指纹

在 Linux 或 Windows WSL2（管理员 PowerShell 中运行 `wsl --mount \\.\PHYSICALDRIVE<N> --bare`）下挂载 eMMC 的第 2 分区（`ext4` 根分区，先用 `lsblk` 确认盘符）：

```bash
sudo mkdir -p /mnt/sv-root
sudo mount -t ext4 -o rw,nosuid,nodev,noexec /dev/sdX2 /mnt/sv-root

# 写入自己的公钥（uid/gid 1000 为 pi）
sudo mkdir -p -m 700 /mnt/sv-root/home/pi/.ssh
sudo chown 1000:1000 /mnt/sv-root/home/pi/.ssh
cat /path/to/stellavita_ed25519.pub | sudo tee /mnt/sv-root/home/pi/.ssh/authorized_keys >/dev/null
sudo chmod 600 /mnt/sv-root/home/pi/.ssh/authorized_keys
sudo chown 1000:1000 /mnt/sv-root/home/pi/.ssh/authorized_keys

# 查看盒子主机公钥，用来写 known_hosts
cat /mnt/sv-root/etc/ssh/ssh_host_ed25519_key.pub

sync
sudo umount /mnt/sv-root
```

把上面输出的 `ssh-ed25519 AAAA...` 加上盒子 IP 保存为 `C:\Keys\stellavita_known_hosts`：

```text
<盒子IP> ssh-ed25519 AAAA...你的盒子主机公钥...
```

### 4. 撤掉短接并测试登录

断电后**移除 `nRPIBOOT` 短接**并装回外壳，正常开机连网后在 PowerShell 测试：

```powershell
ssh -F NUL -i C:\Keys\stellavita_ed25519 `
  -o StrictHostKeyChecking=yes `
  -o UserKnownHostsFile=C:\Keys\stellavita_known_hosts `
  pi@<盒子IP> "sudo -n true && echo OK"
```

输出 `OK` 后，继续按 [`install-guide.md`](./install-guide.md) 执行打包与安装。
