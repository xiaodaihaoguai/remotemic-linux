"""流式转写 — 说话过程中持续产出部分结果 (实时显示用)。

- SenseVoice (本地): 每积累 ~0.6s 新音频重新解码一次 (整段重解, 快且准)。
- 豆包 (云端): 原生流式, 边发边收部分结果。
最终结果在 finish() 时产出, 与整段转写质量一致。
"""
from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable, Optional

from .base import STTResult

log = logging.getLogger(__name__)

PartialCallback = Callable[[str], Awaitable[None]]


class StreamingTranscriber:
    def __init__(self, backend, on_partial: Optional[PartialCallback] = None,
                 partial_interval_seconds: float = 0.5,
                 window_seconds: float = 6.0) -> None:
        self.backend = backend
        self._on_partial = on_partial
        self._interval = partial_interval_seconds
        self._window = window_seconds
        self._buf = bytearray()
        self._last_partial_bytes = 0
        self._decoding = False      # 防止部分解码重叠 (解码慢于音频到达时跳帧)
        self._finished = False

    async def feed(self, pcm: bytes) -> None:
        if self._finished:
            return
        self._buf.extend(pcm)
        new_bytes = len(self._buf) - self._last_partial_bytes
        if new_bytes >= int(16000 * 2 * self._interval) and not self._decoding:
            await self._emit_partial()

    async def _emit_partial(self) -> None:
        if not self._on_partial or not self._buf:
            return
        self._decoding = True
        self._last_partial_bytes = len(self._buf)
        try:
            # 只解码最近 window 秒的窗口 (长句时保持刷新节奏;
            # 最终上屏仍用完整音频, 准确率不受影响)
            window_bytes = int(16000 * 2 * self._window)
            chunk = bytes(self._buf[-window_bytes:])
            result = await self.backend.transcribe(chunk)
            if result.text and result.backend == self.backend.name:
                await self._on_partial(result.text)
        finally:
            self._decoding = False

    async def finish(self) -> STTResult:
        if self._finished:
            return STTResult(text="", backend=self.backend.name)
        self._finished = True
        if not self._buf:
            return STTResult(text="", backend=self.backend.name)
        return await self.backend.transcribe(bytes(self._buf))
