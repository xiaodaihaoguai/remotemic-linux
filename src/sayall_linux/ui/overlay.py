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

import cairo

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


# ── 应用图标兜底解析 (.desktop Icon= / GTK 图标主题) ──────────────────────
_DESKTOP_ICON_SPEC: dict[str, str] | None = None
_ICON_CACHE: dict[str, object] = {}
_ICON_MISS = object()


def _build_desktop_icon_map() -> dict[str, str]:
    global _DESKTOP_ICON_SPEC
    if _DESKTOP_ICON_SPEC is not None:
        return _DESKTOP_ICON_SPEC
    import os
    from pathlib import Path
    result: dict[str, str] = {}
    dirs = [
        Path.home() / ".local" / "share" / "applications",
        Path("/usr/share/applications"),
        Path("/var/lib/snapd/desktop/applications"),
    ]
    for d in dirs:
        if not d.is_dir():
            continue
        for f in d.glob("*.desktop"):
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            icon = None
            swc = None
            exe_first = None
            in_entry = False
            for line in text.splitlines():
                line = line.strip()
                if line.startswith("["):
                    in_entry = (line == "[Desktop Entry]")
                    continue
                if not in_entry:
                    continue
                if line.startswith("Icon="):
                    icon = line[5:].strip()
                elif line.startswith("StartupWMClass="):
                    swc = line[15:].strip()
                elif line.startswith("Exec=") and exe_first is None:
                    exe_first = line[5:].strip()
            if not icon:
                continue
            keys = {f.stem.lower()}
            if swc:
                keys.add(swc.lower())
            if exe_first:
                first = exe_first.split()[0].strip('"')
                base = os.path.basename(first).lower()
                keys.add(base)
                if base.endswith(".appimage"):
                    keys.add(base[:-9])
            for k in keys:
                result.setdefault(k, icon)
    _DESKTOP_ICON_SPEC = result
    return result


def _pixbuf_to_surface(pix):
    from gi.repository import Gdk
    w, h = pix.get_width(), pix.get_height()
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(surf)
    Gdk.cairo_set_source_pixbuf(cr, pix, 0, 0)
    cr.paint()
    return surf


def _fallback_icon_surface(cls: str):
    """GTK 线程内解析应用图标: .desktop 的 Icon= → 图标主题/文件搜索。"""
    if cls in _ICON_CACHE:
        v = _ICON_CACHE[cls]
        return None if v is _ICON_MISS else v
    surf = None
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf, Gtk
        from pathlib import Path

        theme = Gtk.IconTheme.get_default()
        spec_map = _build_desktop_icon_map()
        spec = spec_map.get(cls)
        if not spec and "." in cls:
            tail = cls.rsplit(".", 1)[-1]
            if len(tail) >= 3:
                for k, v in spec_map.items():
                    if tail in k:
                        spec = v
                        break
        alias = {
            "gnome-terminal-server": "utilities-terminal",
            "code": "vscode",
            "wechat": "wechat",
            "md.obsidian.obsidian": "obsidian",
            "obsidian": "obsidian",
        }
        candidates: list[str] = []
        for c in (spec, cls, alias.get(cls)):
            if c and c not in candidates:
                candidates.append(c)
        pix = None
        for cand in candidates:
            if cand.startswith("/"):
                if Path(cand).exists():
                    try:
                        pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(cand, 64, 64, True)
                        break
                    except Exception:  # noqa: BLE001
                        pass
            if theme.has_icon(cand):
                try:
                    pix = theme.load_icon(cand, 64, 0)
                    break
                except Exception:  # noqa: BLE001
                    pass
            for base in (Path("/usr/share/icons"), Path.home() / ".local" / "share" / "icons",
                         Path("/usr/share/pixmaps")):
                if not base.exists():
                    continue
                patterns = [f"*/apps/{cand}.png", f"*/apps/{cand}.svg",
                            f"{cand}.png", f"{cand}.svg"]
                found = None
                for pat in patterns:
                    hits = list(base.glob(pat))
                    if hits:
                        found = hits[0]
                        break
                if found is not None:
                    try:
                        pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(found), 64, 64, True)
                        break
                    except Exception:  # noqa: BLE001
                        pass
            if pix is not None:
                break
        if pix is not None:
            surf = _pixbuf_to_surface(pix)
    except Exception:  # noqa: BLE001
        surf = None
    _ICON_CACHE[cls] = surf if surf is not None else _ICON_MISS
    return surf


