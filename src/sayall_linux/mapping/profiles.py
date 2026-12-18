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
PRESET_VERSION = 5

# 内置 12 条中英双语快捷短语 (自写文案)
BUILTIN_PHRASES: list[dict[str, Any]] = [
    {"id": 1, "zh": "好的，明白", "en": "OK, got it", "slot": "ok"},
    {"id": 2, "zh": "请继续往下说", "en": "Please go on", "slot": "left"},
    {"id": 3, "zh": "这部分没看懂，再解释一下", "en": "This part is unclear, explain it again", "slot": "up"},
    {"id": 4, "zh": "按你说的办", "en": "Let's do what you said", "slot": "right"},
    {"id": 5, "zh": "思路不错，我补充一点：",
     "en": "Good direction, one addition:", "slot": "down"},
    {"id": 6, "zh": "这个结论的依据是什么？", "en": "What is this conclusion based on?", "slot": ""},
    {"id": 7, "zh": "还有没有其他思路？", "en": "Any other approaches?", "slot": ""},
    {"id": 8, "zh": "换成你会怎么做？", "en": "What would you do instead?", "slot": ""},
    {"id": 9, "zh": "把刚才的要点整理成结论", "en": "Summarize the key points we just reached", "slot": ""},
    {"id": 10, "zh": "先别动手，说说你的计划", "en": "Don't act yet, tell me your plan", "slot": ""},
    {"id": 11, "zh": "这几条都不太行，换个方向", "en": "None of these work, try a different direction", "slot": ""},
    {"id": 12, "zh": "确认，开始吧", "en": "Confirmed, let's begin", "slot": ""},
]


def default_ai_tools() -> list[dict[str, Any]]:
    """默认参与「切换下一个 AI 工具」的工具清单 (顺序即轮换顺序)。"""
    return [
        {"name": "ZCode", "cls": "zcode", "aliases": [], "enabled": True},
        {"name": "Qoder", "cls": "qoder-cn-ide", "aliases": ["qoder"], "enabled": True},
        {"name": "VS Code", "cls": "code", "aliases": ["code-insiders", "vscodium"], "enabled": True},
        {"name": "Cherry Studio", "cls": "cherrystudio", "aliases": [], "enabled": True},
        {"name": "Codex", "cls": "codex", "aliases": [], "enabled": True},
        {"name": "Cursor", "cls": "cursor", "aliases": [], "enabled": True},
        {"name": "Claude", "cls": "claude", "aliases": [], "enabled": True},
        {"name": "OpenCode", "cls": "opencode", "aliases": [], "enabled": True},
        {"name": "DeepSeek", "cls": "deepseek", "aliases": [], "enabled": True},
    ]


def normalize_ai_tool(data: dict[str, Any]) -> Optional[dict[str, Any]]:
    """规范化一条 AI 工具配置: {name, cls, aliases, enabled}。"""
    if not isinstance(data, dict):
        return None
    name = str(data.get("name") or "").strip()
    raw_cls = str(data.get("cls") or "").strip().lower()
    classes = [c.strip() for c in raw_cls.split(",") if c.strip()]
    if not classes and not name:
        return None
    aliases: list[str] = []
    raw_alias = data.get("aliases") or []
    if isinstance(raw_alias, str):
        raw_alias = raw_alias.split(",")
    try:
        for a in raw_alias:
            a = str(a).strip().lower()
            if a and a not in aliases:
                aliases.append(a)
    except TypeError:
        pass
    cls = classes[0] if classes else name.lower()
    for extra in classes[1:]:
        if extra != cls and extra not in aliases:
            aliases.append(extra)
    if not name:
        name = cls
    return {"name": name, "cls": cls, "aliases": aliases,
            "enabled": bool(data.get("enabled", True))}


