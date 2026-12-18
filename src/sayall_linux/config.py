"""配置加载、保存与热重载 — config.example.yaml -> ~/.config/sayall-linux/config.yaml。"""
from __future__ import annotations

import logging
import os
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
    path: Path = CONFIG_PATH

    # device
    @property
    def address(self) -> str:
        return str(self.raw.get("device", {}).get("address", "C0:5D:39:F9:F3:26"))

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

    @property
    def gain_db(self) -> float:
        return float(self.raw.get("voice", {}).get("gain_db", -6.0))

    # stt
    @property
    def stt_backend(self) -> str:
        return str(self.raw.get("stt", {}).get("backend", "sensevoice"))

    @property
    def stt_auto_fallback(self) -> bool:
        return bool(self.raw.get("stt", {}).get("auto_fallback", True))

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

    # history
    @property
    def history(self) -> dict[str, Any]:
        return dict(self.raw.get("history", {}))

    @property
    def virtual_mic_enabled(self) -> bool:
        audio = self.raw.get("audio", {}) or {}
        vm = audio.get("virtual_mic", {}) or {}
        return bool(vm.get("enabled", False))


def load_config(path: Path | None = None) -> AppConfig:
    """加载配置; 不存在则从示例生成。"""
    target = Path(path) if path else CONFIG_PATH
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        if EXAMPLE_PATH.exists():
            target.write_text(EXAMPLE_PATH.read_text(encoding="utf-8"), encoding="utf-8")
            log.info("首次运行: 已生成配置 %s", target)
        else:
            return AppConfig({}, path=target)
    try:
        raw = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        log.warning("读取配置失败, 使用默认值: %s", exc)
        raw = {}
    return AppConfig(raw, path=target)


def save_config(raw: dict[str, Any], path: Path = CONFIG_PATH) -> None:
    """原子写入 config.yaml。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    os.replace(tmp, path)