def _draw_surface(cr, surf, x: float, y: float, size: float) -> None:
    sw = surf.get_width()
    sh = surf.get_height()
    if sw <= 0 or sh <= 0:
        return
    s = min(size / sw, size / sh)
    dw, dh = sw * s, sh * s
    cr.save()
    cr.translate(x + (size - dw) / 2.0, y + (size - dh) / 2.0)
    cr.scale(s, s)
    cr.set_source_surface(surf, 0, 0)
    try:
        cr.get_source().set_filter(cairo.FILTER_GOOD)
    except Exception:  # noqa: BLE001
        pass
    cr.paint()
    cr.restore()


def _short(text: str, limit: int = 10) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit] + "…"


def _working_monitor():
    """「工作屏幕」显示器: 前台窗口中心所在 -> 鼠标指针所在 -> 主显示器。"""
    try:
        import gi
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk
        display = Gdk.Display.get_default()
        if display is None:
            return None
        monitor = None
        try:
            from ..platform import x11_injector
            info = x11_injector.active_window_info()
            if info and info.get("w") and info.get("h"):
                monitor = display.get_monitor_at_point(
                    int(info["x"] + info["w"] / 2.0),
                    int(info["y"] + info["h"] / 2.0))
        except Exception:  # noqa: BLE001
            monitor = None
        if monitor is None:
            try:
                from ..platform import x11_injector
                px, py = x11_injector._pointer_pos()
                monitor = display.get_monitor_at_point(int(px), int(py))
            except Exception:  # noqa: BLE001
                monitor = None
        if monitor is None:
            try:
                monitor = display.get_primary_monitor() or display.get_monitor(0)
            except Exception:  # noqa: BLE001
                monitor = None
        return monitor
    except Exception as exc:  # noqa: BLE001
        log.debug("定位工作显示器失败: %s", exc)
        return None


