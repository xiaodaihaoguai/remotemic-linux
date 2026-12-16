"""STT 路由 — 双后端自动切换。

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
        stt = config.stt
        doubao_cfg = stt.get("doubao", {})
        self.auto_fallback = bool(stt.get("auto_fallback", True))
        self.preferred = str(stt.get("backend", "sensevoice")).lower()
        self.doubao = DoubaoStreamingBackend(
            api_key=doubao_cfg.get("api_key", ""),
            access_key=doubao_cfg.get("access_key", ""),
            resource_id=doubao_cfg.get("resource_id", ""),
            app_id=doubao_cfg.get("app_id", ""),
            model=doubao_cfg.get("model", "bigmodel"),
            url=doubao_cfg.get("url", URL_FALLBACK),
        )
        self.sensevoice = SenseVoiceBackend(
            model_dir=stt.get("sensevoice", {}).get("model_dir"))

    def _use_doubao(self) -> bool:
        if self.preferred == "doubao":
            return self.doubao.configured
        if self.preferred == "sensevoice":
            return False
        return self.doubao.configured

    async def transcribe(self, pcm: bytes) -> STTResult:
        if self._use_doubao():
            result = await self.doubao.transcribe(pcm)
            if result.text or not self.auto_fallback:
                return result
            log.info("豆包结果为空, 降级到本地 SenseVoice")
        result = await self.sensevoice.transcribe(pcm)
        return result

    async def stream_transcribe(self, pcm_chunks):
        """流式 (豆包) / 聚合后本地 (SenseVoice)。"""
        if self._use_doubao():
            async for r in self.doubao.stream_transcribe(pcm_chunks):
                yield r
            return
        # SenseVoice: 聚合
        buf = bytearray()
        async for chunk in pcm_chunks:
            buf.extend(chunk)
        yield await self.sensevoice.transcribe(bytes(buf))
