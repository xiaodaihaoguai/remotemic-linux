# RC003 真机探测报告 (Phase 0)

> 生成时间: 2026-12-16 23:35
> 设备: 小米蓝牙语音遥控器 2 Pro (RC003) @ Ubuntu 22.04.5 LTS / GNOME 42 / X11
> 蓝牙: Intel BT 5.2 (BlueZ 5.64), 遥控器地址 `XX:XX:XX:XX:XX:XX` (VID 2717, Xiaomi)

## 1. 设备身份

| 项目 | 值 |
|---|---|
| 型号 (0x2A24) | `RC003` |
| 固件 (0x2A26) | `2671` |
| 厂商 (0x2A29) | `MIOM` |
| 电量 (0x2A19) | 89% (0x59) |
| 电量状态 (0x2BED) | `00 41 00` (支持 notify) |
| HID 输入设备 | `/dev/input/event29` 「小米蓝牙语音遥控器」 phys=`XX:XX:XX:XX:XX:XX` |
| evdev 权限 | udev 规则 `99-mi-rc-input.rules` (plugdev 可读, 免重登) |

## 2. GATT 服务清单 (7 个服务)

| 服务 | UUID | 用途 |
|---|---|---|
| Device Information | 0x180A | 身份识别 (0x2A24/0x2A26/0x2A29) |
| Battery | 0x180F | 电量 (0x2A19/0x2BED) |
| **ATVV 语音** | `AB5E0001-5A21-4F05-BC7D-AF01F617B664` | 语音主服务 (见 §3) |
| Nordic DFU | 0xFE59 | OTA 升级 (不使用) |
| Vendor | 0x01BF | 仅 write 特征 (用途不明) |
| Vendor | `8A7A0001-2C42-C2A2-0F36-41928C259B78` | 4 个 notify 特征 (按键期间无流量, 用途不明) |
| GAP | 0x1801 | 标准 |

## 3. ATVV 语音协议 (实测验证)

```
service   AB5E0001
transmit  AB5E0002  write          host -> remote
audio     AB5E0003  notify         remote -> host (120B 帧)
control   AB5E0004  notify         remote -> host (控制包)
```

**实测会话流程 (遥控器主动发起, 无需 HID 参与):**

1. 连接后写能力查询 `0A 01 00 00 03 03` → control 收到 `0B` 能力应答
   - 实测解析陷阱: v1 协议下 codecs 字节为 `00` 时, **真实 codec 位在 interaction 字节** (bytes[4])
   - 本次协商: version=`0x0100`, frame=`120B`
2. 按住语音键 → control 收到 **`04 03 02 01`** (opcode=0x04, interaction=0x03, codec=0x02→16kHz, sid=1)
   - 遥控器直接开流, 未发 0x08 (0x08 分支保留兼容)
3. 音频帧: 每帧 **120 字节 = 240 个 IMA ADPCM nibble = 240 样本 = 15ms @ 16kHz**
   - 高半字节优先 (high-nibble-first), 解码器状态跨帧保持
   - **实测 131 帧 = 31440 样本 = 1.965s, 与按住时长分毫不差**
   - 帧间有 `0A` SYNC 包 (携带 predictor/stepIndex 用于重同步, 本次未出现)
4. 松开语音键 → control 收到 **`00 02`** (opcode=0x00, reason=0x02=release; 0x08=remote timeout)
   - host 回 **`0D <sid>`** (MIC_CLOSE)
5. 16kHz 单声道 PCM 解码结果: RMS ≈ -29 dBFS, 峰值 0 dBFS (信号偏热, 建议默认加 ≤-6dB 衰减或软件限幅)

**其他控制包:** `0C 00` = MIC_OPEN (host 主动开麦), `0E <sid>` = MIC_EXTEND (v1)。

## 4. 13 键 evdev 映射 (实测, 全部走 BR/EDR HID)

| 物理键 | evdev 键名 | code | 备注 |
|---|---|---|---|
| 上 | KEY_UP | 103 | |
| 下 | KEY_DOWN | 108 | |
| 左 | KEY_LEFT | 105 | |
| 右 | KEY_RIGHT | 106 | |
| OK | KEY_ENTER | 28 | |
| 返回 | **KEY_BACK** | 158 | Linux 原生支持 (Windows 缺失键) |
| 主页 | KEY_HOME | 102 | |
| 菜单 | KEY_COMPOSE | 127 | |
| 音量+ | KEY_VOLUMEUP | 115 | |
| 音量- | KEY_VOLUMEDOWN | 114 | |
| 电源 | KEY_POWER | 116 | |
| TV | KEY_GRAVE | 41 | 与菜单键不同码 (定向复测确认) |
| 语音键 | **KEY_F5** | 63 | 与 macOS 的 F5→Fn 发现一致 |

- **按键不走 BLE**: 订阅全部 11 个 notify 特征后按键, 只有电量通知 (每次按键触发一次 0x2A19 上报), 无任何按键数据。
- 返回键无需 Windows 的 Frida 方案 — Linux hid-generic 直接翻译。

## 5. 连接行为关键结论 (daemon 设计依据)

1. **RC003 仅在 BR/EDR 断开时广播 LE。** HID 连接建立后 LE 广播停止, 但**已建立的 LE 连接不受影响**。
2. **双通道共存已验证**: LE GATT 保持连接期间, HID 键事件 (evdev) 与 BLE 电量/语音通知同时流动。
3. 连接建立顺序: 断开/取消信任 → 遥控器广播 LE (`MI RC`) → bleak 连 GATT → 恢复信任 → HID 自动重连 (可保持 LE)。
4. 遥控器空闲会休眠: 按键唤醒 (每次唤醒伴随电量上报)。
5. **HID 重连时 evdev 节点会消失并重建** (可能换编号), daemon 必须监听设备热插拔, 不能缓存 fd。
6. 电量 0x2A19 支持 notify, 按键自动触发上报 — 电量监控零成本。

## 6. Phase 0 交付物

- `docs/probe/gatt_C0-5D-39-F9-F3-26.json` — GATT 全量 dump
- `docs/probe/voice_test_1_*.wav` — 16kHz 解码人声样本 (第 2 个含重复段, 探针 bug 已修)
- `docs/probe/voice_raw_*.bin` — 原始 ADPCM 帧
- `scripts/probe_rc003.py` — 可复用的 scan/gatt/voice/keys 探针 (bug 已修)
- `scripts/setup_ubuntu.sh` / `scripts/pair_rc003.sh` — 环境与配对脚本
- `references/` — 三个参考仓库 (open-voice-bridge, RcHarness, remote-mic-app)
