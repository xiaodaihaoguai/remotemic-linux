"""共享 GTK 主循环宿主 (守护进程内只允许一个 Gtk.main)。

HUD 与浮层 (快捷短语盘 / 应用切换器) 共用此线程: 所有 GTK 操作通过
`host.call(fn, *args)` 投递到 GLib 主循环执行, 线程安全且惰性启动
(守护进程空闲时不加载 GTK 库, 省 ~50MB 内存)。
"""
from __future__ import annotations

import logging
import threading

log = logging.getLogger(__name__)


class GtkHost:
    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._lock = threading.Lock()

    @property
    def alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def ensure(self) -> bool:
        """确保 GTK 主循环线程已启动 (幂等)。"""
        with self._lock:
            if self._thread and self._thread.is_alive():
                return True
            self._ready.clear()
            self._thread = threading.Thread(target=self._main, name="gtk-ui", daemon=True)
            self._thread.start()
        return self._ready.wait(timeout=6.0)

    def _main(self) -> None:
        try:
            import gi
            gi.require_version("Gtk", "3.0")
            gi.require_version("Gdk", "3.0")
            from gi.repository import Gtk
            self._ready.set()
            Gtk.main()
        except Exception as exc:  # noqa: BLE001
            log.error("GTK 主循环启动失败: %s", exc)
            self._ready.set()

    def call(self, fn, *args) -> None:
        """把回调投递到 GTK 线程执行 (自动确保线程已启动)。"""
        if not self.alive:
            self.ensure()
        if not self.alive:
            return
        from gi.repository import GLib
        GLib.idle_add(fn, *args)


_HOST = GtkHost()


def get_host() -> GtkHost:
    return _HOST
