"""HID 按键监听 (BR/EDR evdev) — 热插拔安全 + 三态手势状态机。

实测要点:
  - RC003 按键全部走 evdev, 设备名「小米蓝牙语音遥控器」, phys 为适配器地址。
  - HID 重连时 evdev 节点会消失并重建 (编号可能变化), 必须持续重发现,
    禁止缓存 fd (OSError 19 是预期内异常)。
  - 语音键 = KEY_F5; 监听器只做按键边沿, 语音生命周期由 ATVV 会话状态机处理。
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

import evdev

from ..constants import KEY_MAP

log = logging.getLogger(__name__)

# 逻辑键 -> evdev 键名 (KEY_MAP 的反向 + 保留原始)
LOGICAL_KEYS = tuple(KEY_MAP.keys())

GestureEvent = Callable[[str, str], Awaitable[None]]
"""逻辑键事件回调: (logical_key, gesture)
gesture ∈ {"press"(单击确认), "double", "long_press_start", "long_press_repeat", "release"}
"""
ShouldDelayFn = Callable[[str], bool]


@dataclass
class GestureConfig:
    double_click_ms: float = 300.0
    long_press_ms: float = 550.0
    rapid_delete_after_ms: float = 350.0
    rapid_delete_repeat_ms: float = 60.0
    device_name_hints: tuple[str, ...] = ("小米蓝牙语音遥控器", "MI RC")


# 手势状态机状态
_IDLE = 0
_PRESSED = 1
_WAITING_DOUBLE = 2


class HIDListener:
    """异步 evdev 监听: 自动发现/重发现设备, 输出归一化逻辑键 + 手势。"""

    def __init__(self, config: GestureConfig,
                 on_gesture: Optional[GestureEvent] = None,
                 should_delay_single: Optional[ShouldDelayFn] = None) -> None:
        self.config = config
        self._on_gesture = on_gesture
        self._should_delay_single = should_delay_single
        self._task: Optional[asyncio.Task] = None
        self._key_to_logical: dict[int, str] = {}
        self._states: dict[str, int] = {}
        self._held: dict[str, float] = {}              # logical -> 按下时刻
        self._released_at: dict[str, float] = {}
        self._pending_double: set[str] = set()
        self._long_fired: set[str] = set()
        self._single_tasks: dict[str, asyncio.Task] = {}
        self._stop = asyncio.Event()
        self.connected: bool = False

    @property
    def listening(self) -> bool:
        return self._task is not None and not self._task.done()

    async def run_forever(self) -> None:
        """持续监听主循环: 设备热插拔时自动重连新节点。"""
        self._stop.clear()
        while not self._stop.is_set():
            dev = self._find_device()
            if dev is None:
                await asyncio.sleep(2.0)
                continue
            log.info("监听 HID 设备 %s (%s)", dev.path, dev.name)
            self.connected = True
            self._build_map(dev)
            try:
                await self._read_loop(dev)
            except OSError as exc:
                log.info("evdev 设备移除 (遥控器重连/休眠): %s", exc)
                self.connected = False
                await asyncio.sleep(1.0)
            finally:
                self.connected = False
                try:
                    dev.close()
                except Exception:  # noqa: BLE001
                    pass

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()

    # ── 内部 ─────────────────────────────────────────────────────────────
    def _find_device(self) -> Optional[evdev.InputDevice]:
        for path in evdev.list_devices():
            try:
                dev = evdev.InputDevice(path)
            except OSError:
                continue
            if any(h in dev.name for h in self.config.device_name_hints):
                return dev
        return None

    def _build_map(self, dev: evdev.InputDevice) -> None:
        """按设备能力表把 evdev keycode 映射到逻辑键。"""
        self._key_to_logical.clear()
        caps = set(dev.capabilities().get(evdev.ecodes.EV_KEY, []))
        for logical, keyname in KEY_MAP.items():
            code = evdev.ecodes.ecodes.get(keyname)
            if code is not None and code in caps:
                self._key_to_logical[code] = logical
        log.debug("按键映射: %s", self._key_to_logical)

    async def _read_loop(self, dev: evdev.InputDevice) -> None:
        loop = asyncio.get_event_loop()
        try:
            dev.grab()
        except OSError:
            log.warning("无法独占设备 (可能被其他程序占用), 继续非独占监听")
        try:
            async for ev in dev.async_read_loop():
                if self._stop.is_set():
                    break
                if ev.type != evdev.ecodes.EV_KEY:
                    continue
                logical = self._key_to_logical.get(ev.code)
                if logical is None:
                    continue
                await self._handle(logical, ev.value)
        finally:
            try:
                dev.ungrab()
            except OSError:
                pass

    async def _handle(self, logical: str, value: int) -> None:
        """显式手势状态机 (每键独立状态)。

        状态: idle -> pressed -> (长按触发) | (松开) waiting_double -> (窗口内再按) pressed
        事件: press(单击) / double(双击) / long_press_start / long_press_repeat / release(长按结束)
        """
        if not self._on_gesture:
            return
        now = time.monotonic()
        state = self._states.setdefault(logical, _IDLE)

        if value == 1:  # down
            if state is _WAITING_DOUBLE and now - self._released_at.get(logical, 0) \
                    <= self.config.double_click_ms / 1000.0:
                # 双击第二击: 取消待定的单击
                self._states[logical] = _PRESSED
                self._held[logical] = now
                self._pending_double.add(logical)
                task = self._single_tasks.pop(logical, None)
                if task:
                    task.cancel()
            else:
                self._states[logical] = _PRESSED
                self._held[logical] = now
                self._single_tasks[logical] = asyncio.create_task(
                    self._long_press_timer(logical, now))

        elif value == 0:  # up
            if state is not _PRESSED:
                return
            self._held.pop(logical, None)
            long_task = self._single_tasks.pop(logical, None)
            if long_task:
                long_task.cancel()
            if logical in self._long_fired:
                # 长按结束
                self._long_fired.discard(logical)
                self._states[logical] = _IDLE
                await self._on_gesture(logical, "release")
            elif logical in self._pending_double:
                # 双击第二击松开 -> 双击
                self._pending_double.discard(logical)
                self._states[logical] = _IDLE
                await self._on_gesture(logical, "double")
            else:
                # 第一击松开: 若未配置双击动作则零延迟立即触发单击
                delay_single = (
                    self._should_delay_single(logical)
                    if self._should_delay_single is not None
                    else True
                )
                if not delay_single:
                    self._states[logical] = _IDLE
                    await self._on_gesture(logical, "press")
                else:
                    self._states[logical] = _WAITING_DOUBLE
                    self._released_at[logical] = now
                    self._single_tasks[logical] = asyncio.create_task(
                        self._single_timer(logical, now))

    async def _long_press_timer(self, logical: str, pressed_at: float) -> None:
        """按住超过阈值 -> long_press_start, 之后按周期连发 (供快速连删等)。"""
        await asyncio.sleep(self.config.long_press_ms / 1000.0)
        if self._states.get(logical) is not _PRESSED or self._held.get(logical) != pressed_at:
            return
        self._long_fired.add(logical)
        if self._on_gesture:
            await self._on_gesture(logical, "long_press_start")
        while self._states.get(logical) is _PRESSED and self._held.get(logical) == pressed_at:
            await asyncio.sleep(self.config.rapid_delete_repeat_ms / 1000.0)
            if self._states.get(logical) is not _PRESSED or self._held.get(logical) != pressed_at:
                break
            if self._on_gesture:
                await self._on_gesture(logical, "long_press_repeat")

    async def _single_timer(self, logical: str, released_at: float) -> None:
        """双击窗口结束仍无第二击 -> 落定单击。"""
        await asyncio.sleep(self.config.double_click_ms / 1000.0)
        if self._states.get(logical) is _WAITING_DOUBLE and \
                self._released_at.get(logical) == released_at:
            self._states[logical] = _IDLE
            if self._on_gesture:
                await self._on_gesture(logical, "press")
