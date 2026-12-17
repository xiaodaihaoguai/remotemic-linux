"""可选: PulseAudio 虚拟麦克风 SayAll_Mic。

把遥控器解码后的 PCM (16 kHz 单声道 s16le) 实时写入 PulseAudio null-sink,
并 remap 出一个标准录音源 `SayAll_Mic` —— 第三方听写/录音软件可直接选择它,
无需占用系统默认麦克风, 也**不会修改系统默认输入/输出设备** (对标 SayAll
的虚拟麦克风体验)。

仅在 config.yaml `audio.virtual_mic.enabled: true` (或设置页开关) 时启用;
不启用时守护进程完全不接触 PulseAudio。
"""
from __future__ import annotations

import json
import logging
import shutil
import subprocess
import threading
from pathlib import Path

log = logging.getLogger(__name__)

STATE_PATH = Path.home() / ".local" / "state" / "sayall-linux" / "virtual_mic.json"
SINK_NAME = "sayall_mic"
SOURCE_NAME = "sayall_mic_source"
SINK_DESC = "SayAll_Mic"
SOURCE_DESC = "SayAll_Mic"


class VirtualMic:
    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self.active = False

    def setup(self) -> bool:
        with self._lock:
            if self.active:
                return True
            if not shutil.which("pactl") or not shutil.which("pacat"):
                log.warning("虚拟麦克风不可用: 缺少 pactl/pacat (PulseAudio)")
                return False
            self._cleanup_modules_locked()
            ids: dict[str, str] = {}
            try:
                res = self._run([
                    "pactl", "load-module", "module-null-sink",
                    f"sink_name={SINK_NAME}",
                    f"sink_properties=device.description={SINK_DESC}",
                ])
                if res.returncode != 0:
                    raise RuntimeError(res.stderr.strip() or "load-module null-sink 失败")
                ids["sink_module"] = res.stdout.strip()
                res = self._run([
                    "pactl", "load-module", "module-remap-source",
                    f"master={SINK_NAME}.monitor",
                    f"source_name={SOURCE_NAME}",
                    f"source_properties=device.description={SOURCE_DESC}",
                ])
                if res.returncode != 0:
                    self._run(["pactl", "unload-module", ids["sink_module"]])
                    raise RuntimeError(res.stderr.strip() or "load-module remap-source 失败")
                ids["source_module"] = res.stdout.strip()
            except Exception as exc:  # noqa: BLE001
                log.warning("虚拟麦克风初始化失败: %s", exc)
                return False
            try:
                STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
                STATE_PATH.write_text(json.dumps(ids), encoding="utf-8")
            except OSError:
                pass
            try:
                self._proc = subprocess.Popen(
                    ["pacat", "--playback", f"--device={SINK_NAME}",
                     "--rate=16000", "--channels=1", "--format=s16le",
                     "--latency-msec=80"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            except OSError as exc:
                log.warning("虚拟麦克风播放进程启动失败: %s", exc)
                self._cleanup_modules_locked()
                return False
            self.active = True
            log.info("虚拟麦克风 SayAll_Mic 已就绪 (PulseAudio 源: %s)", SOURCE_NAME)
            return True

    def feed(self, pcm: bytes) -> None:
        """写入一帧 16kHz s16le mono PCM。"""
        if not self.active or self._proc is None or self._proc.stdin is None:
            return
        try:
            self._proc.stdin.write(pcm)
            self._proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            log.warning("虚拟麦写入失败, 自动关闭")
            self.teardown()

    def teardown(self) -> None:
        with self._lock:
            self.active = False
            proc, self._proc = self._proc, None
            if proc is not None:
                try:
                    if proc.stdin:
                        proc.stdin.close()
                except Exception:  # noqa: BLE001
                    pass
                try:
                    proc.terminate()
                except Exception:  # noqa: BLE001
                    pass
            self._cleanup_modules_locked()

    # ── 内部 ─────────────────────────────────────────────────────────────
    @staticmethod
    def _run(cmd: list[str]) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=5.0)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return subprocess.CompletedProcess(cmd, 1, "", str(exc))

    def _cleanup_modules_locked(self) -> None:
        try:
            data = json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.exists() else {}
        except (OSError, json.JSONDecodeError):
            data = {}
        if isinstance(data, dict):
            for key in ("source_module", "sink_module"):
                mid = data.get(key)
                if mid:
                    self._run(["pactl", "unload-module", str(mid)])
        try:
            STATE_PATH.unlink(missing_ok=True)
        except OSError:
            pass
