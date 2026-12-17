"""键位方案、组合动作、常用语与鼠标配置的持久化仓库 (profiles.yaml)。

专注小米蓝牙语音遥控器 2 Pro (RC003), 全面对标无线麦 SayAll 2.0.9:
  - custom_mapping_enabled: 自定义按键总开关 (对应图 2 顶部开关)
  - global_keys: 全局按键 (跨方案共享)
  - profiles: App 专属键位方案 (按 X11 WM_CLASS 自动切换)
  - macros: 可复用组合动作列表
  - phrases: 12 条内置双语常用语 (对齐 GetSayAll/sayall-market)
  - mouse: 鼠标模式配置 (指针速度 1-40, 左键/右键绑定)
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

from .actions import Action

log = logging.getLogger(__name__)

PROFILES_PATH = Path.home() / ".config" / "sayall-linux" / "profiles.yaml"

# 无线麦 SayAll 官方 12 条中英双语常用语 (来源: GetSayAll/sayall-market)
BUILTIN_PHRASES: list[dict[str, Any]] = [
    {"id": 1, "zh": "好的", "en": "OK", "slot": "ok"},
    {"id": 2, "zh": "继续", "en": "Continue", "slot": "left"},
    {"id": 3, "zh": "看不懂，说清楚一点", "en": "I don't understand. Explain it more clearly", "slot": "up"},
    {"id": 4, "zh": "按照你的意思做", "en": "Do it the way you suggested", "slot": "right"},
    {"id": 5, "zh": "你的思路可以，按照你的思路来，但是我补充一点：",
     "en": "Your approach works. Let's go with it, but I want to add one thing:", "slot": "down"},
    {"id": 6, "zh": "不对吧？为什么？", "en": "That doesn't seem right. Why?", "slot": ""},
    {"id": 7, "zh": "还有没有别的方案？", "en": "Are there any other options?", "slot": ""},
    {"id": 8, "zh": "如果是你，你会怎么选？", "en": "What would you choose if it were up to you?", "slot": ""},
    {"id": 9, "zh": "总结一下我们刚才的结论", "en": "Summarize what we just concluded", "slot": ""},
    {"id": 10, "zh": "先别做，告诉我你准备怎么做", "en": "Don't do it yet. Tell me how you plan to approach it", "slot": ""},
    {"id": 11, "zh": "你给的方案都不接受，重新考虑", "en": "I don't accept any of these options. Reconsider", "slot": ""},
    {"id": 12, "zh": "确认", "en": "Confirm", "slot": ""},
]


@dataclass
class Profile:
    name: str
    wm_classes: list[str] = field(default_factory=list)
    keys: dict[str, dict[str, Action]] = field(default_factory=dict)

    def action(self, logical: str, gesture: str) -> Optional[Action]:
        return self.keys.get(logical, {}).get(gesture)

    def has_gesture(self, logical: str, gesture: str) -> bool:
        act = self.action(logical, gesture)
        return act is not None and act.kind != "disabled"

    def set(self, logical: str, gesture: str, action: Action) -> None:
        self.keys.setdefault(logical, {})[gesture] = action

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "wm_classes": self.wm_classes,
            "keys": {
                k: {g: a.to_dict() for g, a in gs.items()}
                for k, gs in self.keys.items()
            },
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Profile":
        p = cls(name=data["name"], wm_classes=list(data.get("wm_classes", [])))
        for k, gs in (data.get("keys") or {}).items():
            for g, a in gs.items():
                p.set(k, g, Action.from_dict(a))
        return p


class ProfileStore:
    """方案 + 全局键 + 组合动作 + 常用语 + 鼠标设置的统一持久化仓库。"""

    def __init__(self, path: Path = PROFILES_PATH) -> None:
        self.path = path
        self.profiles: dict[str, Profile] = {}
        self.global_keys: dict[str, dict[str, Action]] = {}
        self.macros: list[dict[str, Any]] = []
        self.phrases: list[dict[str, Any]] = [dict(p) for p in BUILTIN_PHRASES]
        self.mouse: dict[str, Any] = {"speed": 16, "left_key": "ok", "right_key": "back"}
        self.custom_mapping_enabled: bool = True
        self.active: Optional[Profile] = None
        self._active_name: str = ""
        self._preset_names: set[str] = set()

    # ── 持久化 ───────────────────────────────────────────────────────────
    def load(self, presets: dict[str, Profile] | None = None) -> None:
        # 1. 内置预设打底
        self.profiles.clear()
        self._preset_names = set()
        for name, p in (presets or {}).items():
            self.profiles[name] = Profile.from_dict(p.to_dict())
            self._preset_names.add(name)

        self.macros = [
            {
                "id": "macro_stop_ai",
                "name": "双击 Esc 强制停止 AI 回复",
                "steps": [
                    Action.shortcut("Escape", "Esc").to_dict(),
                    {"kind": "shortcut", "value": "Escape", "meta": {"name": "Esc (100ms)", "delay_ms": 100}},
                ],
            },
            {
                "id": "macro_copy_paste",
                "name": "全选并复制",
                "steps": [
                    Action.shortcut("ctrl+a", "全选").to_dict(),
                    {"kind": "shortcut", "value": "ctrl+c", "meta": {"name": "复制", "delay_ms": 80}},
                ],
            },
        ]
        self.phrases = [dict(p) for p in BUILTIN_PHRASES]
        self.mouse = {"speed": 16, "left_key": "ok", "right_key": "back"}
        self.custom_mapping_enabled = True

        # 2. 用户配置覆盖/合并
        if self.path.exists():
            try:
                raw = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
            except (OSError, yaml.YAMLError) as exc:
                log.warning("profiles.yaml 解析失败, 使用预设: %s", exc)
                raw = {}
            for name, data in (raw.get("profiles") or {}).items():
                self.profiles[name] = Profile.from_dict(data)
            if "global_keys" in raw:
                self.global_keys = {
                    k: {g: Action.from_dict(a) for g, a in gs.items()}
                    for k, gs in (raw.get("global_keys") or {}).items()
                }
            if "macros" in raw and isinstance(raw["macros"], list):
                self.macros = list(raw["macros"])
            if "phrases" in raw and isinstance(raw["phrases"], list) and raw["phrases"]:
                self.phrases = [dict(p) for p in raw["phrases"]]
            if isinstance(raw.get("mouse"), dict):
                self.mouse.update(raw["mouse"])
            if "custom_mapping_enabled" in raw:
                self.custom_mapping_enabled = bool(raw["custom_mapping_enabled"])
            self._active_name = str(raw.get("active", ""))

        if "default" not in self.profiles:
            self.profiles["default"] = Profile(name="default")
        if not self.global_keys:
            self._init_global_defaults()

        # ── 迁移/补齐新默认能力 (只填缺失项或旧版默认值, 不覆盖用户自定义) ──
        # 1) 现有方案从预设补齐新增手势 (如 ok 长按=聚焦输入框、音量双击翻页 等)
        for pname, preset in (presets or {}).items():
            prof = self.profiles.get(pname)
            if prof is None:
                continue
            for key, gestures in preset.keys.items():
                for gesture, act in gestures.items():
                    if key not in prof.keys or gesture not in prof.keys[key]:
                        prof.set(key, gesture, act)
            if "long" not in prof.keys.get("menu", {}):
                prof.set("menu", "long", Action.system("phrases_wheel"))

        # 2) Web Coding 专属方案: 旧默认 "下键双击=查找" → "返回键双击=查找 / 下键双击=向下翻页"
        for name in ("zcode", "codex", "cherrystudio", "qoder", "vscode"):
            prof = self.profiles.get(name)
            if prof is None:
                continue
            dd = prof.action("down", "double")
            if dd is not None and dd.kind == "shortcut" and dd.value == "ctrl+f":
                prof.set("back", "double", dd)
                prof.set("down", "double", Action.system("page_down"))
            ld = prof.action("left", "double")
            if ld is not None and ld.kind == "shortcut" and ld.value in ("ctrl+alt+Left", "ctrl+alt+Right"):
                prof.set("left", "double", Action.system("tab_prev"))
            rd = prof.action("right", "double")
            if rd is not None and rd.kind == "shortcut" and rd.value in ("ctrl+alt+Right", "ctrl+alt+Left"):
                prof.set("right", "double", Action.system("tab_next"))

        # 2.5) 「删除到行首」迁移: 旧 ctrl+u 快捷键 → 通用系统动作(shift+Home+BackSpace);
        #      终端方案 返回长按=删除到行首(ctrl+u), 返回双击=中断(Ctrl+C)
        for pname, prof in self.profiles.items():
            bl = prof.action("back", "long")
            if bl is not None and bl.kind == "shortcut" and bl.value == "ctrl+u":
                if pname == "terminal":
                    bl.meta["name"] = "删除到行首"
                else:
                    prof.set("back", "long", Action.system("delete_to_line_start"))
        term = self.profiles.get("terminal")
        if term is not None:
            bl = term.action("back", "long")
            if bl is not None and bl.kind == "shortcut" and bl.value == "ctrl+c":
                term.set("back", "double", Action.shortcut("ctrl+c", "中断 (Ctrl+C)"))
                term.set("back", "long", Action.shortcut("ctrl+u", "删除到行首"))

        # 3) 全局按键迁移: TV 单击旧默认 Alt+Tab → 编码应用轮换; 补齐 电源双击/主页长按
        tv = self.global_keys.setdefault("tv", {})
        if tv.get("single") is not None and tv["single"].kind == "system" and tv["single"].value == "alt_tab":
            tv["single"] = Action.system("cycle_next_app")
        tv.setdefault("double", Action.system("app_switcher"))
        tv.setdefault("long", Action.mouse_toggle())
        power = self.global_keys.setdefault("power", {})
        power.setdefault("single", Action.shortcut("Escape", "Esc"))
        power.setdefault("double", Action.system("cycle_prev_app"))
        home = self.global_keys.setdefault("home", {})
        home.setdefault("single", Action.system("show_desktop"))
        home.setdefault("double", Action.system("esc"))
        home.setdefault("long", Action.system("alt_tab"))
        self.active = self.profiles.get(self._active_name) or self.profiles["default"]
        self._active_name = self.active.name

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "custom_mapping_enabled": self.custom_mapping_enabled,
            "mouse": self.mouse,
            "active": self._active_name,
            "global_keys": {
                k: {g: a.to_dict() for g, a in self.global_keys[k].items()}
                for k in self.global_keys
            },
            "profiles": {n: p.to_dict() for n, p in self.profiles.items()},
            "macros": self.macros,
            "phrases": self.phrases,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
                       encoding="utf-8")
        os.replace(tmp, self.path)

    def _init_global_defaults(self) -> None:
        self.global_keys = {
            "power": {
                "single": Action.shortcut("Escape", "Esc"),
                "double": Action.system("cycle_prev_app"),
            },
            "home": {
                "single": Action.system("show_desktop"),
                "double": Action.system("esc"),
                "long": Action.system("alt_tab"),
            },
            "tv": {
                "single": Action.system("cycle_next_app"),
                "double": Action.system("app_switcher"),
                "long": Action.mouse_toggle(),
            },
        }

    # ── 匹配与解析 ───────────────────────────────────────────────────────
    def match(self, wm_class: str) -> Profile:
        wm_class = (wm_class or "").lower()
        for p in self.profiles.values():
            if p.name == "default":
                continue
            if any(c.lower() in wm_class for c in p.wm_classes if c):
                return p
        return self.profiles["default"]

    def should_delay_single(self, wm_class: str, logical: str) -> bool:
        """是否需要等待双击窗口: 若该键配了有效双击动作才等, 否则单击零延迟立即触发。"""
        if logical in self.global_keys:
            g_act = self.global_keys[logical].get("double")
            if g_act and g_act.kind != "disabled":
                return True
        return self.match(wm_class).has_gesture(logical, "double")

    def resolve_action(self, wm_class: str, logical: str, gesture: str) -> Optional[Action]:
        if logical in self.global_keys:
            act = self.global_keys[logical].get(gesture)
            if act and act.kind != "disabled":
                return act
        return self.match(wm_class).action(logical, gesture)

    def set_active(self, wm_class: str) -> bool:
        p = self.match(wm_class)
        if p.name == self._active_name:
            return False
        self.active = p
        self._active_name = p.name
        log.info("切换键位方案 -> %s (窗口: %s)", p.name, wm_class)
        return True

    def add_profile(self, name: str, wm_classes: list[str]) -> Profile:
        p = Profile(name=name, wm_classes=wm_classes)
        self.profiles[name] = p
        return p

    def duplicate_profile(self, src_name: str, new_name: str) -> Optional[Profile]:
        src = self.profiles.get(src_name)
        if src is None or new_name in self.profiles:
            return None
        p = Profile.from_dict(src.to_dict())
        p.name = new_name
        self.profiles[new_name] = p
        return p

    def delete_profile(self, name: str) -> bool:
        if name == "default" or name not in self.profiles:
            return False
        del self.profiles[name]
        return True
