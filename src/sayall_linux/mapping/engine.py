"""映射引擎 — 手势 -> 动作的路由中枢。

链路: HIDListener 手势事件 -> 浮层拦截(快捷短语盘/应用切换器) -> 鼠标模式拦截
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
from .focus_scroll import (APP_PROFILES_PATH, FocusScrollStore,
                           builtin_focus_point, builtin_scroll_point)
from .presets import build_presets
from .profiles import PROFILES_PATH, ProfileStore, tool_classes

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

# 可按住连发的滚动/翻页动作 (对标 SayAll: 滚动、整页、半页可连发; 跳到顶/底不可连发)
REPEATABLE_SCROLL_SYSTEM = {
    "scroll_up", "scroll_down", "page_up", "page_down",
    "page_up_half", "page_down_half",
}
# 滚轮每格约滚动像素 (Linux/X11 常见值, 用于把目标位移换算为滚轮格数)
PX_PER_WHEEL_TICK = 60.0


class MappingEngine:
    def __init__(self) -> None:
        self.store = ProfileStore()
        self.store.load(presets=build_presets())
        self.focus_scroll = FocusScrollStore()
        self.focus_scroll.load()
        self.overlays = Overlays()
        self.overlay_mode: str = ""          # "" | "phrases" | "switcher"
        self._switcher_apps: list[dict] = []
        self._switcher_idx: int = 0
        self.executor = ActionExecutor(callbacks={
            "toggle_mouse_mode": self.toggle_mouse_mode,
            "open_phrases_wheel": self.open_phrases_wheel,
            "open_app_switcher": self.open_app_switcher,
            "cycle_app": self.cycle_app,
            "focus_input": self.focus_input,
            "scroll_page": self.scroll_page,
            "alt_tab": self.start_alt_tab,
        })
        self.mouse = MouseController(
            speed=int(self.store.mouse.get("speed", 16)),
            left_key=str(self.store.mouse.get("left_key", "ok")),
            right_key=str(self.store.mouse.get("right_key", "back")),
        )
        self._focus_task: Optional[asyncio.Task] = None
        self._stop = asyncio.Event()
        self._dock_nav: Optional[dict] = None      # 真实 Dock 导航状态 (非 None = dock 模式)
        self._alttab_held = False                # Alt+Tab 按住式切换中
        self._alttab_key = ""                    # 触发 Alt+Tab 的遥控器键
        self._alttab_task: Optional[asyncio.Task] = None
        self.on_profile_changed = None
        self.active_window: str = ""

    def should_delay_single(self, logical: str) -> bool:
        # 常用语轮盘打开时: 五向键延迟以区分单击(中文)/双击(英文)
        if self.overlay_mode == "phrases":
            return logical in WHEEL_SLOTS
        if self.overlay_mode in ("switcher", "dock"):
            return False
        if self._alttab_held:
            return False
        wm = self.active_window or x11_injector.active_window_class()
        return self.store.should_delay_single(wm, logical)

    async def handle_gesture(self, logical: str, gesture: str) -> None:
        # 1. 浮层打开时由浮层接管全部按键
        if self.overlay_mode:
            await self._handle_overlay_gesture(logical, gesture)
            return
        # 2. Alt+Tab 按住式切换拦截 (切换器弹出期间接管全部按键)
        if self._alttab_held:
            if gesture in ("press", "long_press_start"):
                if not await self._handle_alttab_gesture(logical):
                    return
            else:
                return
        # 3. 鼠标模式拦截 (方向/点击键)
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
        if gesture == "long_press_repeat":
            # 按住连发仅对可连发滚动/翻页动作生效; 长按绑定的一次性动作
            # (滚到顶/底/聚焦输入框/删除到行首/常用语等) 只在 long_press_start 执行一次。
            long_act = self.store.resolve_action(wm_class, logical, "long")
            if long_act is not None and long_act.kind != "disabled":
                action = (long_act if long_act.kind == "system"
                          and long_act.value in REPEATABLE_SCROLL_SYSTEM else None)
            else:
                single_act = self.store.resolve_action(wm_class, logical, "single")
                action = (single_act if single_act is not None
                          and single_act.kind == "system"
                          and single_act.value in REPEATABLE_SCROLL_SYSTEM else None)
        else:
            action = self.store.resolve_action(wm_class, logical, mapped)
            if (gesture == "long_press_start"
                    and (action is None or action.kind == "disabled")):
                # 未显式绑定长按时: 若单击是可连发滚动/翻页动作 (如音量滚动), 按住后连发
                single_act = self.store.resolve_action(wm_class, logical, "single")
                if (single_act is not None and single_act.kind == "system"
                        and single_act.value in REPEATABLE_SCROLL_SYSTEM):
                    action = single_act
        if action is None or action.kind == "disabled":
            log.debug("无映射: %s/%s (窗口 %s)", logical, mapped, wm_class or "?")
            return
        if gesture in ("press", "double", "long_press_start"):
            usage.record_key_press(logical, action.display())
        if (action.kind == "system" and action.value == "alt_tab"
                and gesture == "press"):
            self._alttab_key = logical
        if gesture in ("double", "long_press_start"):
            log.info("手势 %s/%s -> %s", logical, gesture, action.display())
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
        log.info("快捷短语盘打开 (槽位: %s)", ", ".join(sorted(slots)) or "空")

    # ── 浮层: 应用切换器 / AI 工具一键轮换 ───────────────────────────────
    def _enabled_ai_tools(self) -> list[dict]:
        return [t for t in self.store.ai_tools if t.get("enabled", True)]

    @staticmethod
    def _tool_matches_window(tool: dict, app: dict) -> bool:
        """判断运行窗口是否属于某条 AI 工具配置 (精确 WM_CLASS 或同名友好名)。"""
        wcls = str(app.get("cls", "")).strip().lower()
        if not wcls:
            return False
        tname = str(tool.get("name", "")).strip().lower()
        if tname and str(app.get("label", "")).strip().lower() == tname:
            return True
        return wcls in tool_classes(tool)

    def _priority_rank(self, app: dict) -> int | None:
        """AI 工具优先级: 按用户在「AI 工具切换」配置的启用顺序。"""
        for i, tool in enumerate(self._enabled_ai_tools()):
            if self._tool_matches_window(tool, app):
                return i
        return None

    def _filter_app_windows(self, windows: list[dict]) -> list[dict]:
        apps: list[dict] = []
        by_label: dict[str, int] = {}
        for win in windows:
            c = str(win.get("cls", ""))
            if not c or c in _SWITCHER_EXCLUDED:
                continue
            if (c.startswith("sogoupinyin") or c.startswith("ibus")
                    or c.startswith("gsd-") or c.startswith("xdg-desktop-portal")
                    or c.startswith("webkit")):
                continue
            label = APP_LABELS.get(c, c)
            icon = win.get("icon")
            if label in by_label:
                idx = by_label[label]
                if apps[idx]["icon"] is None and icon is not None:
                    apps[idx]["icon"] = icon
                continue
            by_label[label] = len(apps)
            app = {"cls": c, "label": label, "icon": icon, "rank": None}
            app["rank"] = self._priority_rank(app)
            apps.append(app)
        # 已启用的 AI 工具按自定义顺序排在前, 其余保持窗口原顺序
        apps.sort(key=lambda a: (a["rank"] is None,
                                 a["rank"] if a["rank"] is not None else 999))
        return apps

    def cycle_targets(self, windows: list[dict]) -> list[dict]:
        """按自定义 AI 工具清单顺序, 找出当前运行中的目标工具窗口。"""
        apps = self._filter_app_windows(windows)
        targets: list[dict] = []
        seen: set[str] = set()
        for tool in self._enabled_ai_tools():
            match = None
            for app in apps:
                if self._tool_matches_window(tool, app):
                    match = app
                    break
            if match is None or match["cls"] in seen:
                continue
            seen.add(match["cls"])
            targets.append({"cls": match["cls"],
                            "label": str(tool.get("name") or match["label"])})
        return targets

    def _build_dock_items(self, windows: list[dict], favs: list[dict]) -> list[dict]:
        """快捷启动栏应用条: 桌面快捷启动栏固定应用在前, 运行中的已启用 AI 工具补充在后。"""
        items: list[dict] = []
        seen_labels: set[str] = set()
        seen_cls: set[str] = set()

        def _push(item: dict) -> None:
            items.append(item)
            seen_labels.add(str(item.get("label", "")).lower())
            if item.get("cls"):
                seen_cls.add(str(item["cls"]))

        for f in favs[:12]:
            name = str(f.get("name", "")).strip()
            wm = str(f.get("wm_class", "")).strip().lower()
            match = None
            for win in windows:
                c = str(win.get("cls", "")).strip()
                if not c:
                    continue
                if wm and (c == wm or (len(wm) >= 3 and wm in c)
                           or (len(c) >= 3 and c in wm)):
                    match = win
                    break
                if name and APP_LABELS.get(c, c).lower() == name.lower():
                    match = win
                    break
            if match is not None:
                _push({"label": name or match["cls"], "cls": match["cls"],
                       "icon": match.get("icon"), "launch": None, "running": True})
            elif name:
                _push({"label": name, "cls": None,
                       "icon": str(f.get("icon", "")),
                       "launch": str(f.get("id", "")), "running": False})
        for t in self.cycle_targets(windows):
            if t["cls"] in seen_cls or t["label"].lower() in seen_labels:
                continue
            icon = next((w.get("icon") for w in windows
                         if w.get("cls") == t["cls"]), None)
            _push({"label": t["label"], "cls": t["cls"], "icon": icon,
                   "launch": None, "running": True})
            if len(items) >= 14:
                break
        return items[:14]

    async def open_app_switcher(self) -> None:
        """快速切换应用: 直接在真实桌面 Dock 上左右选择 (GNOME 概览里的 Dock)。

        GNOME 42 的 Dock 没有键盘焦点导航, 这里用鼠标式导航: Super 打开概览 ->
        截图识别真实 Dock 图标位置 -> 遥控器左右键移动指针 (Dock 自身悬停高亮
        + 名称气泡) -> OK 点击打开/切换。识别失败时回退到 Dock 风格浮层。
        """
        from ..platform import desktop_apps
        nav = await asyncio.to_thread(desktop_apps.DockNav.prepare, x11_injector)
        if nav is not None:
            self._dock_nav = nav
            self.overlay_mode = "dock"
            log.info("真实 Dock 导航开启 (%d 个图标, 悬停 #%d)",
                     len(nav["icons"]), nav["idx"])
            return
        # 回退: Dock 风格浮层
        windows = await asyncio.to_thread(x11_injector.list_running_windows, True)
        favs = await asyncio.to_thread(desktop_apps.favorite_apps)
        items = self._build_dock_items(windows, favs)
        if not items:
            log.info("应用切换器: 快捷启动栏为空且没有运行中的应用")
            return
        self._switcher_apps = items
        self._switcher_idx = 0
        self.overlay_mode = "switcher"
        self.overlays.show_dock(items, 0)
        log.info("应用切换器打开 (Dock 浮层回退, %d 项)", len(items))

    async def cycle_app(self, step: int) -> None:
        """系统动作「切换下一个/上一个 AI 工具」: 仅在自定义并启用的 AI 工具间轮换。"""
        windows = await asyncio.to_thread(x11_injector.list_running_windows, False)
        targets = self.cycle_targets(windows)
        if not targets:
            log.info("切换 AI 工具: 没有运行中的已启用 AI 工具 (请在设置→AI 工具切换中配置)")
            return
        cur = (self.active_window or x11_injector.active_window_class() or "").strip().lower()
        idx = -1
        for i, t in enumerate(targets):
            if cur and t["cls"] == cur:
                idx = i
                break
        if idx < 0:
            for i, t in enumerate(targets):
                if cur and (t["cls"] in cur or cur in t["cls"]):
                    idx = i
                    break
        if idx < 0:
            target = targets[0] if step > 0 else targets[-1]
        else:
            target = targets[(idx + step) % len(targets)]
        ok = await asyncio.to_thread(x11_injector.activate_window_by_class, target["cls"])
        log.info("切换 AI 工具 (%s) -> %s (%s) %s",
                 "下一个" if step > 0 else "上一个",
                 target["label"], target["cls"], "成功" if ok else "失败")

    async def _handle_overlay_gesture(self, logical: str, gesture: str) -> None:
        mode = self.overlay_mode
        if mode == "phrases":
            await self._handle_phrases_gesture(logical, gesture)
        elif mode == "switcher":
            await self._handle_switcher_gesture(logical, gesture)
        elif mode == "dock":
            await self._handle_dock_gesture(logical, gesture)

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
                        usage.record_key_press(logical, f"快捷短语: {text[:12]}")
                        await asyncio.to_thread(x11_injector.paste_text, text)
                        log.info("快捷短语上屏 (%s): %s", logical, text[:24])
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
                self.overlays.update_dock(self._switcher_idx)
            return
        if logical in ("down", "right"):
            if n:
                self._switcher_idx = (self._switcher_idx + 1) % n
                self.overlays.update_dock(self._switcher_idx)
            return
        if logical == "ok":
            app = self._switcher_apps[self._switcher_idx] if n else None
            self._close_overlay()
            if not app:
                return
            if app.get("cls"):
                ok = await asyncio.to_thread(
                    x11_injector.activate_window_by_class, app["cls"])
                log.info("切换应用 -> %s (%s)", app["label"], "成功" if ok else "失败")
            elif app.get("launch"):
                from ..platform import desktop_apps
                ok = await asyncio.to_thread(desktop_apps.launch, str(app["launch"]))
                log.info("启动快捷启动栏应用 -> %s (%s) %s",
                         app["label"], app["launch"], "成功" if ok else "失败")
            return
        if logical in ("back", "home", "menu"):
            self._close_overlay()
            return
        self._close_overlay()

    async def _handle_dock_gesture(self, logical: str, gesture: str) -> None:
        nav = self._dock_nav
        if not nav or gesture not in ("press", "long_press_start"):
            return
        icons: list = nav["icons"]
        if logical in ("left", "up"):
            if nav["idx"] > 0:
                nav["idx"] -= 1
                x, y = icons[nav["idx"]]
                await asyncio.to_thread(x11_injector.move_pointer, int(x), int(y))
            return
        if logical in ("right", "down"):
            if nav["idx"] < len(icons) - 1:
                nav["idx"] += 1
                x, y = icons[nav["idx"]]
                await asyncio.to_thread(x11_injector.move_pointer, int(x), int(y))
            return
        if logical == "ok":
            idx = nav["idx"]
            ok = await asyncio.to_thread(x11_injector.click_current_pointer)
            self._close_dock_nav(restore_pointer=True)
            log.info("真实 Dock: 点击图标 #%d %s", idx, "成功" if ok else "失败")
            return
        # 返回/主页/菜单或其他按键: 关闭概览并恢复指针
        self._close_dock_nav(restore_pointer=True)

    def _close_dock_nav(self, restore_pointer: bool = True) -> None:
        nav = self._dock_nav
        self._dock_nav = None
        self.overlay_mode = ""
        if nav:
            try:
                if nav.get("via_overview"):
                    x11_injector.send_keys("Escape")   # 关闭 GNOME 概览
            except Exception as exc:  # noqa: BLE001
                log.debug("关闭概览失败: %s", exc)
            if restore_pointer and nav.get("pointer"):
                try:
                    x11_injector.move_pointer(int(nav["pointer"][0]),
                                              int(nav["pointer"][1]))
                except Exception as exc:  # noqa: BLE001
                    log.debug("恢复指针失败: %s", exc)

    # ── Alt+Tab 按住式循环切换 (GNOME 原生应用切换器) ────────────────────
    async def start_alt_tab(self) -> None:
        """按住式 Alt+Tab: 按下 alt 并弹出系统切换器, 再按同一键循环下一个。"""
        if self._alttab_held:
            await asyncio.to_thread(x11_injector.send_keys, "Tab")
            return
        await asyncio.to_thread(x11_injector.send_key_event, "keydown", "alt")
        await asyncio.to_thread(x11_injector.send_keys, "Tab")
        self._alttab_held = True
        self._start_alttab_watchdog()
        log.info("Alt+Tab 切换器打开 (按住式: 再按同键=下一个, 左右=前后, OK=确认, 返回=取消)")

    def _start_alttab_watchdog(self) -> None:
        self._cancel_alttab_watchdog()
        async def _wd() -> None:
            await asyncio.sleep(15.0)
            if self._alttab_held:
                log.info("Alt+Tab 超时, 自动释放 alt")
                await asyncio.to_thread(x11_injector.send_key_event, "keyup", "alt")
                self._alttab_held = False
                self._alttab_key = ""
        self._alttab_task = asyncio.create_task(_wd())

    def _cancel_alttab_watchdog(self) -> None:
        if self._alttab_task is not None:
            self._alttab_task.cancel()
            self._alttab_task = None

    def _release_alttab(self) -> None:
        self._alttab_held = False
        self._alttab_key = ""
        self._cancel_alttab_watchdog()

    async def _handle_alttab_gesture(self, logical: str) -> bool:
        """Alt+Tab 切换器弹出期间的按键处理。返回 True = 松开 alt 后继续正常映射。"""
        if logical == self._alttab_key or logical in ("right", "down"):
            await asyncio.to_thread(x11_injector.send_keys, "Tab")
            return False
        if logical in ("left", "up"):
            await asyncio.to_thread(x11_injector.send_keys, "shift+Tab")
            return False
        if logical == "ok":
            await asyncio.to_thread(x11_injector.send_key_event, "keyup", "alt")
            self._release_alttab()
            log.info("Alt+Tab 确认切换")
            return False
        if logical in ("back", "menu", "home"):
            await asyncio.to_thread(x11_injector.send_keys, "Escape")
            await asyncio.to_thread(x11_injector.send_key_event, "keyup", "alt")
            self._release_alttab()
            log.info("Alt+Tab 取消")
            return False
        # 其他按键: 先松开 alt, 再按正常映射执行
        await asyncio.to_thread(x11_injector.send_key_event, "keyup", "alt")
        self._release_alttab()
        return True

    def _close_overlay(self) -> None:
        if self._dock_nav is not None:
            self._close_dock_nav(restore_pointer=True)
            return
        self.overlay_mode = ""
        self.overlays.hide()

    # ── 按 App 的「聚焦输入框」与「翻页滚动」────────────────────────────
    async def focus_input(self) -> None:
        """系统动作「聚焦输入框」: 在当前屏幕找到输入框并把光标放进去。

        优先级: App 已学习的输入框位置 > App 聚焦快捷键 > 内置输入框位置预设。
        点击定位不改变窗口焦点归属, 只把光标放进输入框, 随后语音/粘贴直接上屏。
        """
        wm = self.active_window or x11_injector.active_window_class()
        prof = self.focus_scroll.get(wm)
        if prof is not None and prof.focus_mode == "open_only":
            log.info("定位输入框: %s 配置为「只打开 App」, 跳过聚焦", prof.name or prof.cls)
            return
        if (prof is not None and prof.focus_mode == "shortcut"
                and prof.focus_shortcut):
            await asyncio.to_thread(x11_injector.send_keys, prof.focus_shortcut)
            log.info("定位输入框: 发送 %s 的聚焦快捷键 %s",
                     prof.name or prof.cls, prof.focus_shortcut)
            return
        if prof is not None and prof.focus_point:
            rx, ry = float(prof.focus_point[0]), float(prof.focus_point[1])
            src = "已学习"
        else:
            builtin = builtin_focus_point(wm)
            if builtin is None:
                log.info("定位输入框: %s 未学习输入框位置 (可在「焦点与滚动」学习)",
                         wm or "?")
                return
            rx, ry = builtin
            src = "内置预设"
        ok = await asyncio.to_thread(x11_injector.click_window_point, rx, ry)
        log.info("定位输入框: 点击 (%.2f, %.2f) [%s] %s (%s)", rx, ry, src,
                 "成功" if ok else "失败", wm or "?")

    async def scroll_page(self, direction: str, kind: str = "page") -> None:
        """系统动作「滚动/翻页/翻半页/跳到顶底」: 按当前前台 App 的翻页配置滚动内容区。

        kind: scroll(3行) | page(可视区×0.9) | half(可视区×0.5) | top | bottom
        滚轮路径在记录的滚动区域或内置预设(窗口中心)发送滚轮, 不移动键盘焦点,
        完成后恢复指针位置。
        """
        wm = self.active_window or x11_injector.active_window_class()
        prof = self.focus_scroll.get(wm)
        mode = prof.scroll_mode if prof else "wheel"
        if mode == "keyboard":
            if kind == "top":
                await asyncio.to_thread(x11_injector.send_keys, "ctrl+Home")
            elif kind == "bottom":
                await asyncio.to_thread(x11_injector.send_keys, "ctrl+End")
            else:
                await asyncio.to_thread(
                    x11_injector.send_keys, "Prior" if direction == "up" else "Next")
            log.info("翻页滚动 %s/%s: 键盘 (%s)", kind, direction, wm or "?")
            return
        info = await asyncio.to_thread(x11_injector.active_window_info)
        if info is None:
            await asyncio.to_thread(
                x11_injector.send_keys, "Prior" if direction == "up" else "Next")
            return
        rx, ry = builtin_scroll_point(wm)
        if prof and prof.scroll_point:
            rx, ry = float(prof.scroll_point[0]), float(prof.scroll_point[1])
        h = max(200, int(info.get("h", 800)))
        if kind == "scroll":
            ticks = 1
        elif kind == "half":
            ticks = max(2, int(round(h * 0.5 / PX_PER_WHEEL_TICK)))
        elif kind == "top":
            ticks = 1500
            direction = "up"
        elif kind == "bottom":
            ticks = 1500
            direction = "down"
        else:  # page
            ticks = max(4, min(40, int(round(h * 0.9 / PX_PER_WHEEL_TICK))))
        ticks = max(1, min(1500, ticks))
        ok = await asyncio.to_thread(
            x11_injector.wheel_scroll_at, rx, ry, ticks, direction == "down")
        log.info("翻页滚动 %s/%s: 滚轮 ticks=%d @(%.2f,%.2f) %s (%s)",
                 kind, direction, ticks, rx, ry, "成功" if ok else "失败", wm or "?")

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
        last_fs_mtime = self._fs_mtime()
        while not self._stop.is_set():
            mtime = self._profiles_mtime()
            if mtime and mtime != last_mtime:
                last_mtime = mtime
                self.reload_profiles()
                log.info("键位配置已热加载")
            fs_mtime = self._fs_mtime()
            if fs_mtime and fs_mtime != last_fs_mtime:
                last_fs_mtime = fs_mtime
                self.focus_scroll.load()
                log.info("聚焦与翻页配置已热加载")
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

    @staticmethod
    def _fs_mtime() -> float:
        try:
            return os.path.getmtime(APP_PROFILES_PATH)
        except OSError:
            return 0.0

    async def stop(self) -> None:
        self._stop.set()
        if self._focus_task:
            self._focus_task.cancel()
