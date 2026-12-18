"""动作模型与执行器 — 映射的最小执行单元。

动作类型 (对标无线麦 SayAll 2.0.9):
  shortcut   快捷键组合 (xdotool key 语法)
  system     内建系统动作: volume_up/down/mute, show_desktop, alt_tab,
             page_up/page_down, scroll_up/scroll_down, tab_prev/tab_next, esc,
             delete_to_line_start, media_play_pause, media_prev, media_next
  app        唤起/切换到指定 WM_CLASS 窗口
  mouse      切换鼠标模式 (toggle)
  phrase     输入常用语 (粘贴上屏)
  macro      组合动作 (多步骤序列 + 步骤间延迟)
  disabled   禁用
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from ..platform import x11_injector

log = logging.getLogger(__name__)

# 内建系统动作: 标识符 -> (中文显示名, xdotool key 或内部指令)
SYSTEM_ACTIONS: dict[str, tuple[str, str]] = {
    "volume_up": ("系统音量 +", "XF86AudioRaiseVolume"),
    "volume_down": ("系统音量 -", "XF86AudioLowerVolume"),
    "mute": ("系统静音", "XF86AudioMute"),
    "page_up": ("向上翻页", "Prior"),
    "page_down": ("向下翻页", "Next"),
    "page_up_half": ("向上翻半屏", "Prior"),
    "page_down_half": ("向下翻半屏", "Next"),
    "scroll_up": ("向上滚动 (3 行)", "__scroll_up__"),
    "scroll_down": ("向下滚动 (3 行)", "__scroll_down__"),
    "scroll_top": ("跳到最顶", "Home"),
    "scroll_bottom": ("跳到最底", "End"),
    "tab_prev": ("上一个标签页", "ctrl+shift+Tab"),
    "tab_next": ("下一个标签页", "ctrl+Tab"),
    "esc": ("Esc (取消/停止)", "Escape"),
    "delete_to_line_start": ("删到行首", "ctrl+u"),
    "show_desktop": ("显示桌面", "super+d"),
    "alt_tab": ("切换应用", "alt+Tab"),
    "alt_tab_prev": ("Alt+Tab 反向", "shift+alt+Tab"),
    "overview": ("查看所有窗口", "Super_L"),
    "media_play_pause": ("播放 / 暂停", "XF86AudioPlay"),
    "media_prev": ("上一曲", "XF86AudioPrev"),
    "media_next": ("下一曲", "XF86AudioNext"),
    "phrases_wheel": ("打开快捷短语盘", "__phrases_wheel__"),
    "app_switcher": ("快速切换应用", "__app_switcher__"),
    "focus_input": ("定位输入框", "__focus_input__"),
    "cycle_next_app": ("切换下一个 AI 工具", "__cycle_next_app__"),
    "cycle_prev_app": ("切换上一个 AI 工具", "__cycle_prev_app__"),
}


def pretty_keys(keys: str) -> str:
    """把 xdotool 语法快捷键转为简洁中文/符号展示。"""
    mod_map = {"ctrl": "Ctrl", "shift": "Shift", "alt": "Alt", "super": "Super"}
    key_map = {
        "Return": "回车", "BackSpace": "退格", "Escape": "Esc",
        "Up": "↑", "Down": "↓", "Left": "←", "Right": "→",
        "Page_Up": "PageUp", "Page_Down": "PageDown", "space": "空格",
    }
    out = []
    for part in keys.split("+"):
        if part in mod_map:
            out.append(mod_map[part])
        elif part in key_map:
            out.append(key_map[part])
        elif len(part) == 1 and part.isalpha():
            out.append(part.upper())
        else:
            out.append(part)
    return "+".join(out)


@dataclass
class Action:
    kind: str                                   # shortcut/system/app/mouse/phrase/macro/disabled
    value: Any = None
    meta: dict = field(default_factory=dict)    # name / delay_ms / steps 等

    @classmethod
    def shortcut(cls, keys: str, name: str = "") -> "Action":
        return cls(kind="shortcut", value=keys, meta={"name": name or keys})

    @classmethod
    def system(cls, action_id: str, name: str = "") -> "Action":
        label = name or (SYSTEM_ACTIONS[action_id][0] if action_id in SYSTEM_ACTIONS else action_id)
        return cls(kind="system", value=action_id, meta={"name": label})

    @classmethod
    def app(cls, wm_class: str, name: str = "") -> "Action":
        return cls(kind="app", value=wm_class, meta={"name": name or wm_class})

    @classmethod
    def mouse_toggle(cls) -> "Action":
        return cls(kind="mouse", value="toggle", meta={"name": "切换鼠标模式"})

    @classmethod
    def phrase(cls, text: str, name: str = "") -> "Action":
        short = name or (text[:14] + "…" if len(text) > 14 else text)
        return cls(kind="phrase", value=text, meta={"name": short})

    @classmethod
    def macro(cls, steps: list[dict], name: str = "") -> "Action":
        return cls(kind="macro", value=steps, meta={"name": name or f"{len(steps)} 步组合动作"})

    @classmethod
    def disabled(cls) -> "Action":
        return cls(kind="disabled", value=None, meta={"name": "无动作"})

    def display(self) -> str:
        if self.kind == "disabled":
            return "无动作"
        if self.kind == "shortcut":
            name = self.meta.get("name")
            val = str(self.value or "")
            if name and name != val:
                return name
            return pretty_keys(val) if val else "快捷键"
        if self.kind == "system":
            return self.meta.get("name") or SYSTEM_ACTIONS.get(self.value, (self.value, ""))[0]
        if self.kind == "app":
            return f"打开 {self.meta.get('name') or self.value}"
        if self.kind == "mouse":
            return "切换鼠标模式"
        if self.kind == "phrase":
            return f"快捷短语: {self.meta.get('name') or str(self.value)[:10]}"
        if self.kind == "macro":
            return f"组合: {self.meta.get('name') or len(self.value or [])}"
        return "无动作"

    def to_dict(self) -> dict:
        if self.kind == "macro":
            steps = []
            for s in self.value or []:
                if isinstance(s, Action):
                    steps.append(s.to_dict())
                elif isinstance(s, dict):
                    steps.append(s)
            return {"kind": "macro", "value": steps, "meta": self.meta}
        return {"kind": self.kind, "value": self.value, "meta": self.meta}

    @classmethod
    def from_dict(cls, data: dict | None) -> "Action":
        if not data:
            return cls.disabled()
        kind = data.get("kind", "disabled")
        if kind == "macro":
            steps = []
            for item in data.get("value") or []:
                if isinstance(item, dict):
                    steps.append(item)
            return cls(kind="macro", value=steps, meta=dict(data.get("meta", {})))
        return cls(kind=kind, value=data.get("value"), meta=dict(data.get("meta", {})))


class ActionExecutor:
    """执行动作 (async 接口, 供手势回调直接 await)。"""

    def __init__(self, callbacks: Optional[dict[str, Callable]] = None) -> None:
        self.callbacks = callbacks or {}

    async def execute(self, action: Action) -> None:
        kind = action.kind
        if kind == "disabled":
            return
        if kind == "shortcut":
            await asyncio.to_thread(x11_injector.send_keys, str(action.value))
        elif kind == "system":
            await self._system(str(action.value))
        elif kind == "app":
            wm = str(action.value or "")
            if wm:
                ok = await asyncio.to_thread(x11_injector.activate_window_by_class, wm)
                if not ok:
                    # 某些应用支持按可执行名直接拉起 (仅白名单常见应用)
                    launch_cmd = APP_LAUNCH_FALLBACK.get(wm.lower())
                    if launch_cmd:
                        await asyncio.to_thread(x11_injector.launch_detached, launch_cmd)
        elif kind == "mouse":
            cb = self.callbacks.get("toggle_mouse_mode")
            if cb:
                await cb()
        elif kind == "phrase":
            text = str(action.value or "")
            if text:
                await asyncio.to_thread(x11_injector.paste_text, text)
        elif kind == "macro":
            steps = action.value or []
            for step in steps[:50]:   # 上限保护, 避免循环失控
                if isinstance(step, dict):
                    act = Action.from_dict(step)
                elif isinstance(step, Action):
                    act = step
                else:
                    continue
                if act.kind == "macro":
                    continue          # 避免深层递归
                await self.execute(act)
                delay_ms = float(act.meta.get("delay_ms", 80))
                if delay_ms > 0:
                    await asyncio.sleep(min(delay_ms, 5000.0) / 1000.0)
        else:
            log.warning("未知动作类型: %s", kind)

    async def _system(self, action_id: str) -> None:
        if action_id == "delete_to_line_start":
            # 通用实现: 选中到行首再删除 (VS Code/Electron/浏览器/GTK 输入框都生效;
            # 旧实现 ctrl+u 在 VS Code 是撤销光标位置, 在浏览器/Electron 输入框无效)
            await asyncio.to_thread(x11_injector.send_keys, "shift+Home")
            await asyncio.to_thread(x11_injector.send_keys, "BackSpace")
        elif action_id in ("scroll_up", "scroll_down"):
            cb = self.callbacks.get("scroll_page")
            if cb:
                await cb("up" if action_id == "scroll_up" else "down", "scroll")
            else:
                await asyncio.to_thread(x11_injector.mouse_scroll, 1, action_id == "scroll_down")
        elif action_id in ("page_up_half", "page_down_half"):
            cb = self.callbacks.get("scroll_page")
            if cb:
                await cb("up" if action_id == "page_up_half" else "down", "half")
        elif action_id in ("scroll_top", "scroll_bottom"):
            cb = self.callbacks.get("scroll_page")
            if cb:
                await cb("up" if action_id == "scroll_top" else "down",
                         "top" if action_id == "scroll_top" else "bottom")
            else:
                await asyncio.to_thread(x11_injector.send_keys,
                                        "ctrl+Home" if action_id == "scroll_top" else "ctrl+End")
        elif action_id == "phrases_wheel":
            cb = self.callbacks.get("open_phrases_wheel")
            if cb:
                await cb()
        elif action_id == "alt_tab":
            # Alt+Tab 循环切换 (按住式): 引擎回调接管; 无回调时退化为单次 alt+Tab
            cb = self.callbacks.get("alt_tab")
            if cb:
                await cb()
            else:
                await asyncio.to_thread(x11_injector.send_keys, "alt+Tab")
        elif action_id == "app_switcher":
            cb = self.callbacks.get("open_app_switcher")
            if cb:
                await cb()
        elif action_id == "focus_input":
            cb = self.callbacks.get("focus_input")
            if cb:
                await cb()
        elif action_id in ("cycle_next_app", "cycle_prev_app"):
            cb = self.callbacks.get("cycle_app")
            if cb:
                await cb(1 if action_id == "cycle_next_app" else -1)
        elif action_id in ("page_up", "page_down"):
            cb = self.callbacks.get("scroll_page")
            if cb:
                await cb("up" if action_id == "page_up" else "down", "page")
            else:
                _, keys = SYSTEM_ACTIONS[action_id]
                await asyncio.to_thread(x11_injector.send_keys, keys)
        elif action_id in SYSTEM_ACTIONS:
            _, keys = SYSTEM_ACTIONS[action_id]
            await asyncio.to_thread(x11_injector.send_keys, keys)
        else:
            log.warning("未知系统动作: %s", action_id)


# 常见应用未运行时的兜底拉起命令
APP_LAUNCH_FALLBACK: dict[str, list[str]] = {
    "zcode": ["zcode"],
    "code": ["code"],
    "vscode": ["code"],
    "google-chrome": ["google-chrome"],
    "chrome": ["google-chrome"],
    "gnome-terminal": ["gnome-terminal"],
}


class MouseController:
    """鼠标模式: 方向键移动指针 (支持按住连续移动), OK 左键, 返回右键, 速度可调。"""

    def __init__(self, speed: int = 16, left_key: str = "ok",
                 right_key: str = "back") -> None:
        self.enabled = False
        self.speed = max(1, min(40, int(speed)))
        self.left_key = left_key
        self.right_key = right_key

    async def handle(self, logical: str, gesture: str) -> bool:
        """鼠标模式下处理按键; 返回 True 表示已消费。"""
        if not self.enabled:
            return False
        move = {
            "up": (0, -self.speed),
            "down": (0, self.speed),
            "left": (-self.speed, 0),
            "right": (self.speed, 0),
        }.get(logical)
        if move and gesture in ("press", "long_press_start", "long_press_repeat"):
            await asyncio.to_thread(x11_injector.mouse_move_relative, *move)
            return True
        if gesture == "press" and logical == self.left_key:
            await asyncio.to_thread(x11_injector.mouse_click, 1)
            return True
        if gesture == "press" and logical == self.right_key:
            await asyncio.to_thread(x11_injector.mouse_click, 3)
            return True
        return False
