"""映射引擎 — 手势 -> 动作的路由中枢。

链路: HIDListener 手势事件 -> 浮层拦截(常用语轮盘/应用切换器) -> 鼠标模式拦截
      -> ProfileStore 解析 -> ActionExecutor 执行。
同时负责焦点窗口轮询与 profiles.yaml 热加载 (无 fork, 空闲 CPU <0.1%)。
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Optional

from ..platform import x11_injector
from ..stats import usage
from ..ui.overlay import Overlays
from .actions import ActionExecutor, MouseController
from .presets import build_presets
from .profiles import PROFILES_PATH, ProfileStore

log = logging.getLogger(__name__)

GESTURE_MAP = {
    "press": "single",
    "double": "double",
    "long_press_start": "long",
    "long_press_repeat": "long_repeat",
}

# 应用切换器显示名 (WM_CLASS -> 友好名)
APP_LABELS = {
    "zcode": "ZCode",
    "code": "VS Code",
    "code-insiders": "VS Code Insiders",
    "cursor": "Cursor",
    "cherrystudio": "Cherry Studio",
    "qoder": "Qoder",
    "codex": "Codex",
    "claude": "Claude",
    "opencode": "OpenCode",
    "deepseek": "DeepSeek",
    "google-chrome": "Chrome",
    "chromium": "Chromium",
    "firefox": "Firefox",
    "microsoft-edge": "Edge",
    "gnome-terminal-server": "终端",
    "gnome-terminal": "终端",
    "alacritty": "Alacritty",
    "kitty": "Kitty",
    "wezterm": "WezTerm",
    "terminator": "Terminator",
    "jetbrains-idea": "IntelliJ IDEA",
    "jetbrains-pycharm": "PyCharm",
    "nautilus": "文件",
    "org.gnome.nautilus": "文件",
    "wechat": "微信",
    "netease-cloud-music": "网易云音乐",
    "telegram": "Telegram",
    "slack": "Slack",
    "bytedance-feishu": "飞书",
    "com.alibabainc.dingtalk": "钉钉",
    "md.obsidian.obsidian": "Obsidian",
    "qoder-cn-ide": "Qoder",
    "com.follow.clash": "Clash",
    "google-chrome-beta": "Chrome Beta",
    "msedge": "Edge",
    "wps": "WPS",
    "dingtalk": "钉钉",
    "feishu": "飞书",
    "obsidian": "Obsidian",
    "wechatappex": "微信",
    "bytedance-feishu-stable": "飞书",
    "google-chrome-stable": "Chrome",
    "com.follow.clash": "Clash",
}
# 切换器排除的窗口类 (自身设置界面/桌面组件/系统托盘/输入法辅助窗口)
_SWITCHER_EXCLUDED = {
    "sayall-linux", "gnome-shell", "xmessage", "desktop",
    "evolution-alarm-notify", "update-notifier", "snapd-desktop-integration",
    "webkitwebprocess", "gjs", "fcitx", "wpscloudsvr", "atrusttray",
    "wechatappex", "bytedance-feishu-stable", "google-chrome-stable",
    "obsidian",   # 与 md.obsidian.obsidian 重复, 保留后者
}

# 常用语五向槽位对应的逻辑键
WHEEL_SLOTS = ("up", "down", "left", "right", "ok")


class MappingEngine:
    def __init__(self) -> None:
        self.store = ProfileStore()
        self.store.load(presets=build_presets())
        self.overlays = Overlays()
        self.overlay_mode: str = ""          # "" | "phrases" | "switcher"
        self._switcher_apps: list[dict] = []
        self._switcher_idx: int = 0
        self.executor = ActionExecutor(callbacks={
            "toggle_mouse_mode": self.toggle_mouse_mode,
            "open_phrases_wheel": self.open_phrases_wheel,
            "open_app_switcher": self.open_app_switcher,
        })
        self.mouse = MouseController(
            speed=int(self.store.mouse.get("speed", 16)),
            left_key=str(self.store.mouse.get("left_key", "ok")),
            right_key=str(self.store.mouse.get("right_key", "back")),
        )
        self._focus_task: Optional[asyncio.Task] = None
        self._stop = asyncio.Event()
        self.on_profile_changed = None
        self.active_window: str = ""

    def should_delay_single(self, logical: str) -> bool:
        # 常用语轮盘打开时: 五向键延迟以区分单击(中文)/双击(英文)
        if self.overlay_mode == "phrases":
            return logical in WHEEL_SLOTS
        if self.overlay_mode == "switcher":
            return False
        wm = self.active_window or x11_injector.active_window_class()
        return self.store.should_delay_single(wm, logical)

    async def handle_gesture(self, logical: str, gesture: str) -> None:
        # 1. 浮层打开时由浮层接管全部按键
        if self.overlay_mode:
            await self._handle_overlay_gesture(logical, gesture)
            return
        # 2. 鼠标模式拦截 (方向/点击键)
        if await self.mouse.handle(logical, gesture):
            if gesture == "press":
                usage.record_key_press(logical, "鼠标模式")
            return
        mapped = GESTURE_MAP.get(gesture)
        if mapped is None:
            return
        # 自定义按键总开关关闭时, 不执行任何映射
        if not self.store.custom_mapping_enabled and gesture != "long_press_repeat":
            return
        wm_class = self.active_window or x11_injector.active_window_class()
        action = self.store.resolve_action(wm_class, logical, mapped)
        if action is None or action.kind == "disabled":
            log.debug("无映射: %s/%s (窗口 %s)", logical, mapped, wm_class or "?")
            return
        if gesture in ("press", "double", "long_press_start"):
            usage.record_key_press(logical, action.display())
        await self.executor.execute(action)

    # ── 浮层: 常用语轮盘 ─────────────────────────────────────────────────
    async def open_phrases_wheel(self) -> None:
        slots: dict[str, dict] = {}
        for ph in self.store.phrases:
            slot = str(ph.get("slot") or "")
            if slot in WHEEL_SLOTS and slot not in slots:
                slots[slot] = {"zh": str(ph.get("zh", "")), "en": str(ph.get("en", ""))}
        self.overlay_mode = "phrases"
        self.overlays.show_phrases(slots)
        log.info("常用语轮盘打开 (槽位: %s)", ", ".join(sorted(slots)) or "空")

    # ── 浮层: 应用切换器 ─────────────────────────────────────────────────
    async def open_app_switcher(self) -> None:
        windows = await asyncio.to_thread(x11_injector.list_running_windows, True)
        apps: list[dict] = []
        by_label: dict[str, int] = {}
        for win in windows:
            cls = str(win.get("cls", ""))
            if not cls or cls in _SWITCHER_EXCLUDED:
                continue
            if (cls.startswith("sogoupinyin") or cls.startswith("ibus")
                    or cls.startswith("gsd-") or cls.startswith("xdg-desktop-portal")
                    or cls.startswith("webkit")):
                continue
            label = APP_LABELS.get(cls, cls)
            icon = win.get("icon")
            if label in by_label:
                idx = by_label[label]
                if apps[idx]["icon"] is None and icon is not None:
                    apps[idx]["icon"] = icon
                continue
            by_label[label] = len(apps)
            apps.append({"cls": cls, "label": label, "icon": icon})
        self._switcher_apps = apps[:12]
        self._switcher_idx = 0
        self.overlay_mode = "switcher"
        self.overlays.show_switcher(self._switcher_apps, 0)
        log.info("应用切换器打开 (%d 个窗口)", len(self._switcher_apps))

    async def _handle_overlay_gesture(self, logical: str, gesture: str) -> None:
        mode = self.overlay_mode
        if mode == "phrases":
            await self._handle_phrases_gesture(logical, gesture)
        elif mode == "switcher":
            await self._handle_switcher_gesture(logical, gesture)

    async def _handle_phrases_gesture(self, logical: str, gesture: str) -> None:
        if logical in WHEEL_SLOTS:
            if gesture in ("press", "double", "long_press_start"):
                phrase = None
                for ph in self.store.phrases:
                    if ph.get("slot") == logical:
                        phrase = ph
                        break
                self._close_overlay()
                if phrase:
                    if gesture == "double":
                        text = str(phrase.get("en") or phrase.get("zh") or "")
                    else:
                        text = str(phrase.get("zh") or phrase.get("en") or "")
                    if text:
                        usage.record_key_press(logical, f"常用语: {text[:12]}")
                        await asyncio.to_thread(x11_injector.paste_text, text)
                        log.info("常用语上屏 (%s): %s", logical, text[:24])
            return
        if gesture in ("press", "long_press_start"):
            if logical in ("back", "home", "menu"):
                self._close_overlay()
            else:
                # 其他按键: 关闭轮盘并放行给正常映射
                self._close_overlay()
                mapped = GESTURE_MAP.get(gesture)
                if mapped:
                    wm_class = self.active_window or x11_injector.active_window_class()
                    action = self.store.resolve_action(wm_class, logical, mapped)
                    if action and action.kind != "disabled":
                        usage.record_key_press(logical, action.display())
                        await self.executor.execute(action)
        return

    async def _handle_switcher_gesture(self, logical: str, gesture: str) -> None:
        if gesture not in ("press", "long_press_start"):
            return
        n = len(self._switcher_apps)
        if logical in ("up", "left"):
            if n:
                self._switcher_idx = (self._switcher_idx - 1) % n
                self.overlays.update_switcher(self._switcher_idx)
            return
        if logical in ("down", "right"):
            if n:
                self._switcher_idx = (self._switcher_idx + 1) % n
                self.overlays.update_switcher(self._switcher_idx)
            return
        if logical == "ok":
            app = self._switcher_apps[self._switcher_idx] if n else None
            self._close_overlay()
            if app:
                ok = await asyncio.to_thread(
                    x11_injector.activate_window_by_class, app["cls"])
                log.info("切换应用 -> %s (%s)", app["label"], "成功" if ok else "失败")
            return
        if logical in ("back", "home", "menu"):
            self._close_overlay()
            return
        self._close_overlay()

    def _close_overlay(self) -> None:
        self.overlay_mode = ""
        self.overlays.hide()

    # ── 鼠标模式 ─────────────────────────────────────────────────────────
    async def toggle_mouse_mode(self) -> None:
        self.mouse.enabled = not self.mouse.enabled
        log.info("鼠标模式 %s", "开启" if self.mouse.enabled else "关闭")

    def reload_profiles(self) -> None:
        self.store.load(presets=build_presets())
        self.mouse.speed = max(1, min(40, int(self.store.mouse.get("speed", 16))))
        self.mouse.left_key = str(self.store.mouse.get("left_key", "ok"))
        self.mouse.right_key = str(self.store.mouse.get("right_key", "back"))
        if not self.store.custom_mapping_enabled:
            self.mouse.enabled = False
        if self.active_window:
            self.store.set_active(self.active_window)

    async def run_focus_polling(self, interval: float = 0.4) -> None:
        last_mtime = self._profiles_mtime()
        while not self._stop.is_set():
            mtime = self._profiles_mtime()
            if mtime and mtime != last_mtime:
                last_mtime = mtime
                self.reload_profiles()
                log.info("键位配置已热加载")
            wm_class = x11_injector.active_window_class()
            if wm_class:
                self.active_window = wm_class
                changed = self.store.set_active(wm_class)
                if changed and self.on_profile_changed:
                    await self.on_profile_changed(self.store.active.name)
            await asyncio.sleep(interval)

    @staticmethod
    def _profiles_mtime() -> float:
        try:
            return os.path.getmtime(PROFILES_PATH)
        except OSError:
            return 0.0

    async def stop(self) -> None:
        self._stop.set()
        if self._focus_task:
            self._focus_task.cancel()
