# 技术架构说明

本文说明本方案的三个核心模块如何协同工作，以及安装与回滚的安全机制。

---

## 1. 三层协同架构

```text
原厂手机 App (无需修改)
        │  gRPC
        ▼
StellaVita as_core  ◀── core-patcher/ 本地补丁：仅对 "Samsung NX1" 开启主机 B 门 + 返回 3.63 µm 像元尺寸
        │  /etc/init.d/as 注入 CAMLIBS=/opt/stellavita-nx1/camlibs
        ▼
┌────────────────────────────────────┐
│  adapter/ 隔离层 (RTLD_DEEPBIND)   │
├────────────────────────────────────┤
│ • nx1-only.so  ──▶ ptp2-nx1.so    (libgphoto2/ 私有 Samsung NX PTP 后端，仅接管 04e8:140c)
│ • stock-ptp.so ──▶ 盒子原厂 ptp2.so (屏蔽 NX1，其余品牌相机原样透传)
│ • 其余原厂 camlibs (*.so)
└────────────────────────────────────┘
```

### 1.1 `libgphoto2/`：Samsung NX1 私有 PTP/MTP 后端

- 基于上游 `libgphoto2`（commit `c657244`），在 `camlibs/ptp2/` 中独立实现 `samsung-nx.c` 及解析/SRW 边界校验头。
- 仅在 USB VID:PID 为 `04e8:140c`（Samsung NX1）时走三星私有操作码（`0x9201`–`0x9209`），支持 ISO 读写、主机计时 B 门曝光、曝光中 Stop 中断恢复，以及 RAW-only 模式下完整 `.SRW` 拉取。
- 详见 [`samsung-nx1-ptp-protocol.md`](./samsung-nx1-ptp-protocol.md)。

### 1.2 `adapter/`：与其他相机的完全隔离

- 原厂系统目录里的 `ptp2.so` 保持原样不动。
- `adapter.c` 编译为 `nx1-only.so` 与 `stock-ptp.so`，均通过 `dlopen(..., RTLD_NOW | RTLD_LOCAL | RTLD_DEEPBIND)` 隔离加载各自后端，并在加载前校验符号来源与能力列表，避免符号抢占或影响 Canon / Nikon / Sony 等原厂支持机型。

### 1.3 `core-patcher/`：自适应本地 ELF 补丁

- 通过特征指令与 `.rodata` 虚表唯一匹配，在目标盒子自己的 `as_core`（ARMv7 hard-float ELF）中定位三处入口，附加一个 4 KiB 只读可执行（`PT_LOAD` RX）段，写入两段精简 A32 汇编：
  - `predicates.S`：仅当相机型号名精确匹配 11 字节 `"Samsung NX1"` 时，开启主机 B 门路径；
  - `pixel35.S`：仅当相机型号名精确匹配 `"Samsung NX1"` 时，返回标称像元尺寸 `3.63 µm`，用于 App 星图视野框与 FITS `XPIXSZ` / `YPIXSZ` 元数据。
- 所有其他型号立即跳回原厂指令。补丁前强制检查 ELF 重定位表无重叠、匹配点唯一，不匹配直接拒绝。

---

## 2. 安装与防变砖机制

- **本地按机适配**：`Prepare-FromBox.ps1` 只读拉取目标盒子自己的 `as_core`、`/etc/init.d/as`、原厂 camlib 以及 `as_daemon` / `as.service` / 核心动态库哈希，在本地打补丁并生成绑定到该机器当前固件的安装目录。官方固件升级后，只需重新运行 `Prepare-FromBox.ps1` 与安装步骤即可重新适配。
- **保留 inode 的原子交换**：`portable37.py` 通过 `renameat2(RENAME_EXCHANGE)` 交换目标文件，将原厂文件完整保存在 `/var/lib/stellavita-nx1-update/slots/`，不触碰用户照片、Wi-Fi 与配置数据库。
- **10 分钟自动回退**：`pc42.py` 在安装重启后自动启动 `systemd` 10 分钟倒计时。验证通过后执行 `Commit` 解除定时回退并清理临时挂钩；超时未确认或中途异常重启，会自动还原原厂文件。
- **随时一键还原**：通过 `Install-NX1.ps1 -Action Restore` 校验备份后原子换回原厂程序并重启。
