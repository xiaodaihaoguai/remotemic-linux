"""火山引擎豆包大模型流式语音识别 2.0 (WebSocket)。

- 计费: 1 元/小时, 新用户 20 小时免费 (按实际音频时长, 精确到秒)。
- 协议: wss://openspeech.bytedance.com/api/v3/sauc/bigmodel
  - 连接头: X-Api-App-Key / X-Api-Access-Key / X-Api-Resource-Id / X-Api-Request-Id / X-Api-Connect-Id
  - 帧头 4 字节: [version<<4|header_size, msg_type<<4|flags, serial<<4|compression, reserved]
  - full_client_request (JSON): audio {format:"pcm", rate:16000, bits:16, channel:1, codec:"raw"},
    request {model_name:"bigmodel", enable_punc:true, enable_itn:true, show_utterances:true}
  - 音频帧: audio-only (msg_type=0b0001) 分片发送; 最后一帧 audio-last (flags=0b0010)
  - 响应: JSON text 帧, 流式 result.text; utterances[].definite=true 表示最终句
- 注意: 本实现按官方文档编写, 未经真实 Key 联调 (需用户在火山引擎控制台开通)。
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid

from .base import STTBackend, STTResult

log = logging.getLogger(__name__)

URL = "wss://openspeech.bytedance.com/api/v3/sauc/bigmodel"

# 帧头常量
_HEADER_FULL_REQUEST = bytes([0x11, 0x20, 0x10, 0x00])
_HEADER_AUDIO = bytes([0x11, 0x10, 0x10, 0x00])
_HEADER_AUDIO_LAST = bytes([0x11, 0x22, 0x10, 0x00])


class DoubaoStreamingBackend(STTBackend):
    name = "doubao"

    def __init__(self, api_key: str, access_key: str, resource_id: str,
                 app_id: str = "", model: str = "bigmodel",
                 url: str = URL) -> None:
        self.api_key = api_key.strip()
        self.access_key = access_key.strip()
        self.resource_id = resource_id.strip()
        self.app_id = app_id.strip()
        self.model = model
        self.url = url

    @property
    def configured(self) -> bool:
        # 兼容新版控制台单 X-Api-Key 与传统 AppID+AccessKey 两种鉴权
        if self.api_key and self.resource_id:
            return True
        return bool(self.app_id and self.access_key and self.resource_id)

    def _headers(self) -> dict[str, str]:
        h = {
            "X-Api-Resource-Id": self.resource_id,
            "X-Api-Request-Id": str(uuid.uuid4()),
            "X-Api-Connect-Id": str(uuid.uuid4()),
        }
        if self.api_key:
            h["X-Api-Key"] = self.api_key
        if self.app_id:
            h["X-Api-App-Key"] = self.app_id
        if self.access_key:
            h["X-Api-Access-Key"] = self.access_key
        return h

    def _full_request(self) -> bytes:
        body = {
            "user": {"uid": "sayall-linux"},
            "audio": {"format": "pcm", "rate": 16000, "bits": 16,
                      "channel": 1, "codec": "raw"},
            "request": {
                "model_name": self.model,
                "enable_punc": True,
                "enable_itn": True,
                "show_utterances": True,
            },
        }
        return _HEADER_FULL_REQUEST + json.dumps(body, ensure_ascii=False).encode("utf-8")

    async def stream_transcribe(self, pcm_chunks, sample_rate: int = 16000):
        """流式: 边收边发, 产出部分/最终结果。"""
        import websockets

        if not self.configured:
            yield STTResult(text="", backend=self.name, meta={"error": "豆包未配置"})
            return

        final_texts: list[str] = []
        try:
            async with websockets.connect(
                self.url,
                additional_headers=self._headers(),
                max_size=2**24,
                ping_interval=20,
            ) as ws:
                await ws.send(self._full_request())
                task_recv = asyncio.create_task(self._recv_loop(ws, final_texts))
                async for chunk in pcm_chunks:
                    if not chunk:
                        continue
                    await ws.send(_HEADER_AUDIO + chunk)
                await ws.send(_HEADER_AUDIO_LAST)
                try:
                    await asyncio.wait_for(task_recv, timeout=10)
                except asyncio.TimeoutError:
                    task_recv.cancel()
        except Exception as exc:  # noqa: BLE001
            log.warning("豆包流式 ASR 失败: %s", exc)
            yield STTResult(text="", backend=self.name, meta={"error": str(exc)})
            return

        yield STTResult(text="".join(final_texts).strip(), backend=self.name)

    async def _recv_loop(self, ws, final_texts: list[str]) -> None:
        while True:
            raw = await ws.recv()
            if isinstance(raw, str):
                self._handle_json(raw, final_texts)
            # 二进制帧 (含 4 字节头的 opus/json) 忽略, 大模型接口走文本帧

    def _handle_json(self, raw: str, final_texts: list[str]) -> None:
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            return
        result = msg.get("result", {})
        # 部分结果 (流式上屏用)
        text = result.get("text", "")
        if result.get("utterances"):
            for utter in result["utterances"]:
                if utter.get("definite") and utter.get("text"):
                    final_texts.append(utter["text"])

    async def transcribe(self, pcm: bytes, sample_rate: int = 16000) -> STTResult:
        """整段转写 (把 PCM 拆成 chunk 走流式)。"""
        chunks = []
        step = 6400  # 0.4s
        for i in range(0, len(pcm), step):
            chunks.append(pcm[i:i + step])

        async def _iter():
            for c in chunks:
                yield c

        last = None
        async for r in self.stream_transcribe(_iter(), sample_rate):
            last = r
        return last or STTResult(text="", backend=self.name)
