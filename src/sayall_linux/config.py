"""配置加载与校验 — config.example.yaml -> ~/.config/sayall-linux/config.yaml。"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger(__name__)

CONFIG_PATH = Path.home() / ".config" / "sayall-linux" / "config.yaml"
EXAMPLE_PATH = Path(__file__).resolve().parents[2] / "config.example.yaml"


@dataclass
class AppConfig:
    raw: dict[str, Any] = field(default_factory=dict)

    # device
    @property
    def address(self) -> str:
        return str(self.raw.get("device", {}).get("address", ""))

    @property
    def accepted_models(self) -> tuple[str, ...]:
        return tuple(self.raw.get("device", {}).get("accepted_models", ("RC003", "RC003-MS")))

    # ble
    @property
    def ble_strategy(self) -> str:
        return str(self.raw.get("ble", {}).get("strategy", "auto"))

    @property
    def advertise_wait(self) -> float:
        return float(self.raw.get("ble", {}).get("advertise_wait_seconds", 60))

    @property
    def reconnect_backoff(self) -> tuple[float, ...]:
        return tuple(float(x) for x in self.raw.get("ble", {}).get("reconnect_backoff", [1, 2, 4, 8, 16, 30]))

    # voice
    @property
    def voice(self) -> dict[str, Any]:
        return dict(self.raw.get("voice", {}))

    # stt
    @property
    def stt_backend(self) -> str:
        return str(self.raw.get("stt", {}).get("backend", "sensevoice"))

    @property
    def stt(self) -> dict[str, Any]:
        return dict(self.raw.get("stt", {}))

    # input
    @property
    def input(self) -> dict[str, Any]:
        return dict(self.raw.get("input", {}))

    # mapping
    @property
    def mapping(self) -> dict[str, Any]:
        return dict(self.raw.get("mapping", {}))


def load_config(path: Path | None = None) -> AppConfig:
    """加载配置; 不存在则从示例生成。"""
    target = Path(path) if path else CONFIG_PATH
    if not target.exists():
        if EXAMPLE_PATH.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(EXAMPLE_PATH.read_text(encoding="utf-8"), encoding="utf-8")
            log.info("首次运行: 已生成配置 %s (请按需修改)", target)
        else:
            log.warning("未找到示例配置, 使用空配置")
            return AppConfig({})
    raw = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    return AppConfig(raw)
