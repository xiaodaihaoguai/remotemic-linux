"""实时识别 HUD — 说话时在光标上方悬浮显示识别中的文字 (不抢焦点)。

使用共享 GTK 线程宿主 (gtk_host): 守护进程空闲时不加载 GTK, 首次语音或
首次打开浮层时才惰性启动; 与常用语轮盘/应用切换器共用同一个 Gtk.main。
"""
from __future__ import annotations

import logging
import threading

from .gtk_host import get_host

log = logging.getLogger(__name__)


class Hud:
    def __init__(self) -> None:
        self._win = None
        self._label = None
        self._spinner = None
        self._built = threading.Event()
        self._started = False

    # ── 生命周期 ─────────────────────────────────────────────────────────
    def start(self) -> None:
        if self._started:
            return
        self._started = True
        host = get_host()
        if not host.ensure():
            return
        self._built.clear()
        host.call(self._build)
        self._built.wait(timeout=5.0)

    def stop(self) -> None:
        if not self._started:
            return
        get_host().call(self._do_hide)

    # ── 显示控制 (任意线程可调用) ────────────────────────────────────────
    def show(self, initial: str = "正在听…") -> None:
        self.start()
        get_host().call(self._do_show, initial)

    def update_text(self, text: str) -> None:
        if not self._started:
            return
        get_host().call(self._do_update, text)

    def hide(self) -> None:
        if not self._started:
            return
        get_host().call(self._do_hide)

    # ── GTK 线程内实现 ───────────────────────────────────────────────────
    def _build(self) -> None:
        if self._win is not None:
            self._built.set()
            return
        try:
            import gi
            gi.require_version("Gtk", "3.0")
            from gi.repository import Gtk

            win = Gtk.Window(type=Gtk.WindowType.POPUP)
            win.set_accept_focus(False)
            win.set_keep_above(True)
            win.set_decorated(False)
            win.set_default_size(480, 72)
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            box.set_margin_start(16)
            box.set_margin_end(16)
            spinner = Gtk.Spinner()
            spinner.start()
            label = Gtk.Label(label="正在听…")
            label.set_ellipsize(3)  # PANGO_ELLIPSIZE_END
            label.set_xalign(0.0)
            box.pack_start(spinner, False, False, 0)
            box.pack_start(label, True, True, 0)
            win.add(box)
            css = b"""
                window { background: rgba(24, 26, 30, 0.92); border-radius: 14px; }
                label { color: #e8eaed; font-size: 15pt; }
                spinner { color: #4caf50; }
            """
            style = Gtk.CssProvider()
            style.load_from_data(css)
            Gtk.StyleContext.add_provider_for_screen(
                win.get_screen(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            win.connect("destroy", lambda *_a: None)
            self._win = win
            self._label = label
            self._spinner = spinner
        except Exception as exc:  # noqa: BLE001
            log.error("HUD 初始化失败: %s", exc)
        finally:
            self._built.set()

    def _position_near_cursor(self) -> None:
        """放到鼠标光标上方 ~160px 处 (不遮挡视线)。"""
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

    def _do_show(self, initial: str) -> None:
        if self._win is None:
            self._build()
        if self._win is None:
            return
        if self._label:
            self._label.set_text(initial)
        if self._spinner:
            self._spinner.start()
        self._position_near_cursor()
        self._win.show_all()

    def _do_update(self, text: str) -> None:
        if self._label:
            self._label.set_text(text)

    def _do_hide(self) -> None:
        if self._win:
            self._win.hide()
        if self._spinner:
            self._spinner.stop()
