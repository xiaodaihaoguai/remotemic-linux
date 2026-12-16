"""BLE 连接管理器 — 处理 RC003 的双模连接时序 (实测行为, 2026-12-16)。

关键事实:
  - RC003 仅在 BR/EDR (经典蓝牙 HID) 断开时广播 LE (广播名 "MI RC")。
  - 已建立的 LE 连接在 HID 重连后依然存活 (双通道共存已验证)。
  - 遥控器空闲会休眠: 无广播, 按键可唤醒。

连接序列 (strategy=auto):
  1. untrust + disconnect (断开 HID, 遥控器开始广播 LE)
  2. 扫描等待 LE 广播 (最长 advertise_wait_seconds)
  3. bleak 连接 GATT, 订阅 ATVV control/audio + 电量
  4. 校验 0x2A24 型号 == RC003
  5. trust (恢复信任, HID 自动重连, 与 LE 共存)
失败时按 backoff 指数退避重试; LE 断连后回到步骤 1。
"""
from __future__ import annotations

import asyncio
import logging
import subprocess
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Optional

from bleak import BleakClient, BleakScanner

from ..constants import (
    ACCEPTED_MODELS,
    ATVV_AUDIO_UUID,
    ATVV_CONTROL_UUID,
    ATVV_SERVICE_UUID,
    ATVV_TRANSMIT_UUID,
    BATTERY_LEVEL_UUID,
    GET_CAPABILITIES,
    MODEL_NUMBER_UUID,
)

log = logging.getLogger(__name__)

ControlHandler = Callable[[bytes], Awaitable[None]]
AudioHandler = Callable[[bytes], Awaitable[None]]


@dataclass
class BLEConfig:
    address: str
    advertise_wait_seconds: float = 60.0
    connect_timeout_seconds: float = 15.0
    reconnect_backoff: tuple[float, ...] = (1, 2, 4, 8, 16, 30)
    caps_timeout_seconds: float = 5.0
    accepted_models: tuple[str, ...] = ACCEPTED_MODELS


@dataclass
class Caps:
    """0x0B 能力应答解析结果。"""
    version: int
    codecs: int
    interaction: int
    frame_size: int
    selected_codec: int
    sample_rate: int

    @classmethod
    def parse(cls, pkt: bytes) -> Optional["Caps"]:
        if not pkt or pkt[0] != 0x0B or len(pkt) < 7:
            return None
        version = int.from_bytes(pkt[1:3], "big")
        if version >= 0x0100:
            codecs, interaction = pkt[3], pkt[4]
            # RC003 实测: codecs 字节为 0 时真实 codec 位在 interaction 字节
            if codecs == 0 and len(pkt) >= 9 and pkt[4] & 0x03:
                codecs, interaction = pkt[4], 0x03
        else:
            codecs, interaction = pkt[4], 0
        frame_size = int.from_bytes(pkt[5:7], "big") or 120
        selected = 0x02 if codecs & 0x02 else 0x01
        return cls(
            version=version, codecs=codecs, interaction=interaction,
            frame_size=frame_size, selected_codec=selected,
            sample_rate=16000 if selected == 0x02 else 8000,
        )


