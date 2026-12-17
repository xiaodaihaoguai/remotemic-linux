"""映射引擎 — 手势 -> 动作的路由中枢。

链路: HIDListener 手势事件 -> (鼠标模式拦截) -> ProfileStore 解析 -> ActionExecutor 执行。
同时负责焦点窗口轮询与 profiles.yaml 热加载 (无 fork, 空闲 CPU <0.1%)。
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Optional

from ..platform import x11_injector
from ..stats import usage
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


class MappingEngine:
    def __init__(self) -> None:
        self.store = ProfileStore()
        self.store.load(presets=build_presets())
        self.executor = ActionExecutor(callbacks={
            "toggle_mouse_mode": self.toggle_mouse_mode,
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
        wm = self.active_window or x11_injector.active_window_class()
        return self.store.should_delay_single(wm, logical)

    async def handle_gesture(self, logical: str, gesture: str) -> None:
        # 鼠标模式拦截 (方向/点击键)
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
