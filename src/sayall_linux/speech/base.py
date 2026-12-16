"""STT 后端统一接口。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class STTResult:
    text: str
    backend: str = ""
    # 是否为流式中间结果 (豆包大模型流式会多次回调)
    partial: bool = False
    # 元数据 (延迟、token 数等)
    meta: dict = field(default_factory=dict)


class STTBackend(ABC):
    """语音转文字后端基类。输入 16 kHz mono int16 PCM bytes。"""

    name: str = "base"

    @abstractmethod
    async def transcribe(self, pcm: bytes, sample_rate: int = 16000) -> STTResult:
        """整段转写 (SenseVoice 路径)。"""

    async def stream_transcribe(self, pcm_chunks, sample_rate: int = 16000):
        """流式转写 (豆包大模型路径, 生成器产出 STTResult)。

        默认实现回退到整段转写。
        """
        import asyncio

        async def _run():
            # 收集全部 chunk
            buf = bytearray()
            async for chunk in pcm_chunks:
                buf.extend(chunk)
            yield await self.transcribe(bytes(buf), sample_rate)

        return _run()