def _btctl(*args: str) -> bool:
    """调用 bluetoothctl, 返回是否成功 (不含密码的本地 D-Bus 操作)。"""
    try:
        proc = subprocess.run(
            ["bluetoothctl", *args], capture_output=True, text=True, timeout=15
        )
        return proc.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class BLEManager:
    """维护与 RC003 的 LE GATT 连接, 内含双模连接时序与自动重连。"""

    def __init__(
        self,
        config: BLEConfig,
        on_control: Optional[ControlHandler] = None,
        on_audio: Optional[AudioHandler] = None,
        on_battery: Optional[Callable[[int], Awaitable[None]]] = None,
    ) -> None:
        self.config = config
        self._on_control = on_control
        self._on_audio = on_audio
        self._on_battery = on_battery
        self.client: Optional[BleakClient] = None
        self.caps: Optional[Caps] = None
        self.model: Optional[str] = None
        self.battery: Optional[int] = None
        self._generation = 0          # 每次 (重)连接递增, 防止旧会话串扰
        self._connected = asyncio.Event()
        self._link_down = asyncio.Event()   # 由 disconnected_callback 置位
        self._transmit_char = None
        self._audio_char = None
        self._battery_char = None

    # ── 回调设置 (供 daemon 在创建会话后回挂) ────────────────────────────
    def set_handlers(self, on_control=None, on_audio=None, on_battery=None) -> None:
        self._on_control = on_control
        self._on_audio = on_audio
        self._on_battery = on_battery

    # ── 状态 ────────────────────────────────────────────────────────────
    @property
    def is_connected(self) -> bool:
        return self.client is not None and self.client.is_connected

    @property
    def ready(self) -> bool:
        """已连接且完成能力协商 (可收发语音)。"""
        return self.is_connected and self.caps is not None

    async def wait_ready(self, timeout: float | None = None) -> bool:
        return await asyncio.wait_for(self._connected.wait(), timeout)

    # ── 连接时序 ────────────────────────────────────────────────────────
    async def connect_once(self) -> bool:
        """执行一次完整连接时序: 断开HID -> 等广播 -> 连GATT -> 协商 -> 恢复信任。"""
        gen = self._generation + 1
        self._generation = gen
        self._connected.clear()

        # 1. 断开 BR/EDR 以触发 LE 广播 (untrust 防止 HID 立即回连抢占)
        _btctl("untrust", self.config.address)
        _btctl("disconnect", self.config.address)

        # 2. 等待 LE 广播
        dev = await self._scan_for_remote()
        if dev is None:
            log.info("等待 LE 广播超时 (%.0fs)", self.config.advertise_wait_seconds)
            # 即使没连上, 也恢复信任让 HID 可用 (按键通道)
            _btctl("trust", self.config.address)
            return False

        # 3. GATT 连接 + 订阅 (断连回调驱动重连循环)
        client = BleakClient(
            dev, timeout=self.config.connect_timeout_seconds,
            disconnected_callback=self._on_client_disconnected,
        )
        try:
            await client.connect()
            await self._subscribe(client, gen)
        except Exception as exc:  # noqa: BLE001
            log.warning("GATT 连接/订阅失败: %s", exc)
            try:
                await client.disconnect()
            except Exception:  # noqa: BLE001
                pass
            _btctl("trust", self.config.address)
            return False

        # 4. 身份校验 (0x2A24)
        self.model = await self._read_model(client)
        if self.model and self.model not in self.config.accepted_models:
            log.warning("型号校验失败: %r 不在 %s", self.model, self.config.accepted_models)
            await client.disconnect()
            _btctl("trust", self.config.address)
            return False

        # 5. 能力协商
        if not await self._negotiate_caps(client, gen):
            await client.disconnect()
            _btctl("trust", self.config.address)
            return False

        # 6. 恢复信任: HID 自动重连, 与已建立的 LE 共存 (实测验证)
        _btctl("trust", self.config.address)

        self.client = client
        self._connected.set()
        log.info(
            "RC003 LE 就绪: model=%s caps(version=0x%04X codec=%d frame=%dB rate=%dHz)",
            self.model, self.caps.version, self.caps.selected_codec,
            self.caps.frame_size, self.caps.sample_rate,
        )
        return True

    async def run_forever(self) -> None:
        """自动重连主循环 (永不返回, 供 daemon task 调用)。"""
        attempt = 0
        while True:
            self._link_down.clear()
            ok = await self.connect_once()
            if ok:
                attempt = 0
                # 等待真实断连信号 (disconnected_callback 置位 _link_down)
                await self._link_down.wait()
                self._connected.clear()
                await self._cleanup()
            backoff = self.config.reconnect_backoff[
                min(attempt, len(self.config.reconnect_backoff) - 1)
            ]
            attempt += 1
            log.info("%.0fs 后重试连接 (第 %d 次)", backoff, attempt)
            await asyncio.sleep(backoff)

    async def disconnect(self) -> None:
        self._connected.clear()
        self._link_down.set()
        await self._cleanup()

    def _on_client_disconnected(self, _client) -> None:
        """BleakClient 断连回调 (任意线程) -> 唤醒重连循环。"""
        log.info("LE 连接断开 (远程侧)")
        self._connected.clear()
        self._link_down.set()

    async def _cleanup(self) -> None:
        client, self.client = self.client, None
        self.caps = None
        if client is not None:
            try:
                await client.disconnect()
            except Exception:  # noqa: BLE001
                pass

    # ── 内部步骤 ─────────────────────────────────────────────────────────
    async def _scan_for_remote(self):
        deadline = asyncio.get_event_loop().time() + self.config.advertise_wait_seconds
        addr = self.config.address.upper()
        log.info("等待 RC003 LE 广播 (最长 %.0fs, 可按键唤醒遥控器)...",
                 self.config.advertise_wait_seconds)
        while asyncio.get_event_loop().time() < deadline:
            try:
                dev = await BleakScanner.find_device_by_address(addr, timeout=5.0)
                if dev:
                    log.info("发现 LE 广播 (%s)", addr)
                    return dev
            except Exception:  # noqa: BLE001
                pass
        return None

    async def _subscribe(self, client: BleakClient, gen: int) -> None:
        found_transmit = False
        for service in client.services:
            if service.uuid.lower() != ATVV_SERVICE_UUID.lower():
                continue
            for ch in service.characteristics:
                uuid = ch.uuid.lower()
                if uuid == ATVV_TRANSMIT_UUID.lower():
                    self._transmit_char = ch
                    found_transmit = True
                elif uuid == ATVV_CONTROL_UUID.lower() and self._on_control:
                    await client.start_notify(ch, self._make_control_cb(gen))
                elif uuid == ATVV_AUDIO_UUID.lower() and self._on_audio:
                    self._audio_char = ch
                    await client.start_notify(ch, self._make_audio_cb(gen))
        if not found_transmit:
            raise RuntimeError("未找到 ATVV transmit 特征")

        # 电量订阅 (按键会触发 0x2A19 notify, 零成本刷新)
        for service in client.services:
            for ch in service.characteristics:
                if ch.uuid.lower() == BATTERY_LEVEL_UUID.lower() and self._on_battery:
                    self._battery_char = ch
                    await client.start_notify(ch, self._make_battery_cb(gen))
                    break

    def _make_control_cb(self, gen: int):
        async def cb(_ch, data: bytearray):
            if gen != self._generation:
                return
            if self._on_control:
                await self._on_control(bytes(data))
        return cb

    def _make_audio_cb(self, gen: int):
        async def cb(_ch, data: bytearray):
            if gen != self._generation:
                return
            if self._on_audio:
                await self._on_audio(bytes(data))
        return cb

    def _make_battery_cb(self, gen: int):
        async def cb(_ch, data: bytearray):
            if gen != self._generation or not data:
                return
            self.battery = int(data[0])
            if self._on_battery:
                await self._on_battery(self.battery)
        return cb

    async def _read_model(self, client: BleakClient) -> Optional[str]:
        for service in client.services:
            for ch in service.characteristics:
                if ch.uuid.lower() == MODEL_NUMBER_UUID.lower():
                    try:
                        data = await client.read_gatt_char(ch)
                        return data.decode("utf-8", errors="replace").strip() or None
                    except Exception:  # noqa: BLE001
                        return None
        return None

    async def _negotiate_caps(self, client: BleakClient, gen: int) -> bool:
        if self._transmit_char is None:
            return False
        caps_event = asyncio.Event()
        received: dict = {}

        async def tmp_control(pkt: bytes):
            if pkt and pkt[0] == 0x0B and not received:
                received["caps"] = Caps.parse(pkt)
                caps_event.set()

        # 临时接管控制回调 (协商期), 完成后由 ATVVSession 正式接管
        saved, self._on_control = self._on_control, tmp_control
        try:
            await client.write_gatt_char(self._transmit_char, GET_CAPABILITIES)
            try:
                await asyncio.wait_for(caps_event.wait(), self.config.caps_timeout_seconds)
            except asyncio.TimeoutError:
                log.warning("能力协商超时 (未收到 0x0B)")
                return False
        finally:
            self._on_control = saved

        self.caps = received.get("caps")
        return self.caps is not None

    # ── 语音命令 ─────────────────────────────────────────────────────────
    async def mic_open(self) -> bool:
        if not self.ready or self._transmit_char is None:
            return False
        if self.caps.version >= 0x0100:
            payload = bytes([0x0C, 0x00])
        else:
            payload = bytes([0x0C, 0x00, self.caps.selected_codec])
        await self.client.write_gatt_char(self._transmit_char, payload)
        return True

    async def mic_close(self, session_id: int) -> None:
        if not self.is_connected or self._transmit_char is None:
            return
        payload = bytes([0x0D, session_id]) if self.caps and self.caps.version >= 0x0100 \
            else bytes([0x0D])
        try:
            await self.client.write_gatt_char(self._transmit_char, payload)
        except Exception as exc:  # noqa: BLE001
            log.debug("MIC_CLOSE 写入失败: %s", exc)

    async def mic_extend(self, session_id: int) -> None:
        if not self.is_connected or self.caps is None or self.caps.version < 0x0100:
            return
        try:
            await self.client.write_gatt_char(self._transmit_char, bytes([0x0E, session_id]))
        except Exception as exc:  # noqa: BLE001
            log.debug("MIC_EXTEND 写入失败: %s", exc)
