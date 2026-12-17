"""实时识别 HUD — 说话时在光标上方悬浮显示识别中的文字 (不抢焦点)。

使用共享 GTK 线程宿主 (gtk_host): 守护进程空闲时不加载 GTK, 首次语音或
首次打开浮层时才惰性启动; 与常用语轮盘/应用切换器共用同一个 Gtk.main。

视觉: 透明 RGBA 悬浮卡片 (Cairo + Pango 绘制) — 蓝紫渐变麦克风徽标 +
呼吸脉冲光环、状态行、双行实时转写文字、右侧律动声波条, 圆角 + 柔和阴影。
"""
from __future__ import annotations

import logging
import math
import threading

import cairo

from .gtk_host import get_host

log = logging.getLogger(__name__)

# 窗口尺寸与卡片布局
_W, _H = 640, 112
_CARD_X, _CARD_Y, _CARD_W, _CARD_H = 10.0, 8.0, 620.0, 92.0
_CARD_R = 24.0
_TEXT_X = 96.0
_TEXT_W = 412.0
_STATUS_Y = 20.0
_BODY_Y = 46.0
_BODY_H = 44.0
_WAVE_X = 524.0
_WAVE_W = 82.0
_BADGE_CX, _BADGE_CY, _BADGE_R = 54.0, 54.0, 22.0

_BG_TOP = (0.133, 0.145, 0.180)
_BG_BOT = (0.086, 0.094, 0.118)
_ACCENT = (0.431, 0.663, 1.0)
_ACCENT2 = (0.545, 0.361, 0.965)
_TEXT_COLOR = (0.953, 0.961, 0.973)
_MUTED = (0.545, 0.573, 0.612)


def _rr(cr, x: float, y: float, w: float, h: float, r: float) -> None:
    r = min(r, w / 2.0, h / 2.0)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def _pango_setup(cr):
    import gi
    gi.require_version("Pango", "1.0")
    gi.require_version("PangoCairo", "1.0")
    from gi.repository import Pango, PangoCairo
    layout = PangoCairo.create_layout(cr)
    layout.set_font_description(Pango.FontDescription.from_string("Noto Sans CJK SC"))
    return Pango, PangoCairo, layout


