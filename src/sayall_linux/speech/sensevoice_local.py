"""本地离线 STT: sherpa-onnx SenseVoice-Small (int8, 纯 CPU)。

零费用、完全离线; 作为豆包 API 不可用/未配置时的兜底后端。
首次使用自动下载模型 (~100MB), 存于 ~/.local/share/sayall-linux/models。
"""
from __future__ import annotations

import logging
import tarfile
import urllib.request
from pathlib import Path

import numpy as np

from .base import STTBackend, STTResult

log = logging.getLogger(__name__)

# SenseVoice-Small int8 onnx 模型 (k2-fsa/sherpa-onnx 官方发布)
_MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17.tar.bz2"
)
_MODEL_DIRNAME = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"


class SenseVoiceBackend(STTBackend):
    name = "sensevoice"

    def __init__(self, model_dir: str | None = None) -> None:
        self.model_dir = Path(model_dir or "~/.local/share/sayall-linux/models").expanduser()
        self._recognizer = None

    def _ensure_model(self) -> bool:
        target = self.model_dir / _MODEL_DIRNAME / "model.int8.onnx"
        if target.exists():
            return True
        try:
            import sherpa_onnx  # noqa: F401
        except ImportError:
            log.error("未安装 sherpa-onnx: pip install sherpa-onnx")
            return False
        self.model_dir.mkdir(parents=True, exist_ok=True)
        archive = self.model_dir / "model.tar.bz2"
        log.info("下载 SenseVoice 模型 (约 100MB, 首次需要几分钟)...")
        try:
            urllib.request.urlretrieve(_MODEL_URL, archive)
            with tarfile.open(archive, "r:bz2") as tf:
                tf.extractall(self.model_dir)
        except Exception as exc:  # noqa: BLE001
            log.error("模型下载失败: %s", exc)
            return False
        finally:
            archive.unlink(missing_ok=True)
        return target.exists()

    def _get_recognizer(self):
        if self._recognizer is not None:
            return self._recognizer
        if not self._ensure_model():
            return None
        import sherpa_onnx

        self._recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(self.model_dir / _MODEL_DIRNAME / "model.int8.onnx"),
            tokens=str(self.model_dir / _MODEL_DIRNAME / "tokens.txt"),
            num_threads=2,
            use_itn=True,
            debug=False,
        )
        log.info("SenseVoice 模型已加载")
        return self._recognizer

    async def transcribe(self, pcm: bytes, sample_rate: int = 16000) -> STTResult:
        import asyncio

        return await asyncio.to_thread(self._transcribe_sync, pcm, sample_rate)

    def _transcribe_sync(self, pcm: bytes, sample_rate: int) -> STTResult:
        recognizer = self._get_recognizer()
        if recognizer is None:
            return STTResult(text="", backend=self.name,
                             meta={"error": "sherpa-onnx 或模型不可用"})
        import sherpa_onnx

        samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        stream = recognizer.create_stream()
        stream.accept_waveform(sample_rate, samples)
        recognizer.decode_stream(stream)
        text = stream.result.text.strip()
        return STTResult(text=text, backend=self.name)
