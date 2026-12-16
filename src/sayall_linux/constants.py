"""RC003 实测协议常量 (2026-12-16 真机验证, 报告见 docs/probe/REPORT.md)。

来源: 参考实现 HD838A/remote-mic-app (GPL-3.0) 的协议定义 + 本机实测修正。
"""
from __future__ import annotations

# ── ATVV GATT (BLE 语音通道) ─────────────────────────────────────────────
ATVV_SERVICE_UUID = "ab5e0001-5a21-4f05-bc7d-af01f617b664"
ATVV_TRANSMIT_UUID = "ab5e0002-5a21-4f05-bc7d-af01f617b664"  # host -> remote
ATVV_AUDIO_UUID = "ab5e0003-5a21-4f05-bc7d-af01f617b664"     # remote -> host (notify)
ATVV_CONTROL_UUID = "ab5e0004-5a21-4f05-bc7d-af01f617b664"   # remote -> host (notify)

# 身份/电量 (BLE)
DEVICE_INFO_SERVICE_UUID = "0000180a-0000-1000-8000-00805f9b34fb"
MODEL_NUMBER_UUID = "00002a24-0000-1000-8000-00805f9b34fb"
FIRMWARE_UUID = "00002a26-0000-1000-8000-00805f9b34fb"
BATTERY_SERVICE_UUID = "0000180f-0000-1000-8000-00805f9b34fb"
BATTERY_LEVEL_UUID = "00002a19-0000-1000-8000-00805f9b34fb"
BATTERY_STATUS_UUID = "00002bed-0000-1000-8000-00805f9b34fb"

# ── ATVV 控制包 ───────────────────────────────────────────────────────────
GET_CAPABILITIES = bytes([0x0A, 0x01, 0x00, 0x00, 0x03, 0x03])
OP_CAPS = 0x0B        # 能力应答 (remote -> host)
OP_MIC_OPEN_REQ = 0x08  # 遥控器请求开麦 (兼容分支, RC003 实测不依赖)
OP_STREAM_START = 0x04  # 流开始 [04, interaction, codec, sid]
OP_STREAM_STOP = 0x00   # 流结束 [00, reason]  reason: 0x08=遥控器超时, 其余=松手
OP_SYNC = 0x0A        # ADPCM 重同步 [0A, ?, ?, ?, pred_hi, pred_lo, step]

CODEC_16KHZ = 0x02
CODEC_8KHZ = 0x01

# 默认帧: 120 字节 = 240 个 4-bit nibble = 240 样本 @ 16kHz = 15ms
DEFAULT_FRAME_SIZE = 120
SAMPLE_RATE_16K = 16000

# ── HID 按键 (BR/EDR evdev, 13 键实测) ────────────────────────────────────
# 物理逻辑键名 -> evdev 键名
KEY_MAP = {
    "up": "KEY_UP",
    "down": "KEY_DOWN",
    "left": "KEY_LEFT",
    "right": "KEY_RIGHT",
    "ok": "KEY_ENTER",
    "back": "KEY_BACK",
    "home": "KEY_HOME",
    "menu": "KEY_COMPOSE",
    "volume_up": "KEY_VOLUMEUP",
    "volume_down": "KEY_VOLUMEDOWN",
    "power": "KEY_POWER",
    "tv": "KEY_GRAVE",
    "voice": "KEY_F5",
}

# 设备广播名提示 (LE 广播名实测为 "MI RC")
NAME_HINTS = ("MI RC", "小米蓝牙语音遥控器", "Xiaomi Bluetooth Remote 2 Pro")
ACCEPTED_MODELS = ("RC003", "RC003-MS")