def tool_classes(tool: dict[str, Any]) -> list[str]:
    """一条 AI 工具配置可匹配的所有 WM_CLASS (小写)。"""
    out: list[str] = []
    raw = str(tool.get("cls") or "").lower()
    for part in raw.split(","):
        part = part.strip()
        if part and part not in out:
            out.append(part)
    for a in (tool.get("aliases") or []):
        a = str(a).strip().lower()
        if a and a not in out:
            out.append(a)
    return out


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
        self.ai_tools: list[dict[str, Any]] = default_ai_tools()
        self.mouse: dict[str, Any] = {"speed": 16, "left_key": "ok", "right_key": "back"}
        self.custom_mapping_enabled: bool = True
        self.active: Optional[Profile] = None
        self._active_name: str = ""
        self._preset_names: set[str] = set()
        self._preset_version: int = 0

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
        self.ai_tools = default_ai_tools()
        self.mouse = {"speed": 16, "left_key": "ok", "right_key": "back"}
        self.custom_mapping_enabled = True
        raw_version = 0

        # 2. 用户配置覆盖/合并
        if self.path.exists():
            try:
                raw = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
            except (OSError, yaml.YAMLError) as exc:
                log.warning("profiles.yaml 解析失败, 使用预设: %s", exc)
                raw = {}
            try:
                raw_version = int(raw.get("preset_version", 0) or 0)
            except (TypeError, ValueError):
                raw_version = 0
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
            if isinstance(raw.get("ai_tools"), list):
                parsed: list[dict[str, Any]] = []
                for item in raw["ai_tools"]:
                    if isinstance(item, str):
                        item = {"cls": item, "name": item}
                    norm = normalize_ai_tool(item if isinstance(item, dict) else {})
                    if norm is not None:
                        parsed.append(norm)
                self.ai_tools = parsed
            self._active_name = str(raw.get("active", ""))

        if "default" not in self.profiles:
            self.profiles["default"] = Profile(name="default")
        if not self.global_keys:
            self._init_global_defaults()

        # 3. 预设方案版本升级: 只做非破坏性的定向迁移 (短语/文案),
        #    绝不整体覆盖用户已自定义的方案 (2026-12-18 曾因覆盖清空用户键位)
        if raw_version < PRESET_VERSION:
            if raw_version < 4:
                # v4: 常用语替换为自写文案; 已存动作显示名同步换新 (去 SayAll 独特文案)
                self.phrases = [dict(p) for p in BUILTIN_PHRASES]
                label_map = {
                    "聚焦输入框": "定位输入框",
                    "删除到行首": "删到行首",
                    "滚到顶部": "滚到最顶",
                    "滚到底部": "滚到最底",
                    "跳到顶部": "跳到最顶",
                    "跳到底部": "跳到最底",
                    "向上翻半页": "向上翻半屏",
                    "向下翻半页": "向下翻半屏",
                    "切换全屏": "全屏切换",
                    "打开常用语轮盘": "打开快捷短语盘",
                    "常用语轮盘": "快捷短语盘",
                }

                def _retitle(keys_map: dict) -> None:
                    for gs in keys_map.values():
                        for a in gs.values():
                            name = a.meta.get("name")
                            if name in label_map:
                                a.meta["name"] = label_map[name]
                            if a.kind == "app" and name and name.startswith("打开"):
                                a.meta["name"] = "启动" + name[2:]
                _retitle(self.global_keys)
                for prof in self.profiles.values():
                    _retitle(prof.keys)
            if raw_version < 5:
                # v5: 获 SayAll 作者授权, 名称全部改回原版用词 (非破坏性, 只改显示名)
                label_back = {
                    "定位输入框": "聚焦输入框",
                    "删到行首": "删除到行首",
                    "滚到最顶": "滚到顶部",
                    "滚到最底": "滚到底部",
                    "跳到最顶": "跳到顶部",
                    "跳到最底": "跳到底部",
                    "向上翻半屏": "向上翻半页",
                    "向下翻半屏": "向下翻半页",
                    "全屏切换": "切换全屏",
                    "打开快捷短语盘": "打开常用语轮盘",
                    "快捷短语盘": "常用语轮盘",
                }

                def _retitle_back(keys_map: dict) -> None:
                    for gs in keys_map.values():
                        for a in gs.values():
                            name = a.meta.get("name")
                            if name in label_back:
                                a.meta["name"] = label_back[name]
                            if a.kind == "app" and name and name.startswith("启动"):
                                a.meta["name"] = "打开" + name[2:]
                _retitle_back(self.global_keys)
                for prof in self.profiles.values():
                    _retitle_back(prof.keys)
            self._preset_version = PRESET_VERSION
        else:
            self._preset_version = raw_version

        # 4. 全局按键迁移/补齐 (只填缺失项或旧默认值)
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

        # 旧版动作名迁移: 「编码应用」->「AI 工具」
        cycle_names = {
            "cycle_next_app": "切换下一个 AI 工具",
            "cycle_prev_app": "切换上一个 AI 工具",
        }
        legacy_names = {"", "切换到下一个编码应用", "切换到上一个编码应用",
                        "下一个编码应用", "上一个编码应用"}
        def _retitle(keys_map: dict[str, dict[str, Action]]) -> None:
            for gs in keys_map.values():
                for a in gs.values():
                    if (a.kind == "system" and a.value in cycle_names
                            and a.meta.get("name", "") in legacy_names):
                        a.meta["name"] = cycle_names[a.value]
        _retitle(self.global_keys)
        for prof in self.profiles.values():
            _retitle(prof.keys)

        self.active = self.profiles.get(self._active_name) or self.profiles["default"]
        self._active_name = self.active.name
        # 迁移结果立即落盘, 防止旧进程/旧版本再次写回旧预设
        if raw_version < PRESET_VERSION:
            try:
                self.save()
            except OSError as exc:
                log.warning("保存迁移后的 profiles.yaml 失败: %s", exc)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "preset_version": self._preset_version,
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
            "ai_tools": self.ai_tools,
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
        # 先精确匹配 WM_CLASS, 避免 "st" 之类的短类名误伤 cherrystudio 等窗口
        for p in self.profiles.values():
            if p.name == "default":
                continue
            if any(c.lower() == wm_class for c in p.wm_classes if c):
                return p
        # 再按前缀/子串兜底 (忽略过短类名, 防止 st/code 等误匹配)
        for p in self.profiles.values():
            if p.name == "default":
                continue
            for c in p.wm_classes:
                c = c.lower()
                if len(c) >= 3 and c in wm_class:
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

    def enabled_ai_tools(self) -> list[dict[str, Any]]:
        return [t for t in self.ai_tools if t.get("enabled", True)]

    def reset_ai_tools(self) -> None:
        self.ai_tools = default_ai_tools()

    def delete_profile(self, name: str) -> bool:
        if name == "default" or name not in self.profiles:
            return False
        del self.profiles[name]
        return True
