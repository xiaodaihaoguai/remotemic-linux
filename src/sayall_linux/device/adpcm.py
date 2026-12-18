"""IMA/DVI ADPCM 解码器 (16 kHz, high-nibble-first — RC003 固件 2671 实测行为)。

与参考实现 IMAADPCMDecoder 等价: 状态跨帧保持, SYNC 包重置 predictor/stepIndex。
"""
from __future__ import annotations

import numpy as np

_STEP_TABLE = (
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31,
    34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130,
    143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449,
    494, 544, 598, 658, 724, 796, 876, 963, 1060, 1166, 1282, 1411,
    1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026,
    4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442,
    11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623,
    27086, 29794, 32767,
)
_INDEX_TABLE = (-1, -1, -1, -1, 2, 4, 6, 8)


class IMAADPCMDecoder:
    """解码 4-bit IMA ADPCM 为 int16 PCM。"""

    def __init__(self) -> None:
        self._predictor = 0
        self._step_index = 0
        self._samples: list[int] = []

    def reset(self, predictor: int = 0, step_index: int = 0) -> None:
        self._predictor = max(-32768, min(32767, predictor))
        self._step_index = max(0, min(88, step_index))
        self._samples.clear()

    def decode(self, data: bytes) -> None:
        for byte in data:
            self._nibble(byte >> 4)
            self._nibble(byte & 0x0F)

    def _nibble(self, nibble: int) -> None:
        step = _STEP_TABLE[self._step_index]
        diff = step >> 3
        if nibble & 1:
            diff += step >> 2
        if nibble & 2:
            diff += step >> 1
        if nibble & 4:
            diff += step
        if nibble & 8:
            self._predictor -= diff
        else:
            self._predictor += diff
        self._predictor = max(-32768, min(32767, self._predictor))
        self._step_index = max(0, min(88, self._step_index + _INDEX_TABLE[nibble & 7]))
        self._samples.append(self._predictor)

    @property
    def sample_count(self) -> int:
        return len(self._samples)

    def as_int16(self) -> np.ndarray:
        return np.array(self._samples, dtype=np.int16)


def smooth_121(pcm: np.ndarray) -> np.ndarray:
    """[1,2,1]/4 三点平滑 (参考实现默认后处理), 保留首尾样本。"""
    out = pcm.astype(np.int64).copy()
    if pcm.size >= 3:
        out[1:-1] = (pcm[:-2].astype(np.int64) + 2 * pcm[1:-1].astype(np.int64)
                     + pcm[2:].astype(np.int64)) >> 2
    return out.astype(np.int16)


def apply_gain_db(pcm: np.ndarray, gain_db: float) -> np.ndarray:
    """软件增益 + 硬限幅 (增益钳制 ±24 dB)。实测 RC003 PCM 峰值 0 dBFS, 建议 -6 dB。"""
    gain_db = max(-24.0, min(24.0, float(gain_db)))
    gain = 10.0 ** (gain_db / 20.0)
    scaled = (pcm.astype(np.float64) * gain).round()
    return np.clip(scaled, -32768, 32767).astype(np.int16)


def pcm_to_bytes(pcm: np.ndarray) -> bytes:
    return pcm.tobytes()
