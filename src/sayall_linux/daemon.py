"""守护进程主循环 — 组装 BLE + ATVV + HID + 映射引擎 + STT + HUD + 状态上报 + 使用统计。

支持:
  - profiles.yaml 热加载 (改键位/方案/鼠标速度/自定义总开关即时生效)
  - config.yaml 热加载 (在设置界面填入豆包 API Key / 改增益 / 切后端即时生效)
  - status.json 实时心跳上报 (供设置 UI 与桌面启动器读取连接状态与电量)
  - usage.json 持久化统计 (用于实时计算豆包 20h 免费额度与个人中心排行榜)
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
import time

from .config import CONFIG_PATH, AppConfig, load_config
from .device.atvv_session import ATVVSession, VoiceConfig
from .device.ble_manager import BLEConfig, BLEManager
from .audio.virtual_mic import VirtualMic
from .device.hid_listener import GestureConfig, HIDListener
from .history import store as history_store
from .mapping.engine import MappingEngine
from .platform import x11_injector
from . import __version__
from .runtime_state import write_status
from .speech.router import STTRouter
from .speech.streaming import StreamingTranscriber
from .stats import usage
from .ui.hud import Hud

log = logging.getLogger("sayall_linux")


class Daemon:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._config_mtime = self._get_config_mtime()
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
        ), on_session=self._on_voice_result, on_pcm=self._on_pcm)
        self.ble.set_handlers(
            on_control=self.session.on_control,
            on_audio=self.session.on_audio,
            on_battery=self._on_battery,
        )
        self.stt = STTRouter(config)
        self.mapping = MappingEngine()
        self.mapping.on_profile_changed = self._on_profile_changed
        self.hid = HIDListener(
            GestureConfig(),
            on_gesture=self._on_gesture,
            should_delay_single=self.mapping.should_delay_single,
        )
        self.hud = Hud()
        self.vmic = VirtualMic()
        self._streamer: StreamingTranscriber | None = None
        self._voice_active = False

    @staticmethod
    def _get_config_mtime() -> float:
        try:
            return os.path.getmtime(CONFIG_PATH)
        except OSError:
            return 0.0

    def _publish_status(self) -> None:
        try:
            write_status({
                "running": True,
                "version": __version__,
                "ble_connected": self.ble.is_connected,
                "voice_ready": self.ble.ready,
                "hid_connected": self.hid.connected,
                "battery": self.ble.battery,
                "model": self.ble.model or "RC003",
                "active_profile": self.mapping.store.active.name if self.mapping.store.active else "default",
                "active_window": self.mapping.active_window,
                "mouse_mode": self.mapping.mouse.enabled,
                "custom_mapping_enabled": self.mapping.store.custom_mapping_enabled,
                "stt_backend": self.stt.effective_backend_name,
                "gain_db": self.session.config.gain_db,
            })
        except Exception as exc:  # noqa: BLE001
            log.debug("写入状态文件失败: %s", exc)

    async def _status_heartbeat(self) -> None:
        """定期上报状态 + 热重载 config.yaml (API Key/增益/后端切换)。"""
        while True:
            self._publish_status()
            mtime = self._get_config_mtime()
            if mtime and mtime != self._config_mtime:
                self._config_mtime = mtime
                self.config = load_config(self.config.path)
                self.stt.reload(self.config)
                self.session.config.gain_db = self.config.gain_db
                self._sync_virtual_mic()
                log.info("配置已热加载 (stt=%s gain=%.1fdB vmic=%s)",
                         self.stt.effective_backend_name, self.session.config.gain_db,
                         self.vmic.active)
            await asyncio.sleep(3.0)

    async def _on_profile_changed(self, profile_name: str) -> None:
        self._publish_status()

    async def _on_battery(self, level: int) -> None:
        log.info("遥控器电量: %d%%", level)
        self._publish_status()

    async def _on_pcm(self, pcm: bytes) -> None:
        """会话中的每帧 PCM: 喂给流式转写 -> HUD 部分结果。"""
        if self._streamer is None:
            backend = self.stt.doubao if self.stt._use_doubao() else self.stt.sensevoice
            self._streamer = StreamingTranscriber(
                backend=backend,
                on_partial=self._on_partial_text,
            )
            self._voice_active = True
            self.hud.start()
            self.hud.show("正在听…")
        if self.vmic.active:
            self.vmic.feed(pcm)
        await self._streamer.feed(pcm)

    async def _on_partial_text(self, text: str) -> None:
        self.hud.update_text(text)

    async def _on_voice_result(self, result) -> None:
        """一次语音会话完成 -> 最终转写 -> 上屏 -> 记录时长统计 -> 收起 HUD。"""
        streamer, self._streamer = self._streamer, None
        self._voice_active = False
        log.info("开始最终转写 (%.2fs, %d 帧)...", result.duration_seconds, result.frame_count)
        if streamer is not None:
            stt_result = await streamer.finish()
            # 如果豆包云端失败, 自动降级到本地 SenseVoice
            if (not stt_result.text or stt_result.meta.get("error")) and self.stt.auto_fallback:
                stt_result = await self.stt.sensevoice.transcribe(result.pcm.tobytes())
        else:
            stt_result = await self.stt.transcribe(result.pcm.tobytes())
        self.hud.hide()

        app_name = self.mapping.active_window or x11_injector.active_window_class()
        usage.record_voice_session(
            seconds=result.duration_seconds,
            backend=stt_result.backend or self.stt.effective_backend_name,
            app_name=app_name,
        )
        self._publish_status()

        text = stt_result.text.strip()
        if not text:
            log.warning("转写结果为空 (backend=%s meta=%s)", stt_result.backend, stt_result.meta)
            return
        log.info("转写完成 [%s]: %s", stt_result.backend, text)
        if self.config.history.get("enabled", False):
            try:
                history_store.add_transcript(
                    text=text, app=app_name or "unknown",
                    seconds=result.duration_seconds,
                    backend=stt_result.backend or self.stt.effective_backend_name)
            except Exception as exc:  # noqa: BLE001
                log.warning("写入回眸历史失败: %s", exc)
        terminal = x11_injector.is_terminal(app_name)
        ok = x11_injector.paste_text(text, terminal=terminal)
        log.info("上屏 %s -> %s (terminal=%s)", "成功" if ok else "失败", app_name, terminal)

    async def _on_gesture(self, logical: str, gesture: str) -> None:
        if logical == "voice":
            log.debug("HID 语音键 %s", gesture)
            return
        await self.mapping.handle_gesture(logical, gesture)

    def _sync_virtual_mic(self) -> None:
        want = self.config.virtual_mic_enabled
        if want and not self.vmic.active:
            self.vmic.setup()
        elif not want and self.vmic.active:
            self.vmic.teardown()

    async def run(self) -> None:
        log.info("SayAll-Linux 守护进程启动 (device=%s)", self.config.address or "auto")
        self._sync_virtual_mic()
        self._publish_status()
        tasks = [
            asyncio.create_task(self.ble.run_forever(), name="ble"),
            asyncio.create_task(self.hid.run_forever(), name="hid"),
            asyncio.create_task(self.mapping.run_focus_polling(), name="focus"),
            asyncio.create_task(self._status_heartbeat(), name="heartbeat"),
        ]
        try:
            await asyncio.gather(*tasks)
        except asyncio.CancelledError:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        finally:
            self.hud.stop()
            try:
                self.vmic.teardown()
            except Exception:  # noqa: BLE001
                pass
            try:
                write_status({"running": False, "ble_connected": False,
                              "voice_ready": False, "hid_connected": False})
            except Exception:  # noqa: BLE001
                pass


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        stream=sys.stdout,
    )
    # 单实例锁: 防止桌面自启 / systemd / 手动启动产生多个实例争抢蓝牙
    import fcntl
    lock_dir = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    lock_path = os.path.join(lock_dir, "sayall-linux-daemon.lock")
    lock_file = open(lock_path, "w")  # noqa: SIM115
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log.error("另一个 SayAll-Linux 守护进程已在运行, 本实例退出")
        lock_file.close()
        return 0
    lock_file.write(str(os.getpid()))
    lock_file.flush()
    config = load_config()
    daemon = Daemon(config)
    try:
        asyncio.run(daemon.run())
    except KeyboardInterrupt:
        log.info("退出")
    finally:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_UN)
            lock_file.close()
        except Exception:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
