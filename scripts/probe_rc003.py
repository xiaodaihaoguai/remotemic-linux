#!/usr/bin/env python3
"""小米蓝牙语音遥控器 2 Pro (RC003) 真机探测工具 — Phase 0

子命令:
  scan            BLE 扫描, 列出候选遥控器设备 (15 秒)
  gatt <MAC>      连接并 dump 全部 GATT 服务/特征, 读取型号(0x2A24)/固件/电量
  voice <MAC>     ATVV 语音会话实测: 能力协商 -> 按住语音键录音 -> 解码 WAV
  keys            列出 /dev/input 设备并交互式采集 13 个物理按键

协议常量来源 (参考实现, 均 GPL-3.0 / 公开资料):
  - ATVV 服务 UUID / 握手 / ADPCM 解码: 开源参考实现 HD838A/remote-mic-app (GPL-3.0)
  - 会话与看门狗细节: tokenzz-vip/RcHarness, nijez/open-voice-bridge

用法示例:
  .venv/bin/python scripts/probe_rc003.py scan
  .venv/bin/python scripts/probe_rc003.py gatt  C0:5D:39:xx:xx:xx
  .venv/bin/python scripts/probe_rc003.py voice C0:5D:39:xx:xx:xx
  .venv/bin/python scripts/probe_rc003.py keys
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import wave
from datetime import datetime
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
PROBE_DIR = REPO_ROOT / "docs" / "probe"

# ──────────────────────────────────────────────────────────────────────────
# ATVV 协议常量 (Xiaomi RC001/RC003)
# ──────────────────────────────────────────────────────────────────────────
ATVV_SERVICE_UUID = "AB5E0001-5A21-4F05-BC7D-AF01F617B664"
ATVV_TRANSMIT_UUID = "AB5E0002-5A21-4F05-BC7D-AF01F617B664"  # host -> remote (write)
ATVV_AUDIO_UUID = "AB5E0003-5A21-4F05-BC7D-AF01F617B664"     # remote -> host (notify)
ATVV_CONTROL_UUID = "AB5E0004-5A21-4F05-BC7D-AF01F617B664"   # remote -> host (notify)

GET_CAPABILITIES = bytes([0x0A, 0x01, 0x00, 0x00, 0x03, 0x03])

# 遥控器常见广播名 (配对前扫描匹配用)
REMOTE_NAME_HINTS = ("MI RC", "小米", "Xiaomi", "RC003", "遥控器", "Remote")

# ──────────────────────────────────────────────────────────────────────────
# IMA/DVI ADPCM 解码器 (16 kHz, high-nibble-first; RC003 固件行为)
# ──────────────────────────────────────────────────────────────────────────
_STEP_TABLE = [
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31,
    34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130,
    143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449,
    494, 544, 598, 658, 724, 796, 876, 963, 1060, 1166, 1282, 1411,
    1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026,
    4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442,
    11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623,
    27086, 29794, 32767,
]
_INDEX_TABLE = [-1, -1, -1, -1, 2, 4, 6, 8]


class IMAADPCMDecoder:
    """与参考实现 (HD838A/remote-mic-app) 一致的 IMA ADPCM 解码器; 状态跨帧保持, sync 包重置。"""

    def __init__(self) -> None:
        self.predictor = 0
        self.step_index = 0
        self.samples: list[int] = []

    def reset(self, predictor: int = 0, step_index: int = 0) -> None:
        self.predictor = max(-32768, min(32767, predictor))
        self.step_index = max(0, min(88, step_index))
        self.samples.clear()

    def decode(self, data: bytes) -> None:
        for byte in data:
            self._nibble(byte >> 4)
            self._nibble(byte & 0x0F)

    def _nibble(self, nibble: int) -> None:
        step = _STEP_TABLE[self.step_index]
        diff = step >> 3
        if nibble & 1:
            diff += step >> 2
        if nibble & 2:
            diff += step >> 1
        if nibble & 4:
            diff += step
        if nibble & 8:
            self.predictor -= diff
        else:
            self.predictor += diff
        self.predictor = max(-32768, min(32767, self.predictor))
        self.step_index = max(0, min(88, self.step_index + _INDEX_TABLE[nibble & 7]))
        self.samples.append(self.predictor)

    def as_int16(self) -> np.ndarray:
        return np.array(self.samples, dtype=np.int16)


def smooth_11x( samples: np.ndarray) -> np.ndarray:
    """[1,2,1]/4 平滑 (参考实现的默认后处理), 保留首尾。"""
    out = samples.astype(np.int64).copy()
    if samples.size >= 3:
        core = (samples[:-2].astype(np.int64) + 2 * samples[1:-1].astype(np.int64)
                + samples[2:].astype(np.int64)) >> 2
        out[1:-1] = core
    return out.astype(np.int16)


def write_wav(path: Path, pcm: np.ndarray, rate: int = 16000) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm.tobytes())


# ──────────────────────────────────────────────────────────────────────────
# 公共工具
# ──────────────────────────────────────────────────────────────────────────
def log(msg: str) -> None:
    print(f"[probe] {msg}", flush=True)


def ts() -> str:
    return datetime.now().strftime("%H:%M:%S.%f")[:-3]


def looks_like_remote(name: str | None) -> bool:
    if not name:
        return False
    return any(h in name for h in REMOTE_NAME_HINTS)


# ──────────────────────────────────────────────────────────────────────────
# 子命令: scan
# ──────────────────────────────────────────────────────────────────────────
async def cmd_scan(_args: argparse.Namespace) -> int:
    from bleak import BleakScanner

    log("开始扫描 15 秒 (请把遥控器置于配对模式: 同时长按 主页+菜单 3 秒)...")
    found: dict[str, tuple[str, str]] = {}

    def _cb(device, adv):
        if device.address not in found:
            found[device.address] = (device.name or "", str(adv.rssi))

    scanner = BleakScanner(detection_callback=_cb)
    await scanner.start()
    await asyncio.sleep(15)
    await scanner.stop()

    if not found:
        log("未发现任何 BLE 设备。请确认遥控器在配对模式、蓝牙已开启。")
        return 1

    remotes = {a: v for a, v in found.items() if looks_like_remote(v[0])}
    log(f"共发现 {len(found)} 个设备, 其中疑似遥控器 {len(remotes)} 个:")
    for addr, (name, rssi) in found.items():
        mark = "  <== 疑似遥控器" if addr in remotes else ""
        print(f"  {addr}  rssi={rssi:>4}  name={name!r}{mark}")

    if remotes:
        print()
        log("下一步: .venv/bin/python scripts/probe_rc003.py gatt <MAC>")
    else:
        log("没有匹配遥控器名字的设备 (部分遥控器广播名为空, 可对上面无名字的设备直接试 gatt)。")
    return 0


# ──────────────────────────────────────────────────────────────────────────
# 子命令: gatt
# ──────────────────────────────────────────────────────────────────────────
async def cmd_gatt(args: argparse.Namespace) -> int:
    from bleak import BleakClient

    mac = args.mac.upper()
    PROBE_DIR.mkdir(parents=True, exist_ok=True)
    log(f"连接 {mac} (超时 15s)...")
    client = BleakClient(mac, timeout=15.0)
    await client.connect()
    if not client.is_connected:
        log("连接失败。请确认已配对、遥控器已唤醒 (按任意键)。")
        return 1

    report: dict = {"address": mac, "name": client.services is None and None, "services": []}
    log(f"已连接: name={mac}")
    for service in client.services:
        svc = {
            "handle": service.handle,
            "uuid": service.uuid,
            "description": service.description,
            "chars": [],
        }
        for ch in service.characteristics:
            svc["chars"].append({
                "handle": ch.handle,
                "uuid": ch.uuid,
                "props": ch.properties,
                "desc": ch.description,
            })
        report["services"].append(svc)

    # 关键身份与电量读取
    def _find(uuid: str):
        for svc in client.services:
            for ch in svc.characteristics:
                if ch.uuid.lower() == uuid.lower():
                    return ch
        return None

    reads: dict = {}
    for label, uuid in [
        ("model_number_2A24", "00002A24-0000-1000-8000-00805F9B34FB"),
        ("firmware_2A26", "00002A26-0000-1000-8000-00805F9B34FB"),
        ("mfg_name_2A29", "00002A29-0000-1000-8000-00805F9B34FB"),
        ("battery_level_2A19", "00002A19-0000-1000-8000-00805F9B34FB"),
        ("battery_status_2BED", "00002BED-0000-1000-8000-00805F9B34FB"),
    ]:
        ch = _find(uuid)
        if ch is None:
            continue
        try:
            if "read" in ch.properties:
                val = await client.read_gatt_char(ch)
                reads[label] = {"hex": val.hex(), "text": _safe_text(val)}
        except Exception as exc:  # noqa: BLE001
            reads[label] = {"error": str(exc)}

    report["reads"] = reads
    out = PROBE_DIR / f"gatt_{mac.replace(':', '-')}.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False))

    print()
    log(f"GATT 服务 {len(report['services'])} 个:")
    for svc in report["services"]:
        print(f"  svc[{svc['handle']:>3}] {svc['uuid']}  ({svc['description']})")
        for ch in svc["chars"]:
            print(f"     char[{ch['handle']:>3}] {ch['uuid']}  props={ch['props']}")
    print()
    log("关键读取:")
    for k, v in reads.items():
        print(f"  {k}: {v}")
    log(f"完整报告已写入 {out}")
    await client.disconnect()
    return 0


def _safe_text(data: bytes) -> str:
    try:
        txt = data.decode("utf-8").strip()
        return txt if txt.isprintable() else repr(data)
    except UnicodeDecodeError:
        return repr(data)


# ──────────────────────────────────────────────────────────────────────────
# 子命令: voice (ATVV 语音会话实测)
# ──────────────────────────────────────────────────────────────────────────
async def cmd_voice(args: argparse.Namespace) -> int:
    from bleak import BleakClient

    mac = args.mac.upper()
    PROBE_DIR.mkdir(parents=True, exist_ok=True)

    control_q: asyncio.Queue[bytes] = asyncio.Queue()
    audio_q: asyncio.Queue[bytes] = asyncio.Queue()
    transmit_ch = None
    session = {"caps": None, "streaming": False, "stop": False,
               "raw_audio": [], "sid": 0, "remote_open": False}

    def on_control(_ch, data: bytearray):
        control_q.put_nowait(bytes(data))

    def on_audio(_ch, data: bytearray):
        if session["streaming"]:
            session["raw_audio"].append(bytes(data))

    log(f"连接 {mac}...")
    client = BleakClient(mac, timeout=15.0)
    await client.connect()
    log("已连接, 发现 ATVV 服务...")

    for service in client.services:
        if service.uuid.lower() == ATVV_SERVICE_UUID.lower():
            for ch in service.characteristics:
                if ch.uuid.lower() == ATVV_TRANSMIT_UUID.lower():
                    transmit_ch = ch
                elif ch.uuid.lower() == ATVV_CONTROL_UUID.lower():
                    await client.start_notify(ch, on_control)
                elif ch.uuid.lower() == ATVV_AUDIO_UUID.lower():
                    await client.start_notify(ch, on_audio)
    if transmit_ch is None:
        log("未找到 ATVV transmit 特征, 请先运行 gatt 子命令确认服务。")
        await client.disconnect()
        return 1
    log("已订阅 control/audio 通知, 发送能力查询...")
    await client.write_gatt_char(transmit_ch, GET_CAPABILITIES)

    # 等 0x0B 能力应答 (最长 5s)
    caps = None
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            pkt = await asyncio.wait_for(control_q.get(), timeout=deadline - time.monotonic())
        except asyncio.TimeoutError:
            break
        if pkt and pkt[0] == 0x0B:
            caps = parse_caps(pkt)
            session["caps"] = caps
            break
        if pkt and pkt[0] == 0x08:
            session["remote_open"] = True
    if caps is None:
        log("未收到能力应答 (0x0B)。")
        await client.disconnect()
        return 1
    log(f"能力协商完成: version=0x{caps['version']:04X} codec={caps['selected_codec']} "
        f"frame={caps['frame_size']}B sample_rate={caps['sample_rate']}Hz")
    if caps["sample_rate"] != 16000:
        log(f"注意: 声明的采样率 {caps['sample_rate']} 不是 16k, 解码可能异常。")

    decoder = IMAADPCMDecoder()

    async def _control_loop():
        """处理控制包: 0x08 远程开麦请求 / 0x04 流开始 / 0x00 流结束 / 0x0A 同步。"""
        while True:
            pkt = await control_q.get()
            op = pkt[0] if pkt else None
            if op == 0x08:  # 遥控器请求开麦 (用户按住语音键)
                if not session["streaming"] and caps["version"] >= 0x0100:
                    await client.write_gatt_char(transmit_ch, bytes([0x0C, 0x00]))
                    log(f"{ts()} 收到 MIC_OPEN 请求, 已回 0x0C 开麦")
            elif op == 0x04:  # 流开始 [0x04, interaction, codec, sid]
                session["streaming"] = True
                session["stop"] = False
                session["raw_audio"] = []
                session["sid"] = pkt[3] if len(pkt) >= 4 else 0
                decoder.reset()
                log(f"{ts()} 音频流开始 sid={session['sid']} pkt={pkt.hex()}")
            elif op == 0x00:  # 流结束 [0x00, reason]
                if session["streaming"]:
                    session["streaming"] = False
                    session["stop"] = True
                    reason = "remote_timeout" if len(pkt) > 1 and pkt[1] == 0x08 else "release"
                    log(f"{ts()} 音频流结束 reason={reason} pkt={pkt.hex()}")
                    if caps["version"] >= 0x0100:
                        await client.write_gatt_char(transmit_ch, bytes([0x0D, session["sid"]]))
                        log(f"{ts()} 已回 MIC_CLOSE (sid={session['sid']})")
            elif op == 0x0A:  # 同步: 重置 ADPCM 预测器
                if len(pkt) >= 7:
                    pred = int.from_bytes(pkt[4:6], "big", signed=True)
                    decoder.reset(pred, pkt[6])
                    log(f"{ts()} 收到 SYNC predictor={pred} step={pkt[6]}")

    ctl_task = asyncio.create_task(_control_loop())

    log("准备就绪。现在请做 2 次测试录音 (每次按住语音键说 3-5 秒后松开):")
    recordings = []
    for i in range(1, 3):
        session["stop"] = False
        session["raw_audio"] = []
        log(f"--- 第 {i}/2 次: 按住语音键说话, 松手即结束 ---")
        while not session["stop"]:
            await asyncio.sleep(0.2)
        await asyncio.sleep(0.3)  # 尾包等待
        n_frames = len(session["raw_audio"])
        n_bytes = sum(len(b) for b in session["raw_audio"])
        log(f"收到 {n_frames} 帧 / {n_bytes} 字节")
        if n_bytes:
            raw = b"".join(session["raw_audio"])
            decoder.reset()
            decoder.decode(raw)
            pcm = decoder.as_int16()
            wav_path = PROBE_DIR / f"voice_test_{i}_{ts().replace(':', '')}.wav"
            write_wav(wav_path, pcm)
            raw_path = PROBE_DIR / f"voice_raw_{i}.bin"
            raw_path.write_bytes(raw)
            recordings.append({
                "index": i, "frames": n_frames, "bytes": n_bytes,
                "samples": int(pcm.size), "seconds": round(pcm.size / 16000, 2),
                "wav": str(wav_path), "raw": str(raw_path),
            })
            log(f"已解码 {pcm.size} 样本 ({pcm.size / 16000:.2f}s) -> {wav_path}")
        else:
            log("本次没有收到音频帧 (检查是否按住语音键、ATVV 是否就绪)。")
        if i < 2:
            log("休息 2 秒...")
            await asyncio.sleep(2)

    ctl_task.cancel()
    report = {"address": mac, "caps": caps, "recordings": recordings}
    out = PROBE_DIR / f"voice_{mac.replace(':', '-')}.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False))
    log(f"语音探测报告 -> {out}")
    log("请打开上面生成的 .wav 试听, 确认人声清晰。")
    await client.disconnect()
    return 0


def parse_caps(pkt: bytes) -> dict:
    """解析 0x0B 能力应答: [0x0B, ver_hi, ver_lo, codecs, interaction, frame_hi, frame_lo]

    参考实现兼容分支: v1 协议下若 codecs 字节为 0 且 interaction 字节低 2 位非 0,
    实际 codec 位在 interaction 字节里 (RC003 真机实测正是这种包)。
    """
    version = int.from_bytes(pkt[1:3], "big")
    if version >= 0x0100:
        codecs, interaction = pkt[3], pkt[4]
        if codecs == 0 and len(pkt) >= 9 and pkt[4] & 0x03:
            codecs, interaction = pkt[4], 0x03
    else:
        codecs, interaction = pkt[4], 0
    frame_size = int.from_bytes(pkt[5:7], "big") or 120
    selected = 0x02 if codecs & 0x02 else 0x01
    return {
        "version": version, "codecs": codecs, "interaction": interaction,
        "frame_size": frame_size, "selected_codec": selected,
        "sample_rate": 16000 if selected == 0x02 else 8000,
    }


# ──────────────────────────────────────────────────────────────────────────
# 子命令: keys (evdev 13 键采集)
# ──────────────────────────────────────────────────────────────────────────
def cmd_keys(_args: argparse.Namespace) -> int:
    import evdev

    devices = [evdev.InputDevice(p) for p in evdev.list_devices()]
    log(f"当前 /dev/input 共 {len(devices)} 个设备。名字含 MI/Xiaomi/遥控/Remote 的候选:")
    candidates = [d for d in devices if looks_like_remote(d.name)]
    for d in candidates:
        print(f"  {d.path}  name={d.name!r}  phys={d.phys}")
    if not candidates:
        log("没有找到遥控器设备 (可能未配对/未连接/无 input 组权限)。")
        log("若已配对但看不见, 用 sudo 或加入 input 组后重试; 全部设备列表:")
        for d in devices:
            print(f"  {d.path}  name={d.name!r}")
        return 1

    dev = candidates[0]
    if len(candidates) > 1:
        dev = candidates[int(input(f"选择候选 (0-{len(candidates) - 1}): ") or 0)]
    log(f"独占监听 {dev.path} ({dev.name})。请逐个按下遥控器 13 个按键, Ctrl+C 结束。")
    dev.grab()
    results: dict[str, list] = {}
    try:
        for ev in dev.read_loop():
            if ev.type == evdev.ecodes.EV_KEY:
                name = evdev.ecodes.KEY.get(ev.code, f"code{ev.code}")
                v = {0: "up", 1: "down", 2: "repeat"}.get(ev.value, ev.value)
                results.setdefault(name, []).append((ts(), v))
                if ev.value == 1:
                    print(f"  {ts()} 按下 {name} (code={ev.code})", flush=True)
    except KeyboardInterrupt:
        pass
    except OSError:
        log("设备被移除 (遥控器重连/休眠)。已收集到的按键仍会保存。")
    finally:
        try:
            dev.ungrab()
        except OSError:
            pass
    out = PROBE_DIR / "keys.json"
    PROBE_DIR.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2, ensure_ascii=False))
    log(f"按键采集报告 -> {out}")
    print("  汇总 (按下过的键):", ", ".join(sorted(results)))
    return 0


# ──────────────────────────────────────────────────────────────────────────
def main() -> int:
    parser = argparse.ArgumentParser(description="RC003 真机探测工具 (Phase 0)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan", help="BLE 扫描候选设备")
    g = sub.add_parser("gatt", help="GATT 服务 dump + 身份/电量读取")
    g.add_argument("mac")
    v = sub.add_parser("voice", help="ATVV 语音会话实测 (录音解码)")
    v.add_argument("mac")
    sub.add_parser("keys", help="evdev 13 键交互采集")
    args = parser.parse_args()

    if args.cmd == "keys":
        return cmd_keys(args)
    return asyncio.run({
        "scan": cmd_scan,
        "gatt": cmd_gatt,
        "voice": cmd_voice,
    }[args.cmd](args))


if __name__ == "__main__":
    sys.exit(main())
