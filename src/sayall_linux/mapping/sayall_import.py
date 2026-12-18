"""无线麦 SayAll `.sayall` 键位方案文件导入器 (sayall-transfer 1.0)。

将 macOS 平台的方案 (如 SayAll Market v1.0.14 的 12 套 App 方案) 转换为
Linux 键位方案:
  - 快捷键: macOS keyCode + modifier → xdotool 键名; ⌘ Command / ⌃ Control
    统一映射为 Ctrl, ⌥ Option → Alt, ⇧ Shift → Shift (Linux 应用习惯)。
  - host 动作: pageUp / pageDown / scrollTop 等 → 对应 Linux 系统动作。
  - 应用标识 (Bundle ID) → Linux WM_CLASS (已知应用映射表, 其余取末段小写)。
  - 目标 kind 为 disabled / shortcut / host 完整支持; macro / phrase / 未知
    动作给出警告并设为禁用。
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from .actions import Action
from .profiles import Profile

log = logging.getLogger(__name__)

# macOS ANSI 虚拟键码 → xdotool keysym 名
MAC_KEYCODES: dict[int, str] = {
    0: "a", 1: "s", 2: "d", 3: "f", 4: "h", 5: "g", 6: "z", 7: "x", 8: "c", 9: "v",
    11: "b", 12: "q", 13: "w", 14: "e", 15: "r", 16: "y", 17: "t",
    18: "1", 19: "2", 20: "3", 21: "4", 22: "6", 23: "5", 24: "equal", 25: "9",
    26: "7", 27: "minus", 28: "8", 29: "0", 30: "bracketright", 31: "o", 32: "u",
    33: "bracketleft", 34: "i", 35: "p", 36: "Return", 37: "l", 38: "j",
    39: "apostrophe", 40: "k", 41: "semicolon", 42: "backslash", 43: "comma",
    44: "slash", 45: "n", 46: "m", 47: "period", 48: "Tab", 49: "space",
    50: "grave", 51: "BackSpace", 53: "Escape", 64: "F17", 65: "KP_Decimal",
    67: "KP_Multiply", 69: "KP_Add", 71: "KP_Clear", 75: "KP_Divide",
    76: "KP_Enter", 78: "KP_Subtract", 79: "F18", 80: "F19", 82: "KP_0",
    83: "KP_1", 84: "KP_2", 85: "KP_3", 86: "KP_4", 87: "KP_5", 88: "KP_6",
    89: "KP_7", 91: "KP_8", 92: "KP_9", 96: "F5", 97: "F6", 98: "F7",
    99: "F3", 100: "F8", 101: "F9", 103: "F11", 105: "F13", 107: "F14",
    109: "F10", 111: "F12", 113: "F15", 114: "Insert", 115: "Home",
    116: "Prior", 117: "Delete", 118: "F4", 119: "End", 120: "F2",
    121: "Next", 122: "F1", 123: "Left", 124: "Right", 125: "Down", 126: "Up",
}

_MAC_MODIFIERS = {
    "command": "ctrl",
    "commandright": "ctrl",
    "control": "ctrl",
    "controlright": "ctrl",
    "option": "alt",
    "optionright": "alt",
    "shift": "shift",
    "shiftright": "shift",
    "super": "super",
}

# SayAll host 内建动作 → 我们的 system action id
_HOST_ACTIONS = {
    "pageUp": "page_up",
    "pageDown": "page_down",
    "scrollUp": "scroll_up",
    "scrollDown": "scroll_down",
    "scrollTop": "scroll_top",
    "scrollBottom": "scroll_bottom",
    "tabNext": "tab_next",
    "tabPrev": "tab_prev",
    "escape": "esc",
    "esc": "esc",
    "deleteToLineStart": "delete_to_line_start",
    "showDesktop": "show_desktop",
    "volumeUp": "volume_up",
    "volumeDown": "volume_down",
    "mute": "mute",
    "playPause": "media_play_pause",
    "mediaPlayPause": "media_play_pause",
    "previousTrack": "media_prev",
    "nextTrack": "media_next",
}

# macOS Bundle ID → Linux WM_CLASS 候选
BUNDLE_TO_WMCLASS: dict[str, list[str]] = {
    "com.openai.codex": ["codex"],
    "com.anthropic.claudefordesktop": ["claude"],
    "com.tencent.workbuddy.mac": ["workbuddy"],
    "com.workbuddy.workbuddy": ["workbuddy"],
    "com.tencent.xinWeChat": ["wechat"],
    "com.lemon.lvpro": ["jianying"],
    "com.bytedance.douyin.desktop": ["douyin"],
    "com.google.Chrome": ["google-chrome", "chromium"],
    "com.netease.163music": ["netease-cloud-music"],
    "com.kingsoft.wpsoffice.mac": ["wps"],
    "com.cmuxterm.app": ["gnome-terminal", "alacritty", "kitty", "wezterm", "xterm"],
    "com.qoder.app": ["qoder"],
    "com.deepseek.dsh": ["deepseek", "codex"],
    "com.microsoft.VSCode": ["code", "vscode"],
}

_GESTURES = {
    "singlePress": "single",
    "doublePress": "double",
    "longPress": "long",
    "longPressStart": "long",
    "longPressRepeat": "long_repeat",
    "press": "single",
}

_CONTROLS = {
    "up", "down", "left", "right", "ok", "back", "home", "menu",
    "volume-up", "volume-down", "power", "tv",
}


def translate_shortcut(key_code: int | str, modifiers: list[str] | None) -> str | None:
    """macOS keyCode + modifiers → xdotool 键组合字符串 (如 'ctrl+shift+p')。"""
    try:
        key = MAC_KEYCODES.get(int(key_code))
    except (TypeError, ValueError):
        return None
    if not key:
        return None
    mods: list[str] = []
    for m in modifiers or []:
        mm = _MAC_MODIFIERS.get(str(m).lower())
        if mm and mm not in mods:
            mods.append(mm)
    return "+".join(mods + [key])


def _bundle_to_wm_classes(bundle_ids: list[str]) -> list[str]:
    out: list[str] = []
    for bid in bundle_ids or []:
        bid = str(bid)
        mapped = BUNDLE_TO_WMCLASS.get(bid)
        if mapped:
            for cls in mapped:
                if cls not in out:
                    out.append(cls)
        else:
            tail = bid.rsplit(".", 1)[-1].lower()
            if tail and tail not in out:
                out.append(tail)
    return out


def _resolve_target(target: dict | None, shortcuts: dict[str, dict],
                    warnings: list[str]) -> Action:
    if not target:
        return Action.disabled()
    kind = str(target.get("kind", ""))
    if kind in ("disabled", "none", ""):
        return Action.disabled()
    if kind == "shortcut":
        ref = target.get("referenceID") or target.get("id")
        sc = shortcuts.get(str(ref))
        if not sc:
            warnings.append(f"找不到快捷键引用: {ref}")
            return Action.disabled()
        keys = translate_shortcut(sc.get("keyCode"), sc.get("modifiers") or [])
        if not keys:
            warnings.append(f"无法转换快捷键 keyCode={sc.get('keyCode')}")
            return Action.disabled()
        name = str(sc.get("displayName") or sc.get("keyLabel") or keys)
        return Action.shortcut(keys, name)
    if kind == "host":
        action_id = str(target.get("actionID", ""))
        mapped = _HOST_ACTIONS.get(action_id)
        if mapped:
            return Action.system(mapped)
        warnings.append(f"暂不支持的 host 动作: {action_id}")
        return Action.disabled()
    if kind == "phrase":
        text = target.get("text") or target.get("content") or ""
        return Action.phrase(str(text)) if text else Action.disabled()
    warnings.append(f"暂不支持的动作类型: {kind}")
    return Action.disabled()


def import_sayall_data(data: dict[str, Any]) -> tuple[Profile, list[str]]:
    """将解析后的 sayall-transfer JSON 转为 Linux Profile。"""
    if data.get("format") != "sayall-transfer":
        raise ValueError("不是有效的 .sayall 文件 (缺少 format: sayall-transfer)")
    if data.get("type") not in (None, "buttonProfile"):
        raise ValueError(f"不支持的 .sayall 类型: {data.get('type')}")
    prof_data = data.get("profile") or {}
    warnings: list[str] = []
    deps = data.get("dependencies") or {}
    shortcuts = {str(sc.get("id", "")): sc for sc in (deps.get("shortcuts") or []) if isinstance(sc, dict)}
    shortcuts.pop("", None)

    name = str(prof_data.get("name") or "imported").strip() or "imported"
    bundle_ids = prof_data.get("applicationBundleIdentifiers") or []
    wm_classes = _bundle_to_wm_classes(bundle_ids)
    profile = Profile(name=name, wm_classes=wm_classes)

    for binding in prof_data.get("bindings") or []:
        if not isinstance(binding, dict):
            continue
        control = str(binding.get("controlID", ""))
        gesture = _GESTURES.get(str(binding.get("gesture", "singlePress")), "single")
        if control not in _CONTROLS:
            warnings.append(f"跳过未知按键: {control}")
            continue
        if control == "voice":
            continue
        action = _resolve_target(binding.get("target"), shortcuts, warnings)
        logical = control.replace("-", "_")   # volume-up -> volume_up
        if action.kind != "disabled":
            profile.set(logical, gesture, action)
    return profile, warnings


def import_sayall_file(path: str | Path) -> tuple[Profile, list[str]]:
    """读取 .sayall 文件并转换为 Profile。"""
    raw = Path(path).read_text(encoding="utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 解析失败: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("文件内容不是 JSON 对象")
    return import_sayall_data(data)