def _working_monitor_geo(w: int, h: int) -> tuple[int, int] | None:
    """浮层窗口左上角坐标 (居中于工作显示器)。"""
    mon = _working_monitor()
    if mon is None:
        return None
    g = mon.get_geometry()
    return (g.x + max(0, (g.width - w) // 2),
            g.y + max(0, (g.height - h) // 2))


def _dock_bottom_geo(w: int, h: int) -> tuple[int, int] | None:
    """Dock 应用条左上角坐标: 工作显示器底部居中 (对齐快捷启动栏位置)。"""
    mon = _working_monitor()
    if mon is None:
        return None
    g = mon.get_geometry()
    return (g.x + max(0, (g.width - w) // 2),
            g.y + max(0, g.height - h - 8))


def _surface_for_spec(spec: str):
    """按 .desktop Icon= 值 (路径/主题名) 解析 64px 图标 surface。"""
    if not spec:
        return None
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf, Gtk
        from pathlib import Path
        pix = None
        if spec.startswith("/"):
            if Path(spec).exists():
                try:
                    pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(spec, 64, 64, True)
                except Exception:  # noqa: BLE001
                    pix = None
        else:
            theme = Gtk.IconTheme.get_default()
            if theme.has_icon(spec):
                try:
                    pix = theme.load_icon(spec, 64, 0)
                except Exception:  # noqa: BLE001
                    pix = None
        if pix is None:
            for base in (Path("/usr/share/icons"),
                         Path.home() / ".local" / "share" / "icons",
                         Path("/usr/share/pixmaps")):
                if not base.exists():
                    continue
                for pat in (f"*/apps/{spec}.png", f"*/apps/{spec}.svg",
                            f"{spec}.png", f"{spec}.svg"):
                    hits = list(base.glob(pat))
                    if hits:
                        try:
                            pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                                str(hits[0]), 64, 64, True)
                        except Exception:  # noqa: BLE001
                            pix = None
                        break
                if pix is not None:
                    break
        if pix is not None:
            return _pixbuf_to_surface(pix)
    except Exception:  # noqa: BLE001
        return None
    return None


class Overlays:
    def __init__(self) -> None:
        self._win = None
        self._area = None
        self._built = threading.Event()
        self._mode = ""               # "" | "phrases" | "switcher"
        self._slots: dict[str, dict] = {}
        self._apps: list[dict] = []
        self._index = 0
        self._dock_icon_cache: dict[str, object] = {}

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
        self.update_dock(index, apps)

    def show_dock(self, apps: list[dict], index: int = 0) -> None:
        host = get_host()
        if not host.ensure():
            return
        self._mode = "dock"
        self._apps = list(apps)
        self._index = max(0, min(index, max(0, len(apps) - 1)))
        self._built.clear()
        host.call(self._do_show, "dock")

    def update_dock(self, index: int, apps: list[dict] | None = None) -> None:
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
        if mode in ("dock", "switcher"):
            # Dock 风格应用条: 宽度随应用数量伸缩, 吸附在工作屏幕底部
            n = max(1, len(self._apps))
            mon = _working_monitor()
            maxw = max(200, int(mon.get_geometry().width) - 24) if mon is not None else 1500
            w = max(120, min(maxw, 36 + n * 70))
            h = 132
            geo = _dock_bottom_geo(w, h)
        else:
            w, h = (620, 520) if mode == "phrases" else (560, 440)
            geo = _working_monitor_geo(w, h)
        self._win.resize(w, h)
        if geo is not None:
            self._win.move(geo[0], geo[1])
        else:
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
        elif self._mode in ("switcher", "dock"):
            self._draw_dock(cr, w, h)
        return False

    # ── 常用语五向轮盘 ───────────────────────────────────────────────────
    def _draw_phrases(self, cr, w: int, h: int) -> None:
        _text(cr, "快捷短语", w / 2.0, 34, w - 60, 17, TEXT, bold=True)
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

    # ── Dock 风格应用条 (对齐桌面快捷启动栏) ───────────────────────────
    def _draw_dock(self, cr, w: int, h: int) -> None:
        apps = self._apps
        n = max(1, len(apps))
        if not apps:
            _text(cr, "快捷启动栏为空", w / 2.0, h / 2.0, w - 40, 12, MUTED)
            return
        bar_y = h - 102.0
        bar_h = 94.0
        grad = cairo.LinearGradient(0, bar_y, 0, bar_y + bar_h)
        grad.add_color_stop_rgba(0.0, BG[0], BG[1], BG[2], 0.97)
        grad.add_color_stop_rgba(1.0, 0.058, 0.067, 0.087, 0.97)
        _rr(cr, 2.0, bar_y, w - 4.0, bar_h, 20)
        cr.set_source(grad)
        cr.fill_preserve()
        cr.set_source_rgba(BORDER[0], BORDER[1], BORDER[2], 0.5)
        cr.set_line_width(1.2)
        cr.stroke()

        step = (w - 16.0) / n
        for i, app in enumerate(apps):
            cx = 8.0 + step * (i + 0.5)
            cy = bar_y + bar_h / 2.0 - 4.0
            sel = (i == self._index)
            surf = self._dock_icon(app)
            size = 58.0 if sel else 48.0
            if sel:
                cr.arc(cx, cy, size / 2.0 + 7.0, 0, 2 * math.pi)
                cr.set_source_rgba(ACCENT[0], ACCENT[1], ACCENT[2], 0.16)
                cr.fill()
                cr.arc(cx, cy, size / 2.0 + 7.0, 0, 2 * math.pi)
                cr.set_source_rgba(ACCENT[0], ACCENT[1], ACCENT[2], 0.85)
                cr.set_line_width(1.8)
                cr.stroke()
                self._draw_dock_bubble(cr, cx, w, str(app.get("label", "")))
            if surf is not None:
                _draw_surface(cr, surf, cx - size / 2.0, cy - size / 2.0, size)
            else:
                _rr(cr, cx - size / 2.0, cy - size / 2.0, size, size, size * 0.24)
                cr.set_source_rgb(0.27, 0.30, 0.36)
                cr.fill()
                ch = str(app.get("label", "?"))[:1].upper()
                _text(cr, ch, cx, cy, size, 15, TEXT, bold=True)
            if app.get("running"):
                cr.arc(cx, bar_y + bar_h - 9.0, 3.0, 0, 2 * math.pi)
                if sel:
                    cr.set_source_rgb(*ACCENT)
                else:
                    cr.set_source_rgba(0.65, 0.68, 0.73, 0.9)
                cr.fill()

    def _draw_dock_bubble(self, cr, cx: float, w: float, label: str) -> None:
        cr.select_font_face("Noto Sans CJK SC")
        cr.set_font_size(10.5)
        tw = cr.text_extents(label).width
        bw = min(tw + 26.0, w - 24.0)
        bx = max(12.0, min(cx - bw / 2.0, w - bw - 12.0))
        by, bh = 10.0, 28.0
        _rr(cr, bx, by, bw, bh, 14)
        cr.set_source_rgba(0.10, 0.12, 0.15, 0.96)
        cr.fill_preserve()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.14)
        cr.set_line_width(1.0)
        cr.stroke()
        _text(cr, label, bx + bw / 2.0, by + bh / 2.0, bw - 8.0, 10.5, TEXT, bold=True)

    def _dock_icon(self, app: dict):
        key = app.get("cls") or ("spec:" + str(app.get("icon")))
        if key in self._dock_icon_cache:
            return self._dock_icon_cache[key]
        surf = None
        icon = app.get("icon")
        if icon is not None and not isinstance(icon, str):
            surf = icon                      # 已解码的 _NET_WM_ICON surface
        elif isinstance(icon, str) and icon:
            surf = _surface_for_spec(icon)
        if surf is None and app.get("cls"):
            surf = _fallback_icon_surface(str(app["cls"]))
        self._dock_icon_cache[key] = surf
        return surf

