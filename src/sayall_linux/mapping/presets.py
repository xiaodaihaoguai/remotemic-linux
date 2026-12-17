"""内置键位方案预设 — Linux 适配版 (对标 SayAll Market 10 键极简方案思路)。

原则:
  - 核心键 (方向/确认/返回/音量) 只绑单击 + 长按, 不绑双击 → 单击零延迟即时生效;
    需要更多动作时从「选择动作」功能清单里挑选或自行增加。
  - 长按动作支持按住连发: 长按 上/下 = 上/下翻页 (0.9 屏, 按住连续翻页);
    音量 +/− 单击 = 滚动 3 行, 按住连续滚动。
  - 浏览器/终端/AI 工具快捷键按各自通用快捷键适配。
"""
from __future__ import annotations

from .actions import Action
from .profiles import Profile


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

    # ── default: 全场景直觉映射 (核心键零延迟) ────────────────────────
    d = Profile(name="default")
    _arrows(d)
    d.set("up", "long", Action.system("page_up"))                    # 长按翻页 (可连发)
    d.set("down", "long", Action.system("page_down"))
    d.set("ok", "long", Action.system("focus_input"))                # 长按聚焦输入框
    d.set("back", "long", Action.system("delete_to_line_start"))     # 长按删除到行首
    d.set("menu", "single", Action.system("phrases_wheel"))
    d.set("menu", "long", Action.system("phrases_wheel"))
    presets["default"] = d

    # ── terminal ─────────────────────────────────────────────────────
    t = Profile(name="terminal", wm_classes=[
        "gnome-terminal", "alacritty", "kitty", "wezterm", "xterm",
        "tilix", "konsole", "terminator", "xfce4-terminal", "foot", "st",
    ])
    _arrows(t)
    t.set("up", "long", Action.system("page_up"))
    t.set("down", "long", Action.system("page_down"))
    t.set("left", "long", Action.shortcut("ctrl+Left", "词左跳"))
    t.set("right", "long", Action.shortcut("ctrl+Right", "词右跳"))
    t.set("ok", "long", Action.shortcut("ctrl+c", "中断 (Ctrl+C)"))   # 长按确定=中断命令
    t.set("back", "long", Action.shortcut("ctrl+u", "删除到行首"))    # 终端里 Ctrl+U 删到行首
    t.set("menu", "single", Action.shortcut("ctrl+shift+t", "新标签"))
    t.set("menu", "double", Action.shortcut("ctrl+shift+w", "关标签"))
    t.set("menu", "long", Action.system("phrases_wheel"))
    presets["terminal"] = t

    # ── AI 编程客户端通用方案 (ZCode/Codex/CherryStudio/Qoder/VS Code) ─
    ai_wm = {
        "zcode": ["zcode"],
        "codex": ["codex", "openai"],
        "cherrystudio": ["cherry", "cherrystudio"],
        "qoder": ["qoder"],
        "vscode": ["code", "vscode", "visual studio code"],
    }
    # Web Coding 专属高频键位 (核心键零延迟, 长按不占用单击判定):
    #   音量 +/− 单击 = 滚动 3 行, 按住连续滚动 (翻页用 上/下 长按)
    #   上/下 长按 = 上/下翻页 (可连发); 左/右 长按 = 上/下一标签/会话
    #   确定 长按 = 聚焦输入框; 返回 长按 = 删除到行首
    #   菜单 单击 = 命令面板; 双击 = 新建会话; 长按 = 常用语轮盘
    for name, wm in ai_wm.items():
        a = Profile(name=name, wm_classes=wm)
        _arrows(a)
        a.set("volume_up", "single", Action.system("scroll_up"))
        a.set("volume_down", "single", Action.system("scroll_down"))
        a.set("volume_up", "long", Action.system("scroll_top"))          # 长按音量+ = 滚到顶部
        a.set("volume_down", "long", Action.system("scroll_bottom"))     # 长按音量- = 滚到底部
        a.set("up", "long", Action.system("page_up"))
        a.set("down", "long", Action.system("page_down"))
        a.set("left", "long", Action.system("tab_prev"))
        a.set("right", "long", Action.system("tab_next"))
        a.set("ok", "long", Action.system("focus_input"))
        a.set("back", "long", Action.system("delete_to_line_start"))
        a.set("menu", "single", Action.shortcut("ctrl+shift+p", "命令面板"))
        a.set("menu", "double", Action.shortcut("ctrl+n", "新建会话"))
        a.set("menu", "long", Action.system("phrases_wheel"))
        presets[name] = a

    # ── chrome / 浏览器 ──────────────────────────────────────────────
    c = Profile(name="chrome", wm_classes=[
        "google-chrome", "chromium", "firefox", "microsoft-edge", "brave-browser",
    ])
    _arrows(c)
    c.set("up", "long", Action.system("page_up"))
    c.set("down", "long", Action.system("page_down"))
    c.set("left", "long", Action.system("tab_prev"))
    c.set("right", "long", Action.system("tab_next"))
    c.set("back", "long", Action.system("delete_to_line_start"))
    c.set("menu", "single", Action.shortcut("ctrl+l", "地址栏"))
    c.set("menu", "double", Action.shortcut("ctrl+w", "关标签"))
    c.set("menu", "long", Action.system("phrases_wheel"))
    presets["chrome"] = c

    return presets
