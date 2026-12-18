"""按 App 单独配置的「聚焦输入框」与「翻页滚动」(对标无线麦 SayAll「聚焦与翻页」页)。

语义 (与 SayAll 一致):
  - 只要该 App 在前台就能用，不会改变任何按键绑定。
  - 聚焦方式: open_only(只打开 App) / click(打开后自动聚焦: Linux 用记录的输入框
    点击点定位) / shortcut(使用 App 快捷键聚焦)。
  - 翻页方式: wheel(滚轮翻页: 在记录的滚动区域或默认窗口中心送滚轮, 不移动键盘焦点,
    结束后恢复指针) / keyboard(发送 PageUp/PageDown)。
  - 这些配置影响系统动作「聚焦输入框」「向上翻页」「向下翻页」在对应 App 前台时的行为。

数据文件: ~/.config/sayall-linux/app_profiles.yaml
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

log = logging.getLogger(__name__)

APP_PROFILES_PATH = Path.home() / ".config" / "sayall-linux" / "app_profiles.yaml"

FOCUS_MODE_LABELS = {
    "open_only": "只打开 App",
    "click": "打开后自动聚焦",
    "shortcut": "使用 App 快捷键聚焦",
}
SCROLL_MODE_LABELS = {
    "wheel": "滚轮翻页",
    "keyboard": "键盘 PageUp/PageDown",
}

# 内置滚动区域预设 (归一化窗口坐标): 部分 Electron/聊天类 App 在窗口正中心的
# 消息间隙/空白处不响应滚轮, 默认落在内容区。用户仍可在「聚焦与翻页」重新学习覆盖。
BUILTIN_SCROLL_POINTS: dict[str, tuple[float, float]] = {
    "zcode": (0.40, 0.50),   # 左侧边栏 ~17.5%、中间会话区 17.5%~60%
}


# 内置输入框位置预设 (归一化窗口坐标): 常用 App 的聊天/输入区默认位置,
# 用户可在「聚焦与翻页」学习更精确的位置覆盖 (学习的位置优先)。
BUILTIN_FOCUS_POINTS: dict[str, tuple[float, float]] = {
    "zcode": (0.40, 0.89),   # 会话输入框 (窗口中下部文本区)
}


def builtin_focus_point(wm_class: str) -> Optional[tuple[float, float]]:
    wm = (wm_class or "").strip().lower()
    if wm in BUILTIN_FOCUS_POINTS:
        return BUILTIN_FOCUS_POINTS[wm]
    for cls, pt in BUILTIN_FOCUS_POINTS.items():
        if len(cls) >= 3 and cls in wm:
            return pt
    return None


def builtin_scroll_point(wm_class: str) -> tuple[float, float]:
    wm = (wm_class or "").strip().lower()
    if wm in BUILTIN_SCROLL_POINTS:
        return BUILTIN_SCROLL_POINTS[wm]
    for cls, pt in BUILTIN_SCROLL_POINTS.items():
        if len(cls) >= 3 and cls in wm:
            return pt
    return (0.5, 0.5)


@dataclass
class AppFocusScrollProfile:
    cls: str
    name: str = ""
    focus_mode: str = "click"          # open_only | click | shortcut
    focus_point: Optional[list] = None  # [rx, ry] 归一化窗口坐标 (0..1)
    focus_shortcut: str = ""
    scroll_mode: str = "wheel"         # wheel | keyboard
    scroll_point: Optional[list] = None  # [rx, ry] 已学习的滚动区域, 空=内置预设(窗口中心)

    # ── 状态摘要 (SayAll: 「聚焦：… · 翻页：…」) ─────────────────────────
    def focus_summary(self) -> str:
        if self.focus_mode == "open_only":
            return "只打开 App"
        if self.focus_mode == "shortcut":
            return "使用 App 快捷键聚焦"
        # click
        return "聚焦已记录的输入框" if self.focus_point else "需学习"

    def scroll_summary(self) -> str:
        if self.scroll_mode == "keyboard":
            return "内置预设（键盘翻页）"
        if self.scroll_point:
            return "已学习"
        if self.cls in BUILTIN_SCROLL_POINTS:
            return "内置预设（内容区）"
        return "内置预设"

    def status_line(self) -> str:
        return f"聚焦：{self.focus_summary()} · 翻页：{self.scroll_summary()}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "focus_mode": self.focus_mode,
            "focus_point": self.focus_point,
            "focus_shortcut": self.focus_shortcut,
            "scroll_mode": self.scroll_mode,
            "scroll_point": self.scroll_point,
        }

    @classmethod
    def from_dict(cls, cls_name: str, data: dict) -> "AppFocusScrollProfile":
        data = data or {}
        fp = data.get("focus_point")
        sp = data.get("scroll_point")
        return cls(
            cls=cls_name,
            name=str(data.get("name", "") or cls_name),
            focus_mode=str(data.get("focus_mode", "click") or "click"),
            focus_point=[float(fp[0]), float(fp[1])] if fp else None,
            focus_shortcut=str(data.get("focus_shortcut", "") or ""),
            scroll_mode=str(data.get("scroll_mode", "wheel") or "wheel"),
            scroll_point=[float(sp[0]), float(sp[1])] if sp else None,
        )


class FocusScrollStore:
    """按 App 的聚焦与翻页配置仓库 (app_profiles.yaml)。"""

    def __init__(self, path: Path = APP_PROFILES_PATH) -> None:
        self.path = path
        self.apps: dict[str, AppFocusScrollProfile] = {}

    def load(self) -> None:
        self.apps = {}
        if not self.path.exists():
            return
        try:
            raw = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError) as exc:
            log.warning("读取 app_profiles.yaml 失败: %s", exc)
            return
        apps = raw.get("apps") if isinstance(raw, dict) else None
        if isinstance(apps, dict):
            for cls_name, data in apps.items():
                key = str(cls_name).strip().lower()
                if not key or not isinstance(data, dict):
                    continue
                self.apps[key] = AppFocusScrollProfile.from_dict(key, data)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        raw = {"apps": {cls: prof.to_dict() for cls, prof in self.apps.items()}}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False),
                       encoding="utf-8")
        os.replace(tmp, self.path)

    # ── 查询 ─────────────────────────────────────────────────────────────
    def get(self, wm_class: str) -> Optional[AppFocusScrollProfile]:
        """按当前窗口 WM_CLASS 查找配置 (精确优先, 其次包含匹配)。"""
        wm = (wm_class or "").strip().lower()
        if not wm:
            return None
        if wm in self.apps:
            return self.apps[wm]
        for cls, prof in self.apps.items():
            if cls and (cls in wm or wm in cls):
                return prof
        return None

    def add(self, cls_name: str, name: str = "") -> AppFocusScrollProfile:
        key = cls_name.strip().lower()
        if not key:
            raise ValueError("窗口类名不能为空")
        if key not in self.apps:
            self.apps[key] = AppFocusScrollProfile(cls=key, name=name or key)
        return self.apps[key]

    def remove(self, cls_name: str) -> bool:
        key = cls_name.strip().lower()
        if key in self.apps:
            del self.apps[key]
            return True
        return False

    def list_profiles(self) -> list[AppFocusScrollProfile]:
        return list(self.apps.values())
