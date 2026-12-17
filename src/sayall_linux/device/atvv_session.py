"""ATVV 语音会话状态机 — 帧对齐、尾音排空、多重看门狗。

会话生命周期 (RC003 实测, 遥控器主动发起):
  按住语音键 -> control 收到 0x04 流开始 -> audio 通知持续到达 (120B/帧)
  松开语音键 -> control 收到 0x00 流结束 -> host 回 0x0D MIC_CLOSE
  途中 control 可能收到 0x0A SYNC (重置 ADPCM predictor/step)

看门狗 (对标 RcHarness):
  - 流开始后 no_audio_timeout 秒内无音频帧 -> 主动结束
  - 连续 silence_timeout 秒静音 -> 主动结束
  - 单次会话超过 max_session_seconds -> 主动结束
  - 停止后尾音排空 tail_drain_ms, 防止 HID 松手早于 BLE 尾包
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

import numpy as np

from ..constants import DEFAULT_FRAME_SIZE, SAMPLE_RATE_16K
from .adpcm import IMAADPCMDecoder, apply_gain_db, smooth_121
from .ble_manager import BLEManager

log = logging.getLogger(__name__)


@dataclass
class VoiceConfig:
    no_audio_timeout_seconds: float = 1.0
    silence_timeout_seconds: float = 2.0
    max_session_seconds: float = 120.0
    tail_drain_ms: float = 300.0
    gain_db: float = -6.0
    # 静音判定阈值 (RMS, 低于视为静音; 实测 RMS ~1200, 底噪远低于此)
    silence_rms: float = 100.0


@dataclass
class VoiceResult:
    """一次完整语音会话的产物。"""
    session_id: int
    pcm: np.ndarray          # int16, 16kHz mono (已平滑+增益)
    duration_seconds: float
    frame_count: int
    reason: str              # release | silence | timeout | watchdog


OnSessionDone = Callable[[VoiceResult], Awaitable[None]]
OnPCM = Callable[[bytes], Awaitable[None]]


class ATVVSession:
    """绑定一个 BLEManager, 处理 control/audio 流, 产出完整会话。"""

    def __init__(self, ble: BLEManager, config: VoiceConfig,
                 on_session: Optional[OnSessionDone] = None,
                 on_pcm: Optional[OnPCM] = None) -> None:
        self.ble = ble
        self.config = config
        self._on_session = on_session
        self._on_pcm = on_pcm

        self._streaming = False
        self._session_id = 0
        self._decoder = IMAADPCMDecoder()
        self._frames: list[bytes] = []
        self._pending: bytes = b""      # 半帧缓冲
        self._start_time = 0.0
        self._last_audio_time = 0.0
        self._last_voice_time = 0.0     # 最近一次非静音时刻
        self._stop_time = 0.0
        self._drain_pending: Optional[bytearray] = None  # 尾音窗口缓冲 (stop 后继续收包)
        self._tail_task: Optional[asyncio.Task] = None
        self._watchdog_task: Optional[asyncio.Task] = None
        self._session_task: Optional[asyncio.Task] = None
        self._lock = asyncio.Lock()

    @property
    def streaming(self) -> bool:
        return self._streaming

    # ── BLE 回调入口 (由 BLEManager 调用) ────────────────────────────────
    async def on_control(self, pkt: bytes) -> None:
        if not pkt:
            return
        op = pkt[0]
        if op == 0x04:                       # 流开始 [04, interaction, codec, sid]
            await self._start(pkt)
        elif op == 0x00:                     # 流结束 [00, reason]
            reason = "timeout" if len(pkt) > 1 and pkt[1] == 0x08 else "release"
            await self._stop(reason)
        elif op == 0x0A and len(pkt) >= 7:   # SYNC: 重置 ADPCM 状态
            pred = int.from_bytes(pkt[4:6], "big", signed=True)
            self._decoder.reset(pred, pkt[6])
            self._pending = b""
        elif op == 0x08:                     # 遥控器请求开麦 (兼容)
            await self.ble.mic_open()

    async def on_audio(self, data: bytes) -> None:
        if not self._streaming:
            # 尾音排空窗口: 0x00 后到达的音频帧补进快照
            if self._drain_pending is not None:
                self._drain_pending.extend(data)
            return
        now = time.monotonic()
        self._last_audio_time = now
        frame_size = self.ble.caps.frame_size if self.ble.caps else DEFAULT_FRAME_SIZE
        self._pending += data
        while len(self._pending) >= frame_size:
            frame, self._pending = self._pending[:frame_size], self._pending[frame_size:]
            self._frames.append(frame)
            self._decoder.decode(frame)
            # 静音检测: 每帧末尾评估 (240 样本窗口)
            samples = np.array(self._decoder._samples[-240:], dtype=np.int16)
            if float(np.sqrt(np.mean(samples.astype(np.float64) ** 2))) > self.config.silence_rms:
                self._last_voice_time = now
            # 流式回调: 每帧解码出的 PCM (已应用增益) 交给实时转写
            if self._on_pcm:
                chunk = apply_gain_db(samples, self.config.gain_db)
                await self._on_pcm(chunk.tobytes())

    # ── 会话控制 ─────────────────────────────────────────────────────────
    async def _start(self, pkt: bytes) -> None:
        async with self._lock:
            if self._streaming:
                return
            self._streaming = True
            self._session_id = pkt[3] if len(pkt) >= 4 else 0
            self._frames.clear()
            self._pending = b""
            self._decoder.reset()
            now = time.monotonic()
            self._start_time = now
            self._last_audio_time = now
            self._last_voice_time = now
            self._stop_time = 0.0
            log.info("语音流开始 sid=%d pkt=%s", self._session_id, pkt.hex())
            self._watchdog_task = asyncio.create_task(self._watchdog())

    async def _stop(self, reason: str) -> None:
        async with self._lock:
            if not self._streaming:
                return
            self._streaming = False
            self._stop_time = time.monotonic()
            log.info("语音流结束 sid=%d reason=%s frames=%d",
                     self._session_id, reason, len(self._frames))
            if self._watchdog_task:
                self._watchdog_task.cancel()
                self._watchdog_task = None
            # 回 MIC_CLOSE (不等待, 避免阻塞控制回调)
            asyncio.create_task(self.ble.mic_close(self._session_id))
            # 快照本会话数据 (防止下一会话 0x04 清空 _frames 的竞态)
            sid = self._session_id
            frames = list(self._frames)
            decoder = self._decoder
            self._drain_pending = bytearray(self._pending)
            self._frames = []
            self._pending = b""
            self._decoder = IMAADPCMDecoder()
            # 尾音排空后产出结果
            self._tail_task = asyncio.create_task(
                self._drain_and_finish(reason, sid, frames, decoder))

    async def _watchdog(self) -> None:
        """会话期间的多重看门狗 (纯时间/流量判定, 不依赖其他任务状态)。"""
        while True:
            await asyncio.sleep(0.2)
            now = time.monotonic()
            if not self._streaming:
                return
            # 静默判定: 距最后一帧音频超过阈值 -> 主动结束 (防卡死/漏收停止包)
            if now - self._last_audio_time > self.config.silence_timeout_seconds:
                log.warning("看门狗: 音频静默 (%.1fs)", now - self._last_audio_time)
                await self._stop("silence")
                return
            # 超长会话保护
            if now - self._start_time > self.config.max_session_seconds:
                log.warning("看门狗: 会话超长 (%.0fs)", self.config.max_session_seconds)
                await self._stop("watchdog")
                return

    async def _drain_and_finish(self, reason: str, sid: int, frames: list[bytes],
                                decoder: IMAADPCMDecoder) -> None:
        """等尾音排空窗口, 然后解码快照并交付结果 (不触碰共享状态)。"""
        await asyncio.sleep(self.config.tail_drain_ms / 1000.0)
        pending = bytes(self._drain_pending or b"")
        self._drain_pending = None
        frame_size = self.ble.caps.frame_size if self.ble.caps else DEFAULT_FRAME_SIZE
        # 尾音窗口内到达的完整帧全部补入
        for i in range(len(pending) // frame_size):
            tail = pending[i * frame_size:(i + 1) * frame_size]
            frames.append(tail)
            decoder.decode(tail)
        if not frames:
            log.info("会话无音频帧, 丢弃")
            return
        pcm = decoder.as_int16()
        pcm = smooth_121(pcm)
        pcm = apply_gain_db(pcm, self.config.gain_db)
        duration = pcm.size / SAMPLE_RATE_16K
        result = VoiceResult(
            session_id=sid,
            pcm=pcm,
            duration_seconds=duration,
            frame_count=len(frames),
            reason=reason,
        )
        log.info("会话完成: %d 帧 %.2fs reason=%s", result.frame_count, duration, reason)
        if self._on_session:
            asyncio.create_task(self._on_session(result))
