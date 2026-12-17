"""内置键位方案预设 — Linux 适配版 (对标 SayAll Market 10 键极简方案思路)。

原则: 只使用目标应用已有的通用快捷键, 不为臆想的快捷键兜底。
单击保持直觉 (方向/回车/退格), 双击/长按放高频操作。
"""
from __future__ import annotations

from .actions import Action
from .profiles import Profile


def _profile(name: str, wm: list[str], mapping: dict) -> Profile:
    p = Profile(name=name, wm_classes=wm)
    for key, gestures in mapping.items():
        for gesture, action in gestures.items():
            p.set(key, gesture, action)
    return p


def _arrows(p) -> None:
    """四向+确认+返回+音量的基础单击映射 (所有方案共享的直觉层)。"""
    p.set("up", "single", Action.shortcut("Up"))
    p.set("down", "single", Action.shortcut("Down"))
    p.set("left", "single", Action.shortcut("Left"))
    p.set("right", "single", Action.shortcut("Right"))
    p.set("ok", "single", Action.shortcut("Return"))
    p.set("back", "single", Action.shortcut("BackSpace"))
    p.set("volume_up", "single", Action.system("volume_up"))
    p.set("volume_down", "single", Action.system("volume_down"))


def build_presets() -> dict[str, Profile]:
    presets: dict[str, Profile] = {}

    # ── default: 全场景直觉映射 ──────────────────────────────────────
    d = Profile(name="default")
    _arrows(d)
    d.set("back", "long", Action.system("delete_to_line_start"))        # 长按删除到行首
    d.set("volume_up", "double", Action.system("page_up"))
    d.set("volume_down", "double", Action.system("page_down"))
    d.set("menu", "single", Action.system("phrases_wheel"))
    d.set("menu", "long", Action.system("phrases_wheel"))
    presets["default"] = d

    # ── terminal ─────────────────────────────────────────────────────
    t = Profile(name="terminal", wm_classes=[
        "gnome-terminal", "alacritty", "kitty", "wezterm", "xterm",
        "tilix", "konsole", "terminator", "xfce4-terminal", "foot", "st",
    ])
    _arrows(t)
    t.set("back", "long", Action.shortcut("ctrl+c", "中断 (Ctrl+C)"))
    t.set("left", "double", Action.shortcut("ctrl+Left", "词左跳"))
    t.set("right", "double", Action.shortcut("ctrl+Right", "词右跳"))
    t.set("up", "double", Action.system("page_up"))
    t.set("down", "double", Action.system("page_down"))
    t.set("ok", "double", Action.shortcut("ctrl+l", "清屏"))
    t.set("menu", "single", Action.shortcut("ctrl+shift+t", "新标签"))
    t.set("menu", "double", Action.shortcut("ctrl+shift+w", "关标签"))
    presets["terminal"] = t

    # ── AI 编程客户端通用方案 (ZCode/Codex/CherryStudio/Qoder/VS Code) ─
    ai_wm = {
        "zcode": ["zcode"],
        "codex": ["codex", "openai"],
        "cherrystudio": ["cherry", "cherrystudio"],
        "qoder": ["qoder"],
        "vscode": ["code", "vscode", "visual studio code"],
    }
    for name, wm in ai_wm.items():
        a = Profile(name=name, wm_classes=wm)
        _arrows(a)
        a.set("back", "long", Action.system("delete_to_line_start"))
        a.set("down", "double", Action.shortcut("ctrl+f", "查找"))
        a.set("left", "double", Action.shortcut("ctrl+alt+Left", "后退"))
        a.set("right", "double", Action.shortcut("ctrl+alt+Right", "前进"))
        a.set("ok", "double", Action.shortcut("ctrl+Return", "Ctrl+回车"))
        a.set("menu", "single", Action.shortcut("ctrl+shift+p", "命令面板"))
        a.set("menu", "double", Action.shortcut("ctrl+n", "新建会话"))
        a.set("menu", "long", Action.system("phrases_wheel"))
        presets[name] = a

    # ── chrome / 浏览器 ──────────────────────────────────────────────
    c = Profile(name="chrome", wm_classes=[
        "google-chrome", "chromium", "firefox", "microsoft-edge", "brave-browser",
    ])
    _arrows(c)
    c.set("back", "double", Action.shortcut("ctrl+t", "新标签"))
    c.set("left", "double", Action.system("tab_prev"))
    c.set("right", "double", Action.system("tab_next"))
    c.set("volume_up", "double", Action.system("scroll_top"))
    c.set("volume_down", "double", Action.system("scroll_bottom"))
    c.set("menu", "single", Action.shortcut("ctrl+l", "地址栏"))
    c.set("menu", "double", Action.shortcut("ctrl+w", "关标签"))
    presets["chrome"] = c

    return presets
