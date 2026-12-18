"""STT 路由 — 双后端自动切换 + 运行期热重载。

策略 (用户选定: 双后端都接好, 自动切换):
  - backend=doubao 且已配置 Key -> 豆包流式 ASR 2.0 (主)
  - 豆包未配置/失败 (auto_fallback) -> 本地 SenseVoice (兜底)
  - backend=sensevoice -> 直接本地
"""
from __future__ import annotations

import logging

from ..config import AppConfig
from .base import STTResult
from .doubao_ws import DoubaoStreamingBackend
from .sensevoice_local import SenseVoiceBackend

log = logging.getLogger(__name__)

URL_FALLBACK = "wss://openspeech.bytedance.com/api/v3/sauc/bigmodel"


class STTRouter:
    def __init__(self, config: AppConfig) -> None:
        self._sensevoice_instance: SenseVoiceBackend | None = None
        self.reload(config)

    def reload(self, config: AppConfig) -> None:
        stt = config.stt
        doubao_cfg = stt.get("doubao", {})
        self.auto_fallback = bool(stt.get("auto_fallback", True))
        self.preferred = str(stt.get("backend", "sensevoice")).lower()
        self.doubao = DoubaoStreamingBackend(
            api_key=str(doubao_cfg.get("api_key", "") or ""),
            access_key=str(doubao_cfg.get("access_key", "") or ""),
            resource_id=str(doubao_cfg.get("resource_id", "") or ""),
            app_id=str(doubao_cfg.get("app_id", "") or ""),
            model=str(doubao_cfg.get("model", "bigmodel") or "bigmodel"),
            url=str(doubao_cfg.get("url", URL_FALLBACK) or URL_FALLBACK),
        )
        model_dir = stt.get("sensevoice", {}).get("model_dir")
        if self._sensevoice_instance is None:
            self._sensevoice_instance = SenseVoiceBackend(model_dir=model_dir)
        self.sensevoice = self._sensevoice_instance

    def _use_doubao(self) -> bool:
        if self.preferred == "doubao":
            return self.doubao.configured
        if self.preferred == "sensevoice":
            return False
        return self.doubao.configured

    @property
    def effective_backend_name(self) -> str:
        return "doubao" if self._use_doubao() else "sensevoice"

    async def transcribe(self, pcm: bytes) -> STTResult:
        if self._use_doubao():
            result = await self.doubao.transcribe(pcm)
            if (result.text and not result.meta.get("error")) or not self.auto_fallback:
                return result
            log.info("豆包转写失败 (%s), 自动降级到本地 SenseVoice", result.meta.get("error", "空结果"))
        return await self.sensevoice.transcribe(pcm)

    async def stream_transcribe(self, pcm_chunks):
        if self._use_doubao():
            async for r in self.doubao.stream_transcribe(pcm_chunks):
                yield r
            return
        buf = bytearray()
        async for chunk in pcm_chunks:
            buf.extend(chunk)
        yield await self.sensevoice.transcribe(bytes(buf))
