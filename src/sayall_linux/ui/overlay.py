"""交互浮层 — 常用语五向轮盘 + 应用快速切换器。

真机交互 (对标无线麦 SayAll):
  - 常用语轮盘: 由按键动作「打开常用语轮盘」唤出; 上/下/左/右/OK 对应
    常用语五向槽位, 单击粘贴中文, 双击粘贴英文; 返回/主页/菜单关闭。
  - 应用切换器: 由「快速切换应用」唤出; 方向键循环选择运行中的应用,
    OK 切换过去, 返回/主页/菜单关闭。

窗口为 GTK POPUP (不抢键盘焦点), 共享 gtk_host 主循环线程, 用 Cairo+Pango 绘制。
"""
from __future__ import annotations

import logging
import math
import threading

from .gtk_host import get_host

log = logging.getLogger(__name__)

BG = (0.094, 0.102, 0.118)
CARD = (0.165, 0.173, 0.196)
CARD_ALT = (0.185, 0.194, 0.220)
CARD_SEL = (0.141, 0.204, 0.310)
ACCENT = (0.431, 0.663, 1.0)
BORDER = (1.0, 1.0, 1.0, 0.10)
TEXT = (0.93, 0.94, 0.95)
MUTED = (0.56, 0.59, 0.63)


def _rr(cr, x, y, w, h, r) -> None:
    r = min(r, w / 2.0, h / 2.0)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def _text(cr, text: str, cx: float, cy: float, width: float, size_pt: float,
          color: tuple, bold: bool = False, align_center: bool = True) -> None:
    """以 cx,cy 为中心 (水平) 绘制文本; width 为排版宽度 (居中时以 cx 为中点)。"""
    try:
        import gi
        gi.require_version("Pango", "1.0")
        gi.require_version("PangoCairo", "1.0")
        from gi.repository import Pango, PangoCairo

        layout = PangoCairo.create_layout(cr)
        layout.set_width(int(width * Pango.SCALE))
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_alignment(Pango.Alignment.CENTER if align_center else Pango.Alignment.LEFT)
        fd = Pango.FontDescription.from_string("Noto Sans CJK SC")
        fd.set_size(int(size_pt * Pango.SCALE))
        if bold:
            fd.set_weight(Pango.Weight.BOLD)
        layout.set_font_description(fd)
        layout.set_text(str(text), -1)
        _ink, logical = layout.get_pixel_extents()
        # 居中时: 以排版框 (width) 的左边缘为起点, 由 Pango 对齐负责居中
        x = cx - width / 2.0 if align_center else cx
        y = cy - logical.height / 2.0
        cr.set_source_rgb(*color)
        cr.move_to(x, y)
        PangoCairo.show_layout(cr, layout)
    except Exception:  # noqa: BLE001
        cr.set_source_rgb(*color)
        cr.select_font_face("Sans")
        cr.set_font_size(size_pt * 1.28)
        ext = cr.text_extents(str(text))
        cr.move_to(cx - ext.width / 2.0 if align_center else cx, cy - ext.height / 2.0)
        cr.show_text(str(text))


def _short(text: str, limit: int = 10) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit] + "…"


