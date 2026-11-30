# Samsung NX1 私有 PTP/MTP 协议笔记

本文档总结通过 USB 抓包与实机验证整理出的 Samsung NX1（USB VID:PID `04e8:140c`）私有 PTP/MTP 控制接口，对应源码位于 [`libgphoto2/camlibs/ptp2/samsung-nx.c`](../libgphoto2/camlibs/ptp2/samsung-nx.c)。

---

## 1. 识别信息

- **USB Vendor ID**：`0x04e8`（Samsung）
- **USB Product ID**：`0x140c`（Samsung NX1）
- **libgphoto2 内部映射**：由于 `device-flags.h` 32 位标志位已占满，项目通过内部厂商标识 `PTP_VENDOR_SAMSUNG` 配合标准能力位 `PTP_CAP` / `PTP_CAP_PREVIEW` 分流到 Samsung NX 路径，避免侵占共享标志位。

---

## 2. 私有操作码一览

| 操作码 | 方向 | 用途说明 |
| --- | --- | --- |
| `0x9201` | GET | 读取相机状态块（事件、当前模式、曝光/保存状态） |
| `0x9202` | GET | 读取实时取景（LiveView）帧数据 |
| `0x9203` | GET | 读取三星私有属性（按属性 ID 查询） |
| `0x9204` | SET | 写入三星私有属性（如 ISO 等参数，支持 u8/u16/u32 及字符串） |
| `0x9205` | NO DATA | 快门状态控制（半按对焦、全按触发、B 门按下/松开） |
| `0x9207` | GET | 获取最新拍摄完成的图像路径信息 |
| `0x9208` | GET | 拉取捕获图像数据（RAW-only 下为完整 SRW 文件） |
| `0x9209` | NO DATA | 确认捕获数据已接收（ACK） |

---

## 3. 关键工作流程

### ISO 读写

- 绕过通用 PTP `0x500F` 处理路径，改由 `ptp_samsung_nx_get_iso` / `ptp_samsung_nx_set_iso` 读写私有属性，并对传入 ISO 值做严格范围和离散档位校验，防止无效值导致相机进入异常状态。

### 主机计时 B 门曝光与中断（Stop）

1. 通过 `camera_samsung_nx_bulb(camera, 1, context)` 发送快门按下状态，开始曝光；
2. 曝光期间由上位机（StellaVita Core）负责计时；
3. 到达设定时长或用户点击 Stop 时，调用 `camera_samsung_nx_bulb(camera, 0, context)` 释放快门；
4. 通过有界轮询等待相机写完并报告新图像就绪，避免无限阻塞或提前读空。

### RAW-only 与 SRW 边界校验

当相机设置为 **RAW-only** 时，三星私有传输接口直接返回 `.SRW` 数据。为避免在相机尚未写完或传输截断时把残缺数据交给上层：

- [`samsung-nx-srw-bounds.h`](../libgphoto2/camlibs/ptp2/samsung-nx-srw-bounds.h) 对缓冲区的经典 TIFF（II/MM）IFD 链、SubIFD/Exif/GPS 指针、JPEG 缩略图跨度、14-bit Samsung 32773 压缩 RAW strip 偏移及 2×2 CFA 元数据进行保守边界检查；
- 校验只做“已声明区间均落在当前缓冲区内且无矛盾”的准入保护，一旦发现截断或结构异常立即失败返回，避免损坏后续解码。

---

## 4. 已知现象

- StellaVita Core 在下载完 `.SRW` 并转为 `.fits` 后，会尝试删除相机端临时文件（日志中可能出现 `delete file //SAM_xxxx.SRW from camera failed`），该现象不会影响 FITS 生成、预览显示或后续连续拍摄，照片原件会继续保留在相机存储卡中。
- 实测 NX1 有效分辨率为 `6480×4320`，Bayer 排列为 `GRBG`，标称像元尺寸 `3.63 µm`。
