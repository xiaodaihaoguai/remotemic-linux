"""守护进程主循环 — 组装 BLE + ATVV + HID + STT + X11 注入。

数据流:
  RC003 语音键按住 -> BLE control 0x04 -> ATVV 会话收帧解码
  -> 松开 0x00 -> 尾音排空 -> VoiceResult
  -> STT 转写 -> X11 窗口感知粘贴上屏 (终端 Ctrl+Shift+V, 其余 Ctrl+V)
  RC003 其他 12 键 -> evdev -> 手势 -> (Phase 2 映射; 当前只打日志)
"""
from __future__ import annotations

import asyncio
import logging
import sys

from .config import AppConfig, load_config
from .device.atvv_session import ATVVSession, VoiceConfig
from .device.ble_manager import BLEConfig, BLEManager
from .device.hid_listener import GestureConfig, HIDListener
from .platform import x11_injector
from .speech.router import STTRouter

log = logging.getLogger("sayall_linux")


class Daemon:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.ble = BLEManager(BLEConfig(
            address=config.address,
            advertise_wait_seconds=config.advertise_wait,
            reconnect_backoff=config.reconnect_backoff,
        ))
        voice = config.voice
        self.session = ATVVSession(self.ble, VoiceConfig(
            no_audio_timeout_seconds=float(voice.get("no_audio_timeout_seconds", 1.0)),
            silence_timeout_seconds=float(voice.get("silence_timeout_seconds", 2.0)),
            max_session_seconds=float(voice.get("max_session_seconds", 120)),
            tail_drain_ms=float(voice.get("tail_drain_ms", 300)),
            gain_db=float(voice.get("gain_db", -6.0)),
        ), on_session=self._on_voice_result)
        # BLE 回调挂到 ATVV 会话
        self.ble.set_handlers(
            on_control=self.session.on_control,
            on_audio=self.session.on_audio,
            on_battery=self._on_battery,
        )
        self.stt = STTRouter(config)
        self.hid = HIDListener(GestureConfig(), on_gesture=self._on_gesture)

    # ── 回调 ─────────────────────────────────────────────────────────────
    async def _on_battery(self, level: int) -> None:
        log.info("遥控器电量: %d%%", level)

    async def _on_voice_result(self, result) -> None:
        """一次语音会话完成 -> STT -> 上屏。"""
        log.info("开始转写 (%.2fs, %d 帧)...", result.duration_seconds, result.frame_count)
        stt_result = await self.stt.transcribe(result.pcm.tobytes())
        text = stt_result.text.strip()
        if not text:
            log.warning("转写结果为空 (backend=%s meta=%s)", stt_result.backend, stt_result.meta)
            return
        log.info("转写完成 [%s]: %s", stt_result.backend, text)
        wm_class = x11_injector.active_window_class()
        terminal = x11_injector.is_terminal(wm_class)
        ok = x11_injector.paste_text(text, terminal=terminal)
        log.info("上屏 %s -> %s (terminal=%s)", "成功" if ok else "失败", wm_class, terminal)

    async def _on_gesture(self, logical: str, gesture: str) -> None:
        # 语音键: 由 ATVV 会话处理 (BLE 0x04/0x00), HID 只作为辅助信号
        if logical == "voice":
            log.debug("HID 语音键 %s", gesture)
            return
        log.debug("按键 %s -> %s", logical, gesture)

    # ── 主循环 ───────────────────────────────────────────────────────────
    async def run(self) -> None:
        log.info("SayAll-Linux 守护进程启动 (device=%s)", self.config.address or "auto")
        tasks = [
            asyncio.create_task(self.ble.run_forever(), name="ble"),
            asyncio.create_task(self.hid.run_forever(), name="hid"),
        ]
        try:
            await asyncio.gather(*tasks)
        except asyncio.CancelledError:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        stream=sys.stdout,
    )
    config = load_config()
    daemon = Daemon(config)
    try:
        asyncio.run(daemon.run())
    except KeyboardInterrupt:
        log.info("退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