class Overlays:
    def __init__(self) -> None:
        self._win = None
        self._area = None
        self._built = threading.Event()
        self._mode = ""               # "" | "phrases" | "switcher"
        self._slots: dict[str, dict] = {}
        self._apps: list[dict] = []
        self._index = 0

    # ── 公共 API (任意线程) ──────────────────────────────────────────────
    def show_phrases(self, slots: dict[str, dict]) -> None:
        host = get_host()
        if not host.ensure():
            return
        self._mode = "phrases"
        self._slots = slots
        self._built.clear()
        host.call(self._do_show, "phrases")

    def show_switcher(self, apps: list[dict], index: int = 0) -> None:
        host = get_host()
        if not host.ensure():
            return
        self._mode = "switcher"
        self._apps = list(apps)
        self._index = max(0, min(index, max(0, len(apps) - 1)))
        self._built.clear()
        host.call(self._do_show, "switcher")

    def update_switcher(self, index: int, apps: list[dict] | None = None) -> None:
        if apps is not None:
            self._apps = list(apps)
        self._index = max(0, min(index, max(0, len(self._apps) - 1)))
        get_host().call(self._redraw)

    def hide(self) -> None:
        get_host().call(self._do_hide)

    # ── GTK 线程内 ───────────────────────────────────────────────────────
    def _ensure_window(self) -> None:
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
            win.set_app_paintable(True)
            try:
                screen = win.get_screen()
                visual = screen.get_rgba_visual()
                if visual is not None:
                    win.set_visual(visual)
            except Exception:  # noqa: BLE001
                pass
            area = Gtk.DrawingArea()
            area.connect("draw", self._on_draw)
            win.add(area)
            win.connect("destroy", lambda *_a: None)
            self._win = win
            self._area = area
        except Exception as exc:  # noqa: BLE001
            log.error("浮层窗口创建失败: %s", exc)
        finally:
            self._built.set()

    def _do_show(self, mode: str) -> None:
        self._ensure_window()
        if self._win is None:
            return
        w, h = (620, 520) if mode == "phrases" else (560, 440)
        self._win.resize(w, h)
        try:
            from gi.repository import Gdk
            screen = Gdk.Screen.get_default()
            sw = screen.get_width()
            sh = screen.get_height()
            self._win.move(max(0, (sw - w) // 2), max(0, (sh - h) // 2))
        except Exception:  # noqa: BLE001
            pass
        self._area.set_size_request(w, h)
        self._area.queue_draw()
        self._win.show_all()

    def _do_hide(self) -> None:
        if self._win is not None:
            self._win.hide()

    def _redraw(self) -> None:
        if self._area is not None:
            self._area.queue_draw()

    def _on_draw(self, widget, cr):
        w = widget.get_allocated_width()
        h = widget.get_allocated_height()
        cr.set_source_rgba(BG[0], BG[1], BG[2], 0.96)
        _rr(cr, 0.5, 0.5, w - 1, h - 1, 18)
        cr.fill_preserve()
        cr.set_source_rgba(BORDER[0], BORDER[1], BORDER[2], 0.35)
        cr.set_line_width(1.4)
        cr.stroke()
        if self._mode == "phrases":
            self._draw_phrases(cr, w, h)
        elif self._mode == "switcher":
            self._draw_switcher(cr, w, h)
        return False

    # ── 常用语五向轮盘 ───────────────────────────────────────────────────
    def _draw_phrases(self, cr, w: int, h: int) -> None:
        _text(cr, "常用语", w / 2.0, 34, w - 60, 17, TEXT, bold=True)
        _text(cr, "方向键 / OK 选择 · 单击=中文 · 双击=英文 · 返回关闭",
              w / 2.0, 62, w - 60, 9.5, MUTED)

        cx = w / 2.0
        cy = h / 2.0 + 28
        R = min(w, h) / 2.0 - 84
        r_in = R * 0.42

        sectors = [
            ("up", -135, -45, "↑", CARD_ALT),
            ("right", -45, 45, "→", CARD),
            ("down", 45, 135, "↓", CARD_ALT),
            ("left", 135, 225, "←", CARD),
        ]
        for slot, a0, a1, arrow, base in sectors:
            cr.new_sub_path()
            cr.arc(cx, cy, R, math.radians(a0), math.radians(a1))
            cr.arc_negative(cx, cy, r_in + 4, math.radians(a1), math.radians(a0))
            cr.close_path()
            cr.set_source_rgb(*base)
            cr.fill_preserve()
            cr.set_source_rgba(1, 1, 1, 0.10)
            cr.set_line_width(1.4)
            cr.stroke()

            mid = math.radians((a0 + a1) / 2.0)
            r_text = (R + r_in) / 2.0 - 4
            tx = cx + math.cos(mid) * r_text
            ty = cy + math.sin(mid) * r_text
            phrase = self._slots.get(slot)
            if phrase and phrase.get("zh"):
                _text(cr, _short(str(phrase.get("zh", "")), 5), tx, ty, 96, 11.5,
                      TEXT, bold=True)
            else:
                _text(cr, "未分配", tx, ty, 90, 10.5, MUTED)
            # 方向箭头标记 (靠近外圈)
            ax = cx + math.cos(mid) * (R - 15)
            ay = cy + math.sin(mid) * (R - 15)
            _text(cr, arrow, ax, ay, 30, 10, MUTED, bold=True)

        # 中心 OK 键
        cr.new_sub_path()
        cr.arc(cx, cy, r_in, 0, 2 * math.pi)
        cr.set_source_rgb(*CARD_SEL)
        cr.fill_preserve()
        cr.set_source_rgb(*ACCENT)
        cr.set_line_width(2.0)
        cr.stroke()
        ok_phrase = self._slots.get("ok")
        _text(cr, "OK", cx, cy - 21, 80, 9.5, ACCENT, bold=True)
        if ok_phrase and ok_phrase.get("zh"):
            _text(cr, _short(str(ok_phrase.get("zh", "")), 4), cx, cy + 8, 96, 12.5,
                  TEXT, bold=True)
        else:
            _text(cr, "未分配", cx, cy + 6, 80, 10.5, MUTED)

    # ── 应用快速切换器 ───────────────────────────────────────────────────
    def _draw_switcher(self, cr, w: int, h: int) -> None:
        _text(cr, "切换应用", w / 2.0, 34, w - 60, 17, TEXT, bold=True)
        _text(cr, "方向键选择 · OK 切换 · 返回关闭", w / 2.0, 62, w - 60, 9.5, MUTED)
        apps = self._apps
        if not apps:
            _text(cr, "没有检测到运行中的应用窗口", w / 2.0, h / 2.0, w - 80, 12, MUTED)
            return
        row_h = 46.0
        gap = 8.0
        top = 96.0
        max_rows = max(1, int((h - top - 26) // (row_h + gap)))
        start = 0
        if len(apps) > max_rows:
            start = max(0, min(self._index - max_rows // 2, len(apps) - max_rows))
        for row_i, app in enumerate(apps[start:start + max_rows]):
            gi_idx = start + row_i
            y = top + row_i * (row_h + gap)
            x = 26.0
            rw = w - 52.0
            _rr(cr, x, y, rw, row_h, 10)
            if gi_idx == self._index:
                cr.set_source_rgb(*CARD_SEL)
                cr.fill_preserve()
                cr.set_source_rgb(*ACCENT)
                cr.set_line_width(1.6)
                cr.stroke()
            else:
                cr.set_source_rgb(*CARD)
                cr.fill()
            _text(cr, str(app.get("label", "")), x + 20, y + row_h / 2.0, rw - 150, 12.5,
                  TEXT if gi_idx == self._index else MUTED,
                  bold=(gi_idx == self._index), align_center=False)
            if gi_idx == self._index:
                _text(cr, "OK 切换", x + rw - 44, y + row_h / 2.0, 60, 9.5,
                      ACCENT, bold=True)
        if len(apps) > 1:
            _text(cr, f"{self._index + 1} / {len(apps)}", w - 46, h - 20, 70, 9, MUTED)