class Hud:
    def __init__(self) -> None:
        self._win = None
        self._area = None
        self._built = threading.Event()
        self._started = False
        self._phase = 0.0
        self._anim_id = 0
        self._status = "正在听…"
        self._text = ""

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
            gi.require_version("Gdk", "3.0")
            from gi.repository import Gtk

            win = Gtk.Window(type=Gtk.WindowType.POPUP)
            win.set_accept_focus(False)
            win.set_keep_above(True)
            win.set_decorated(False)
            win.set_app_paintable(True)
            try:
                visual = win.get_screen().get_rgba_visual()
                if visual is not None:
                    win.set_visual(visual)
            except Exception:  # noqa: BLE001
                pass
            area = Gtk.DrawingArea()
            area.set_size_request(_W, _H)
            area.connect("draw", self._on_draw)
            win.add(area)
            win.set_default_size(_W, _H)
            win.connect("destroy", lambda *_a: None)
            self._win = win
            self._area = area
        except Exception as exc:  # noqa: BLE001
            log.error("HUD 初始化失败: %s", exc)
        finally:
            self._built.set()

    def _position_near_cursor(self) -> None:
        """放到鼠标光标上方附近 (尽量不遮挡光标所在行), 并限制在屏幕内。"""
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
            sx, sy = 3840, 1080
            try:
                from Xlib import display as _xdisplay
                dpy = _xdisplay.Display()
                scr = dpy.screen()
                sx = max(1, int(scr.width_in_pixels))
                sy = max(1, int(scr.height_in_pixels))
                dpy.close()
            except Exception:  # noqa: BLE001
                pass
            px = x - _W // 2
            py = y - _H - 42
            if py < 0:
                py = y + 28
            px = max(0, min(px, sx - _W))
            py = max(0, min(py, sy - _H))
            self._win.move(px, py)
        except Exception:  # noqa: BLE001
            pass

    def _do_show(self, initial: str) -> None:
        if self._win is None:
            self._build()
        if self._win is None:
            return
        self._phase = 0.0
        self._status = initial or "正在听…"
        self._text = ""
        self._position_near_cursor()
        if self._area is not None:
            self._area.queue_draw()
        self._win.show_all()
        if not self._anim_id:
            try:
                from gi.repository import GLib
                self._anim_id = GLib.timeout_add(33, self._tick)
            except Exception:  # noqa: BLE001
                self._anim_id = 0

    def _do_update(self, text: str) -> None:
        text = (text or "").strip()
        self._text = text
        self._status = "实时转写中" if text else "正在听…"
        if self._area is not None:
            self._area.queue_draw()

    def _do_hide(self) -> None:
        if self._anim_id:
            try:
                from gi.repository import GLib
                GLib.source_remove(self._anim_id)
            except Exception:  # noqa: BLE001
                pass
            self._anim_id = 0
        if self._win:
            self._win.hide()

    def _tick(self) -> bool:
        if self._win is None or not self._win.get_visible():
            self._anim_id = 0
            return False
        self._phase += 0.16
        if self._area is not None:
            self._area.queue_draw()
        return True

    # ── Cairo 绘制 ───────────────────────────────────────────────────────
    def _on_draw(self, widget, cr):
        w = widget.get_allocated_width()
        h = widget.get_allocated_height()
        # 透明窗口: 清空背景
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)

        # 柔和阴影 (多层半透明圆角矩形)
        for i in range(5, 0, -1):
            _rr(cr, _CARD_X - i * 0.7, _CARD_Y - i * 0.4 + 2.0,
                _CARD_W + i * 1.4, _CARD_H + i * 1.2, _CARD_R + i * 0.8)
            cr.set_source_rgba(0.0, 0.0, 0.0, 0.035 + 0.012 * (5 - i))
            cr.fill()

        # 卡片主体渐变
        grad = cairo.LinearGradient(0, _CARD_Y, 0, _CARD_Y + _CARD_H)
        grad.add_color_stop_rgba(0.0, _BG_TOP[0], _BG_TOP[1], _BG_TOP[2], 0.975)
        grad.add_color_stop_rgba(1.0, _BG_BOT[0], _BG_BOT[1], _BG_BOT[2], 0.985)
        _rr(cr, _CARD_X, _CARD_Y, _CARD_W, _CARD_H, _CARD_R)
        cr.set_source(grad)
        cr.fill_preserve()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.085)
        cr.set_line_width(1.0)
        cr.stroke()

        # 顶部内侧柔光细线
        cr.save()
        _rr(cr, _CARD_X + 1.0, _CARD_Y + 1.0, _CARD_W - 2.0, _CARD_H - 2.0, _CARD_R - 1.0)
        cr.clip()
        hl = cairo.LinearGradient(_CARD_X, _CARD_Y, _CARD_X, _CARD_Y + 34)
        hl.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.10)
        hl.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
        cr.set_source(hl)
        cr.rectangle(_CARD_X, _CARD_Y, _CARD_W, 34)
        cr.fill()
        cr.restore()

        self._draw_badge(cr)
        self._draw_text(cr)
        self._draw_wave(cr)

    def _draw_badge(self, cr) -> None:
        cx, cy, r = _BADGE_CX, _BADGE_CY, _BADGE_R
        # 呼吸脉冲光环
        pulse = 0.5 + 0.5 * math.sin(self._phase * 0.9)
        ring_r = r + 3.0 + pulse * 5.0
        cr.arc(cx, cy, ring_r, 0, 2 * math.pi)
        cr.set_source_rgba(_ACCENT[0], _ACCENT[1], _ACCENT[2], 0.30 * (1.0 - pulse * 0.75))
        cr.set_line_width(1.6)
        cr.stroke()

        # 外发光
        glow = cairo.RadialGradient(cx, cy, r * 0.5, cx, cy, r + 10)
        glow.add_color_stop_rgba(0.0, _ACCENT[0], _ACCENT[1], _ACCENT[2], 0.28)
        glow.add_color_stop_rgba(1.0, _ACCENT[0], _ACCENT[1], _ACCENT[2], 0.0)
        cr.arc(cx, cy, r + 10, 0, 2 * math.pi)
        cr.set_source(glow)
        cr.fill()

        # 渐变圆形徽标
        bg = cairo.LinearGradient(cx - r, cy - r, cx + r, cy + r)
        bg.add_color_stop_rgb(0.0, 0.247, 0.475, 0.949)
        bg.add_color_stop_rgb(1.0, 0.514, 0.337, 0.914)
        cr.arc(cx, cy, r, 0, 2 * math.pi)
        cr.set_source(bg)
        cr.fill_preserve()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.20)
        cr.set_line_width(1.0)
        cr.stroke()

        # 白色麦克风图标 (矢量绘制)
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.96)
        # 麦克风头 (圆角胶囊)
        _rr(cr, cx - 4.6, cy - 11.5, 9.2, 15.0, 4.6)
        cr.fill()
        # U 形支架
        cr.arc(cx, cy - 1.5, 8.0, 0.12 * math.pi, 0.88 * math.pi)
        cr.set_line_width(2.0)
        cr.set_line_cap(1)  # ROUND
        cr.stroke()
        # 支杆与底座
        cr.move_to(cx, cy + 6.9)
        cr.line_to(cx, cy + 10.6)
        cr.stroke()
        cr.move_to(cx - 5.2, cy + 11.2)
        cr.line_to(cx + 5.2, cy + 11.2)
        cr.stroke()
        cr.set_line_cap(0)

    def _draw_text(self, cr) -> None:
        try:
            Pango, PangoCairo, layout = _pango_setup(cr)
            import gi
            from gi.repository import Pango as _P

            # 状态行: 小圆点 + 状态文字
            listening = not self._text
            dot_color = (0.208, 0.780, 0.349) if listening else _ACCENT
            dot_alpha = 0.65 + 0.35 * (0.5 + 0.5 * math.sin(self._phase * 1.4))
            cr.arc(_TEXT_X + 3.5, _STATUS_Y + 8.5, 3.0, 0, 2 * math.pi)
            cr.set_source_rgba(dot_color[0], dot_color[1], dot_color[2], dot_alpha)
            cr.fill()

            layout.set_width(int((_TEXT_W - 16) * Pango.SCALE))
            layout.set_alignment(Pango.Alignment.LEFT)
            fd = Pango.FontDescription.from_string("Noto Sans CJK SC")
            fd.set_size(int(8.8 * Pango.SCALE))
            fd.set_weight(Pango.Weight.MEDIUM)
            layout.set_font_description(fd)
            layout.set_text(self._status, -1)
            cr.set_source_rgba(_ACCENT[0], _ACCENT[1], _ACCENT[2], 0.92)
            cr.move_to(_TEXT_X + 12.0, _STATUS_Y)
            PangoCairo.show_layout(cr, layout)

            # 主文字 (最多两行, 过长时保留最新尾部)
            body = self._text
            if body:
                if len(body) > 34:
                    body = "…" + body[-(33):]
                cr.set_source_rgba(_TEXT_COLOR[0], _TEXT_COLOR[1], _TEXT_COLOR[2], 0.97)
                weight = Pango.Weight.SEMIBOLD
            else:
                body = "请开始说话，松手后自动上屏"
                cr.set_source_rgba(_MUTED[0], _MUTED[1], _MUTED[2], 0.92)
                weight = Pango.Weight.NORMAL
            layout.set_width(int(_TEXT_W * Pango.SCALE))
            layout.set_wrap(Pango.WrapMode.WORD_CHAR)
            layout.set_line_spacing(1.0)
            fd = Pango.FontDescription.from_string("Noto Sans CJK SC")
            fd.set_size(int((13.2 if self._text else 11.0) * Pango.SCALE))
            fd.set_weight(weight)
            layout.set_font_description(fd)
            layout.set_text(body, -1)
            cr.move_to(_TEXT_X, _BODY_Y)
            PangoCairo.show_layout(cr, layout)
        except Exception as exc:  # noqa: BLE001
            log.debug("HUD 文字绘制失败: %s", exc)

    def _draw_wave(self, cr) -> None:
        n = 8
        bar_w, gap = 6.0, 5.0
        total = n * bar_w + (n - 1) * gap
        x0 = _WAVE_X + (_WAVE_W - total) / 2.0
        cy = _BADGE_CY
        max_h = 34.0
        listening = not self._text
        for i in range(n):
            ph = self._phase * (1.15 if listening else 1.45) + i * 0.72
            amp = 0.5 + 0.5 * math.sin(ph)
            amp2 = 0.5 + 0.5 * math.sin(ph * 0.53 + 1.7)
            frac = 0.20 + 0.80 * (0.6 * amp + 0.4 * amp2)
            if not listening:
                frac = min(1.0, frac * 1.08)
            bh = max(5.0, max_h * frac)
            x = x0 + i * (bar_w + gap)
            # 蓝 -> 紫渐变
            t = i / max(1, n - 1)
            r = _ACCENT[0] * (1 - t) + _ACCENT2[0] * t
            g = _ACCENT[1] * (1 - t) + _ACCENT2[1] * t
            b = _ACCENT[2] * (1 - t) + _ACCENT2[2] * t
            alpha = 0.50 + 0.45 * frac
            cr.set_source_rgba(r, g, b, alpha)
            _rr(cr, x, cy - bh / 2.0, bar_w, bh, bar_w / 2.0)
            cr.fill()
