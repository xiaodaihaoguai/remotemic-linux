"""实时识别 HUD — 说话时在光标附近悬浮显示识别中的文字 (不抢焦点)。

GTK3 POPUP 窗口: set_accept_focus(False) + keep_above, 键盘焦点不被夺走。
GTK 主循环跑在独立线程, 跨线程更新走 GLib.idle_add。
"""
from __future__ import annotations

import logging
import threading
from typing import Optional

log = logging.getLogger(__name__)


class Hud:
    def __init__(self) -> None:
        self._win = None
        self._label = None
        self._spinner = None
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._quit = threading.Event()

    # ── 生命周期 ─────────────────────────────────────────────────────────
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._quit.clear()
        self._thread = threading.Thread(target=self._gtk_main, name="hud", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=5.0)

    def stop(self) -> None:
        if not self._thread or not self._thread.is_alive():
            return
        self._quit.set()
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import GLib
        GLib.idle_add(self._do_quit)

    def _do_quit(self):
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk
        Gtk.main_quit()

    # ── 显示控制 (任意线程可调用) ────────────────────────────────────────
    def show(self, initial: str = "正在听…") -> None:
        self._call_gtk(self._do_show, initial)

    def update_text(self, text: str) -> None:
        self._call_gtk(self._do_update, text)

    def hide(self) -> None:
        self._call_gtk(self._do_hide)

    # ── GTK 线程内实现 ───────────────────────────────────────────────────
    def _call_gtk(self, fn, *args) -> None:
        if not self._thread or not self._thread.is_alive():
            return
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import GLib
        GLib.idle_add(fn, *args)

    def _gtk_main(self) -> None:
        try:
            import gi
            gi.require_version("Gtk", "3.0")
            from gi.repository import Gtk

            self._win = Gtk.Window(type=Gtk.WindowType.POPUP)
            self._win.set_accept_focus(False)
            self._win.set_keep_above(True)
            self._win.set_decorated(False)
            self._win.set_default_size(480, 72)
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            box.set_margin_start(16)
            box.set_margin_end(16)
            self._spinner = Gtk.Spinner()
            self._spinner.start()
            self._label = Gtk.Label(label="正在听…")
            self._label.set_ellipsize(3)  # PANGO_ELLIPSIZE_END
            self._label.set_xalign(0.0)
            box.pack_start(self._spinner, False, False, 0)
            box.pack_start(self._label, True, True, 0)
            self._win.add(box)
            css = b"""
                window { background: rgba(24, 26, 30, 0.92); border-radius: 14px; }
                label { color: #e8eaed; font-size: 15pt; }
                spinner { color: #4caf50; }
            """
            style = Gtk.CssProvider()
            style.load_from_data(css)
            Gtk.StyleContext.add_provider_for_screen(
                self._win.get_screen(), style,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            self._win.connect("destroy", Gtk.main_quit)
            self._position_near_cursor()
            self._ready.set()
            Gtk.main()
        except Exception as exc:  # noqa: BLE001
            log.error("HUD 初始化失败: %s", exc)
            self._ready.set()

    def _position_near_cursor(self) -> None:
        """放到鼠标光标上方 ~120px 处 (不遮挡视线)。"""
        try:
            import subprocess
            out = subprocess.run(["xdotool", "getmouselocation"],
                                 capture_output=True, text=True, timeout=2.0).stdout
            x, y = 0, 0
            for pair in out.split():
                k, _, v = pair.partition(":")
                if k == "x":
                    x = int(v)
                elif k == "y":
                    y = int(v)
            self._win.move(max(0, x - 240), max(0, y - 160))
        except Exception:  # noqa: BLE001
            pass

    def _do_show(self, initial: str):
        if self._label:
            self._label.set_text(initial)
        if self._spinner:
            self._spinner.start()
        if self._win:
            self._position_near_cursor()
            self._win.show_all()

    def _do_update(self, text: str):
        if self._label:
            self._label.set_text(text)

    def _do_hide(self):
        if self._win:
            self._win.hide()
        if self._spinner:
            self._spinner.stop()
