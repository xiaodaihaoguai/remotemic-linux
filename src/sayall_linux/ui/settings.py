"""SayAll-Linux 主设置界面 — 1:1 对标无线麦 SayAll 2.0.9 的深色视觉布局。

专注 小米蓝牙语音遥控器 2 Pro (RC003)。
页面: 按键映射 / 聚焦与翻页 / 组合动作 / 键位方案 / 常用语 / 鼠标模式 /
      连接与语音(含豆包 20h 额度实时进度与 API 配置) / 回眸 / 设置 / 个人中心
"""
from __future__ import annotations

import logging
import math
import subprocess
import sys
from pathlib import Path

import cairo
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango

from .. import __version__
from ..config import CONFIG_PATH, load_config, save_config
from ..constants import KEY_MAP
from ..mapping.actions import SYSTEM_ACTIONS, Action
from ..mapping.catalog import CatalogItem, build_catalog
from ..mapping.focus_scroll import FOCUS_MODE_LABELS, SCROLL_MODE_LABELS, FocusScrollStore
from ..mapping.presets import build_presets
from ..mapping.profiles import (
    ProfileStore,
    default_ai_tools,
    normalize_ai_tool,
    tool_classes,
)
from ..platform import x11_injector
from ..runtime_state import (
    read_status,
    restart_daemon,
    start_daemon_detached,
    stop_daemon,
)
from ..stats import usage
from . import artwork

log = logging.getLogger(__name__)

# ── 按键元数据 ────────────────────────────────────────────────────────────
KEY_LABELS = {
    "up": "上键", "down": "下键", "left": "左键", "right": "右键",
    "ok": "确定键", "back": "返回键", "home": "主页键", "menu": "菜单键",
    "volume_up": "音量 +", "volume_down": "音量 -", "power": "电源键",
    "tv": "TV 键", "voice": "语音键",
}
KEY_ICONS = {
    "power": ("system-shutdown-symbolic", "⏻"),
    "voice": ("audio-input-microphone-symbolic", "🎤"),
    "up": ("go-up-symbolic", "↑"),
    "down": ("go-down-symbolic", "↓"),
    "left": ("go-previous-symbolic", "←"),
    "right": ("go-next-symbolic", "→"),
    "ok": ("emblem-ok-symbolic", "✓"),
    "back": ("edit-undo-symbolic", "↩"),
    "home": ("go-home-symbolic", "⌂"),
    "menu": ("open-menu-symbolic", "☰"),
    "volume_up": ("audio-volume-high-symbolic", "+"),
    "volume_down": ("audio-volume-low-symbolic", "-"),
    "tv": ("video-display-symbolic", "TV"),
}
GESTURE_LABELS = {"single": "单击", "double": "双击", "long": "长按"}
EDITABLE_GESTURES = ("single", "double", "long")
GLOBAL_KEYS = ("power", "home", "tv")
LEFT_KEYS = ("power", "up", "left", "back", "home", "menu")
RIGHT_KEYS = ("voice", "right", "ok", "down", "volume_up", "volume_down", "tv")
SLOT_LABELS = [("", "不分配"), ("ok", "OK"), ("up", "上"), ("down", "下"),
               ("left", "左"), ("right", "右")]

CSS = b"""
* { font-family: "Noto Sans CJK SC", "Noto Sans", "Sans", sans-serif; }
window { background-color: #1b1c21; color: #ecedef; }
.sidebar { background-color: #1f2025; border-right: 1px solid #2b2d33; }
.sidebar-title { font-size: 13pt; font-weight: 700; color: #ffffff; }
.sidebar-sub { font-size: 8.5pt; color: #8b919a; }
.nav-item { background-color: transparent; background-image: none; border: none;
            box-shadow: none; border-radius: 9px; padding: 8px 12px;
            color: #a9afb8; font-size: 10.5pt; font-weight: 500; }
.nav-item:hover { background-color: #2a2c33; color: #ecedef; }
.nav-item.active { background-color: #24344f; color: #6ea8ff; font-weight: 600; }
.page-title { font-size: 19pt; font-weight: 700; color: #ffffff; }
.page-sub { font-size: 9.5pt; color: #8b919a; }
.card { background-color: #25262b; border: 1px solid #32343b; border-radius: 12px; padding: 14px; }
.card-title { font-size: 11.5pt; font-weight: 700; color: #f2f3f5; }
.card-sub { font-size: 9pt; color: #8b919a; }
.key-card { background-color: #25262b; border: 1px solid #32343b; border-radius: 11px; padding: 7px 8px 6px 8px; }
.key-card.selected { border: 2px solid #4f8df7; background-color: #272a32; }
.card-header-btn { background-color: transparent; background-image: none; border: none;
                   box-shadow: none; padding: 0; min-height: 0; }
.card-header-btn:hover { background-color: transparent; }
.key-name { font-size: 10pt; font-weight: 700; color: #f2f3f5; }
.key-icon { color: #cfd4dc; }
.chip { background-color: #33353d; color: #aeb4bd; border-radius: 6px; padding: 2px 8px; font-size: 8.5pt; }
.chip-green { background-color: rgba(53, 199, 89, 0.16); color: #35c759; }
.chip-amber { background-color: rgba(230, 162, 60, 0.16); color: #e6a23c; }
.chip-blue { background-color: rgba(79, 141, 247, 0.16); color: #6ea8ff; }
.gesture-cell { background-color: #2c2e34; background-image: none; border: none;
                box-shadow: none; border-radius: 7px; padding: 4px 3px; min-height: 0; }
.gesture-cell:hover { background-color: #363942; }
.gesture-label { font-size: 7.5pt; color: #8b919a; }
.gesture-action { font-size: 9pt; font-weight: 600; color: #6ea8ff; }
.gesture-action-none { font-size: 9pt; color: #6f757e; }
.pill { border-radius: 14px; padding: 4px 15px; background-color: #2a2c32;
        background-image: none; border: 1px solid #3a3d45; color: #b7bdc6;
        font-size: 9.5pt; font-weight: 600; box-shadow: none; min-height: 0; }
.pill:hover { background-color: #32353d; }
.pill.active { background-color: #24344f; border-color: #4f8df7; color: #7db0ff; }
button, button { background-color: #2f3138; background-image: none; color: #ecedef;
              border: 1px solid #3d4048; border-radius: 8px; padding: 6px 12px;
              box-shadow: none; font-size: 9.5pt; }
button:hover { background-color: #393c45; }
button.accent { background-color: #2b5db8; border-color: #4f8df7; color: #ffffff; font-weight: 600; }
button.accent:hover { background-color: #346bcc; }
button.danger { color: #ff8080; border-color: #5b3333; }
.hint { color: #8b919a; font-size: 9pt; }
.hint-small { color: #7b818a; font-size: 8.5pt; }
.row-ok { color: #35c759; font-weight: 600; }
.row-warn { color: #e6a23c; font-weight: 600; }
.big-title { font-size: 15pt; font-weight: 700; color: #ffffff; }
.stat-value { font-size: 22pt; font-weight: 700; color: #ffffff; }
.stat-label { font-size: 9pt; color: #8b919a; }
.rank-row { padding: 4px 0; }
.rank-num { color: #6ea8ff; font-weight: 700; font-size: 9.5pt; }
.rank-name { font-size: 10pt; color: #e3e5e8; }
.rank-count { font-size: 9.5pt; color: #9aa0a8; }
.row-accent { color: #6ea8ff; font-weight: 600; }
row, entry { background-color: #2a2c32; color: #ecedef; border-radius: 7px; }
entry { border: 1px solid #3a3d45; padding: 6px 8px; }
entry:focus { border-color: #4f8df7; }
dropdown, combobox button, comboboxtext button { background-color: #2f3138; color: #ecedef;
              border: 1px solid #3d4048; border-radius: 8px; padding: 5px 8px; box-shadow: none; }
list { background-color: #2f3138; color: #ecedef; }
progressbar.quota-bar trough { min-height: 10px; background-color: #2c2e34;
                               border-radius: 5px; border: none; }
progressbar.quota-bar progress { min-height: 10px; background-color: #4f8df7; border-radius: 5px; }
scale trough { background-color: #2c2e34; border-radius: 4px; min-height: 4px; }
scale highlight { background-color: #4f8df7; border-radius: 4px; }
scale slider { background-color: #ecedef; border: 1px solid #8b919a; border-radius: 50%;
               min-width: 14px; min-height: 14px; }
separator { background-color: #32343b; }
.dialog-bg { background-color: #202126; }
.fs-app-row { background-color: #25262b; background-image: none; border: 1px solid #32343b;
              border-radius: 10px; padding: 8px 10px; box-shadow: none; }
.fs-app-row:hover { background-color: #2c2f36; }
.fs-app-row.selected { border: 2px solid #4f8df7; background-color: #272a32; }
.fs-binding-row { background-color: transparent; background-image: none; border: none;
                  box-shadow: none; padding: 2px 4px; color: #8b919a; font-size: 9pt; }
.fs-binding-row:hover { color: #6ea8ff; background-color: transparent; }
.action-row { background-color: #2c2e34; background-image: none; border: 1px solid #383b44;
              border-radius: 8px; padding: 6px 10px; box-shadow: none; }
.action-row:hover { background-color: #363942; border-color: #4f8df7; }
.action-row-name { font-size: 10pt; color: #ecedef; }
"""


def _rr(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    r = min(r, w / 2.0, h / 2.0)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def _translate(widget: Gtk.Widget, dest: Gtk.Widget) -> tuple[float, float] | None:
    """兼容 PyGObject 新旧返回值: translate_coordinates 可能返回 (x, y) 或 (ok, x, y)。"""
    try:
        res = widget.translate_coordinates(dest, 0, 0)
    except Exception:  # noqa: BLE001
        return None
    if res is None:
        return None
    if len(res) == 3:
        ok, x, y = res
        return (float(x), float(y)) if ok else None
    if len(res) == 2:
        return float(res[0]), float(res[1])
    return None


def _clear_box(box: Gtk.Container) -> None:
    for child in box.get_children():
        box.remove(child)


def _icon_widget(logical: str) -> Gtk.Widget:
    name, fallback = KEY_ICONS[logical]
    try:
        theme = Gtk.IconTheme.get_default()
        if theme.has_icon(name):
            img = Gtk.Image.new_from_icon_name(name, Gtk.IconSize.MENU)
            img.get_style_context().add_class("key-icon")
            return img
    except Exception:  # noqa: BLE001
        pass
    lbl = Gtk.Label(label=fallback)
    lbl.get_style_context().add_class("key-icon")
    return lbl


def _heading(title: str, subtitle: str = "") -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
    t = Gtk.Label(label=title)
    t.get_style_context().add_class("page-title")
    t.set_xalign(0.0)
    box.pack_start(t, False, False, 0)
    if subtitle:
        s = Gtk.Label(label=subtitle)
        s.get_style_context().add_class("page-sub")
        s.set_xalign(0.0)
        box.pack_start(s, False, False, 0)
    return box


def _scrolled(child: Gtk.Widget) -> Gtk.ScrolledWindow:
    sw = Gtk.ScrolledWindow()
    sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    sw.set_overlay_scrolling(False)
    sw.add(child)
    return sw


# ── 遥控器矢量画布 ────────────────────────────────────────────────────────
class RemoteCanvas(Gtk.DrawingArea):
    """银色拉丝小米 RC003 实物图 (Cairo) + 点击选键命中。"""

    def __init__(self, on_select=None, width: int = 280, height: int = 560,
                 interactive: bool = True) -> None:
        super().__init__()
        self.set_size_request(width, height)
        self._on_select = on_select
        self.selected = ""
        self.anchors: dict[str, tuple[float, float, float, float]] = {}
        self.connect("draw", self._on_draw)
        if interactive:
            self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
            self.connect("button-press-event", self._on_click)

    def _on_draw(self, widget, cr):
        w = widget.get_allocated_width()
        h = widget.get_allocated_height()
        rw = min(152.0, w * 0.62)
        rh = min(h - 14.0, 536.0)
        self.anchors = artwork.draw_rc003_remote(cr, w / 2.0, h / 2.0, rw, rh,
                                                 selected=self.selected)
        return False

    def _on_click(self, widget, event):
        for key, (ax, ay, rx, ry) in self.anchors.items():
            dx = (event.x - ax) / max(rx, 1.0)
            dy = (event.y - ay) / max(ry, 1.0)
            if dx * dx + dy * dy <= 1.2:
                if self._on_select:
                    self._on_select(key)
                return True
        return False


# ── 统计柱状图 ────────────────────────────────────────────────────────────
class BarChart(Gtk.DrawingArea):
    def __init__(self) -> None:
        super().__init__()
        self.set_size_request(-1, 170)
        self.data: list[dict] = []
        self.connect("draw", self._on_draw)

    def set_data(self, rows: list[dict]) -> None:
        self.data = rows or []
        self.queue_draw()

    def _on_draw(self, widget, cr):
        w = widget.get_allocated_width()
        h = widget.get_allocated_height()
        rows = self.data
        values = [float(r.get("value", 0.0)) for r in rows]
        maxv = max(values) if values else 0.0
        if not rows or maxv <= 0:
            cr.set_source_rgb(0.55, 0.58, 0.63)
            cr.select_font_face("Sans")
            cr.set_font_size(11)
            cr.move_to(w / 2.0 - 46, h / 2.0)
            cr.show_text("最近 14 天暂无语音记录")
            return False
        left, right, top, bottom = 6.0, 6.0, 12.0, 22.0
        plot_w = max(10.0, w - left - right)
        plot_h = max(10.0, h - top - bottom)
        n = len(rows)
        gap = 5.0
        bw = max(6.0, (plot_w - gap * (n - 1)) / n)
        for i, r in enumerate(rows):
            v = float(r.get("value", 0.0))
            bh = plot_h * (v / maxv) if v > 0 else 2.0
            x = left + i * (bw + gap)
            y = top + plot_h - bh
            if v > 0:
                cr.set_source_rgba(0.31, 0.55, 0.96, 0.95)
            else:
                cr.set_source_rgba(0.35, 0.37, 0.42, 0.7)
            _rr(cr, x, y, bw, bh, min(3.0, bw / 2.0))
            cr.fill()
            cr.set_source_rgb(0.52, 0.55, 0.60)
            cr.select_font_face("Sans")
            cr.set_font_size(7.5)
            label = str(r.get("label", ""))
            tw = cr.text_extents(label).width
            if i % 2 == 0 or n <= 8:
                cr.move_to(x + bw / 2.0 - tw / 2.0, h - 7.0)
                cr.show_text(label)
        return False


# ── 主应用 ────────────────────────────────────────────────────────────────
class SettingsApp:
    def __init__(self, initial_page: str = "keys") -> None:
        self.store = ProfileStore()
        self.store.load(presets=build_presets())
        self.fs_store = FocusScrollStore()
        self.fs_store.load()
        self.fs_selected: str = ""
        self._fs_msg: str = ""
        self.current_profile = "default"
        self.selected_key = "ok"
        self.key_cards: dict[str, Gtk.Widget] = {}
        self.key_cell_labels: dict[tuple[str, str], Gtk.Label] = {}
        self.key_card_chips: dict[str, Gtk.Label] = {}
        self.nav_buttons: dict[str, Gtk.Button] = {}
        self._gain_save_id: int = 0
        self._lines_timer_id: int = 0
        self._tick_timer_id: int = 0
        self._build_ui()
        self._switch_page(initial_page)
        self._tick_timer_id = GLib.timeout_add(1500, self._on_tick)

    # ── 窗口框架 ─────────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        self.win = Gtk.Window(title="SayAll-Linux · 设置")
        self.win.set_default_size(1380, 900)
        self.win.set_size_request(1180, 760)
        self.win.connect("destroy", Gtk.main_quit)
        try:
            if artwork.ICON_PNG_PATH.exists():
                self.win.set_icon_from_file(str(artwork.ICON_PNG_PATH))
        except Exception:  # noqa: BLE001
            pass
        self._apply_css(self.win)

        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        root.pack_start(self._build_sidebar(), False, False, 0)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(120)
        pages = [
            ("keys", "按键映射", self._build_keys_page),
            ("scroll", "聚焦与翻页", self._build_scroll_page),
            ("macros", "组合动作", self._build_macros_page),
            ("profiles", "键位方案", self._build_profiles_page),
            ("ai_tools", "AI 工具切换", self._build_ai_tools_page),
            ("phrases", "常用语", self._build_phrases_page),
            ("mouse", "鼠标模式", self._build_mouse_page),
            ("conn", "连接与语音", self._build_conn_page),
            ("history", "回眸", self._build_history_page),
            ("settings", "设置", self._build_settings_page),
            ("center", "个人中心", self._build_center_page),
        ]
        for key, _, builder in pages:
            self.stack.add_named(builder(), key)
        root.pack_start(self.stack, True, True, 0)
        self.win.add(root)
        self.win.show_all()
        self._lines_timer_id = GLib.timeout_add(700, self._lines_tick)

    @staticmethod
    def _apply_css(widget: Gtk.Widget) -> None:
        style = Gtk.CssProvider()
        style.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            widget.get_screen(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def _build_sidebar(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.get_style_context().add_class("sidebar")
        box.set_size_request(198, -1)
        box.set_margin_top(0)
        box.set_margin_bottom(0)

        # 顶部 logo
        head = Gtk.Box(spacing=10)
        head.set_margin_top(18)
        head.set_margin_bottom(16)
        head.set_margin_start(14)
        head.set_margin_end(12)
        icon_path = artwork.ICON_PNG_PATH
        if icon_path.exists():
            try:
                pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                    str(icon_path), 42, 42, True)
                img = Gtk.Image.new_from_pixbuf(pix)
                head.pack_start(img, False, False, 0)
            except Exception:  # noqa: BLE001
                pass
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        t = Gtk.Label(label="SayAll-Linux")
        t.get_style_context().add_class("sidebar-title")
        t.set_xalign(0.0)
        s = Gtk.Label(label=f"v{__version__} · RC003 专版")
        s.get_style_context().add_class("sidebar-sub")
        s.set_xalign(0.0)
        title_box.pack_start(t, False, False, 0)
        title_box.pack_start(s, False, False, 0)
        head.pack_start(title_box, False, False, 0)
        box.pack_start(head, False, False, 0)

        nav_items = [
            ("keys", "⌨  按键映射"),
            ("scroll", "⇅  聚焦与翻页"),
            ("macros", "☰  组合动作"),
            ("profiles", "▤  键位方案"),
            ("ai_tools", "⇄  AI 工具切换"),
            ("phrases", "❝  常用语"),
            ("mouse", "◈  鼠标模式"),
            ("conn", "🔗  连接与语音"),
            ("history", "◔  回眸"),
            ("settings", "⚙  设置"),
        ]
        for key, label in nav_items:
            btn = Gtk.Button(label=label)
            btn.get_style_context().add_class("nav-item")
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.connect("clicked", lambda _b, k=key: self._switch_page(k))
            box.pack_start(btn, False, False, 0)
            self.nav_buttons[key] = btn

        # 底部: 个人中心 + 连接状态
        bottom = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        bottom.set_margin_bottom(14)
        bottom.set_margin_start(8)
        bottom.set_margin_end(8)
        sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        bottom.pack_start(sep, False, False, 4)
        center_btn = Gtk.Button(label="◉  个人中心")
        center_btn.get_style_context().add_class("nav-item")
        center_btn.set_relief(Gtk.ReliefStyle.NONE)
        center_btn.connect("clicked", lambda _b: self._switch_page("center"))
        bottom.pack_start(center_btn, False, False, 0)
        self.nav_buttons["center"] = center_btn

        self.sidebar_status = Gtk.Label(label="● 等待连接")
        self.sidebar_status.get_style_context().add_class("chip")
        self.sidebar_status.get_style_context().add_class("chip-amber")
        self.sidebar_status.set_xalign(0.0)
        self.sidebar_status.set_margin_start(8)
        self.sidebar_status.set_text("● 等待连接")
        bottom.pack_start(self.sidebar_status, False, False, 4)
        box.pack_end(bottom, False, False, 0)
        return box

    def _switch_page(self, key: str) -> None:
        if not self.stack.get_child_by_name(key):
            key = "keys"
        self.stack.set_visible_child_name(key)
        for k, btn in self.nav_buttons.items():
            ctx = btn.get_style_context()
            if k == key:
                ctx.add_class("active")
            else:
                ctx.remove_class("active")
        if key == "keys":
            self._refresh_keys_page()
        elif key == "conn":
            self._refresh_conn()
        elif key == "center":
            self._refresh_center()
        elif key == "settings":
            self._refresh_settings()
        elif key == "profiles":
            self._rebuild_profiles_page()
        elif key == "ai_tools":
            self._rebuild_ai_tools_page()
            self._refresh_ai_tool_windows()
        elif key == "macros":
            self._rebuild_macros_page()
        elif key == "phrases":
            self._rebuild_phrases_page()
        elif key == "scroll":
            self._refresh_scroll_page()
        elif key == "history":
            self._refresh_history_page()
        if hasattr(self, "keys_base"):
            self.keys_base.queue_draw()

    # ── 页 1: 按键映射 (视觉遥控器 + 卡片 + 连线) ─────────────────────────
    def _build_keys_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.set_margin_top(10)
        page.set_margin_start(16)
        page.set_margin_end(16)
        page.set_margin_bottom(6)

        top = Gtk.Box(spacing=12)
        top.pack_start(_heading("按键映射", "点击按键进行设置"), False, False, 0)

        toggle_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        tl = Gtk.Label(label="自定义按键")
        tl.get_style_context().add_class("hint")
        tl.set_xalign(0.0)
        self.custom_switch = Gtk.Switch()
        self.custom_switch.set_active(self.store.custom_mapping_enabled)
        self.custom_switch.set_halign(Gtk.Align.START)
        self.custom_switch.connect("state-set", self._on_custom_toggle)
        toggle_box.pack_start(tl, False, False, 0)
        toggle_box.pack_start(self.custom_switch, False, False, 0)
        top.pack_start(toggle_box, False, False, 22)

        btn_new = Gtk.Button(label="创建新的键位方案")
        btn_new.set_valign(Gtk.Align.CENTER)
        btn_new.connect("clicked", self._on_new_profile_from_keys)
        top.pack_end(btn_new, False, False, 0)
        page.pack_start(top, False, False, 0)

        self.pills_box = Gtk.Box(spacing=8)
        page.pack_start(self.pills_box, False, False, 0)

        # 三列布局: 左卡 | 遥控器 | 右卡 (连线直接画在容器底层, 不拦截点击)
        base = Gtk.Box(spacing=18)
        base.set_margin_top(4)

        left_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        left_col.set_size_request(345, -1)
        for logical in LEFT_KEYS:
            left_col.pack_start(self._build_key_card(logical), False, False, 0)

        center_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        center_box.set_hexpand(True)
        center_box.set_valign(Gtk.Align.CENTER)
        self.remote_canvas = RemoteCanvas(
            on_select=self._select_key, width=290, height=560, interactive=True)
        center_box.pack_start(self.remote_canvas, True, True, 0)

        right_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        right_col.set_size_request(360, -1)
        for logical in RIGHT_KEYS:
            right_col.pack_start(self._build_key_card(logical), False, False, 0)

        base.pack_start(left_col, False, False, 0)
        base.pack_start(center_box, True, True, 0)
        base.pack_start(right_col, False, False, 0)

        # 连线画在 base 的 draw 里 (RUN_LAST 前执行 → 位于卡片下层且绝不拦截鼠标/键盘事件)
        base.connect("draw", self._draw_connector_lines)
        self.keys_base = base
        page.pack_start(_scrolled(base), True, True, 0)
        self._refresh_profile_pills()
        return page

    def _build_key_card(self, logical: str) -> Gtk.Widget:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        card.get_style_context().add_class("key-card")
        self.key_cards[logical] = card

        header_btn = Gtk.Button()
        header_btn.get_style_context().add_class("card-header-btn")
        header_btn.set_relief(Gtk.ReliefStyle.NONE)
        hb = Gtk.Box(spacing=6)
        hb.pack_start(_icon_widget(logical), False, False, 0)
        name_lbl = Gtk.Label()
        name_lbl.set_markup(f"<b>{KEY_LABELS[logical]}</b>")
        name_lbl.get_style_context().add_class("key-name")
        hb.pack_start(name_lbl, False, False, 0)
        chip = Gtk.Label(label="")
        chip.get_style_context().add_class("chip")
        chip.set_valign(Gtk.Align.CENTER)
        hb.pack_end(chip, False, False, 0)
        header_btn.add(hb)
        header_btn.connect("clicked", lambda *_: self._select_key(logical))
        card.pack_start(header_btn, False, False, 0)
        self.key_card_chips[logical] = chip

        if logical == "voice":
            desc = Gtk.Label()
            desc.set_markup(
                "<span foreground='#8b919a'>按住说话，松手即上屏（内置语音转写）。"
                "语音键生命周期固定，不参与普通按键动作映射。</span>")
            desc.set_line_wrap(True)
            desc.set_max_width_chars(36)
            desc.set_xalign(0.0)
            card.pack_start(desc, False, False, 0)
            return card

        cells = Gtk.Box(spacing=6, homogeneous=True)
        for gesture in EDITABLE_GESTURES:
            btn = Gtk.Button()
            btn.get_style_context().add_class("gesture-cell")
            btn.set_relief(Gtk.ReliefStyle.NONE)
            bv = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            gl = Gtk.Label(label=GESTURE_LABELS[gesture])
            gl.get_style_context().add_class("gesture-label")
            al = Gtk.Label(label="无动作")
            al.get_style_context().add_class("gesture-action-none")
            al.set_ellipsize(Pango.EllipsizeMode.END)
            al.set_max_width_chars(13)
            bv.pack_start(gl, False, False, 0)
            bv.pack_start(al, False, False, 0)
            btn.add(bv)
            btn.connect("clicked", self._on_cell_clicked, logical, gesture)
            cells.pack_start(btn, True, True, 0)
            self.key_cell_labels[(logical, gesture)] = al
        card.pack_start(cells, False, False, 0)
        return card

    def _refresh_profile_pills(self) -> None:
        _clear_box(self.pills_box)
        for name in self.store.profiles:
            btn = Gtk.Button(label=name)
            btn.get_style_context().add_class("pill")
            if name == self.current_profile:
                btn.get_style_context().add_class("active")
            btn.connect("clicked", self._on_pill_clicked, name)
            self.pills_box.pack_start(btn, False, False, 0)
        self.pills_box.show_all()

    def _on_pill_clicked(self, _btn, name: str) -> None:
        self.current_profile = name
        self._refresh_profile_pills()
        self._refresh_keys_page()

    def _refresh_keys_page(self) -> None:
        if self.current_profile not in self.store.profiles:
            self.current_profile = "default"
        self._refresh_profile_pills()
        profile = self.store.profiles[self.current_profile]
        for logical in KEY_LABELS:
            chip = self.key_card_chips.get(logical)
            if chip is not None:
                if logical == "voice":
                    chip.set_text("语音触发键")
                elif logical in GLOBAL_KEYS:
                    chip.set_text("全局按键 · 按住时")
                else:
                    has_rep = profile.has_gesture(logical, "long_repeat")
                    chip.set_text("按住时 重复单击动作" if has_rep else "按住时")
        for (logical, gesture), lbl in self.key_cell_labels.items():
            act = self._current_action(logical, gesture)
            self._set_action_label(lbl, act)
        self._select_key(self.selected_key)

    @staticmethod
    def _set_action_label(lbl: Gtk.Label, act: Action | None) -> None:
        ctx = lbl.get_style_context()
        ctx.remove_class("gesture-action")
        ctx.remove_class("gesture-action-none")
        if act is not None and act.kind != "disabled":
            text = act.display()
            # 动作名过长时缩小字号保证单行完整显示 (如「切换下一个 AI 工具」)
            if len(text) > 10:
                size = "7200"
            elif len(text) > 8:
                size = "8000"
            else:
                size = ""
            if size:
                lbl.set_markup(f"<span size='{size}'>{GLib.markup_escape_text(text)}</span>")
            else:
                lbl.set_text(text)
            ctx.add_class("gesture-action")
        else:
            lbl.set_text("无动作")
            ctx.add_class("gesture-action-none")

    def _current_action(self, logical: str, gesture: str) -> Action | None:
        if logical in GLOBAL_KEYS:
            return self.store.global_keys.get(logical, {}).get(gesture)
        profile = self.store.profiles.get(self.current_profile)
        if profile is None:
            return None
        return profile.action(logical, gesture)

    def _select_key(self, logical: str) -> None:
        if logical not in self.key_cards:
            return
        self.selected_key = logical
        for key, card in self.key_cards.items():
            ctx = card.get_style_context()
            if key == logical:
                ctx.add_class("selected")
            else:
                ctx.remove_class("selected")
        if hasattr(self, "remote_canvas"):
            self.remote_canvas.selected = logical
            self.remote_canvas.queue_draw()
        if hasattr(self, "keys_base"):
            self.keys_base.queue_draw()

    def _on_cell_clicked(self, _btn, logical: str, gesture: str) -> None:
        if logical == "voice":
            return
        self._select_key(logical)
        current = self._current_action(logical, gesture)
        dialog = ActionDialog(self.win, current, store=self.store)
        if dialog.run() == Gtk.ResponseType.OK:
            result = dialog.result
            if logical in GLOBAL_KEYS:
                self.store.global_keys.setdefault(logical, {})[gesture] = result
            else:
                self.store.profiles[self.current_profile].set(logical, gesture, result)
                # 编辑 default 方案时: 其他 App 方案里同一按键手势绑定着别的动作,
                # 会覆盖 default — 询问是否一并覆盖, 避免「设置了却不生效」。
                if (self.current_profile == "default" and result.kind != "disabled"
                        and gesture != "long_repeat"):
                    overrides = [
                        (name, prof.action(logical, gesture).display())
                        for name, prof in self.store.profiles.items()
                        if name != "default" and prof.has_gesture(logical, gesture)
                    ]
                    if overrides:
                        self.store.save()
                        self._refresh_keys_page()
                        self._ask_apply_to_all(logical, gesture, result, overrides)
                        return
            self.store.save()
            self._refresh_keys_page()
        dialog.destroy()

    def _ask_apply_to_all(self, logical: str, gesture: str, result: Action,
                          overrides: list[tuple[str, str]]) -> None:
        """default 方案改动被其他方案覆盖时的提示: 选择仅默认方案或全部覆盖。"""
        shown = "、".join(f"{n}（{d}）" for n, d in overrides[:3])
        if len(overrides) > 3:
            shown += f" 等 {len(overrides)} 个方案"
        ask = Gtk.Dialog(title="其他方案覆盖了此按键", transient_for=self.win, modal=True)
        ask.add_buttons("仅默认方案", Gtk.ResponseType.CANCEL,
                        "全部覆盖", Gtk.ResponseType.OK)
        ask.set_default_size(480, 170)
        box = ask.get_content_area()
        box.set_spacing(8)
        box.set_margin_top(14)
        box.set_margin_start(14)
        box.set_margin_end(14)
        lbl = Gtk.Label()
        lbl.set_markup(
            f"<span foreground='#ecedef'>你现在编辑的是 <b>default</b> 方案；而"
            f"「{KEY_LABELS.get(logical, logical)} · {GESTURE_LABELS.get(gesture, gesture)}」"
            f"在其他方案里绑定了别的动作：{GLib.markup_escape_text(shown)}。\n"
            f"在这些 App 里按键时会执行它们自己的动作，而不是"
            f"「{GLib.markup_escape_text(result.display())}」。</span>\n"
            "<span foreground='#8b919a'>选择「全部覆盖」让所有方案都改成"
            f"「{GLib.markup_escape_text(result.display())}」。</span>")
        lbl.set_xalign(0.0)
        lbl.set_line_wrap(True)
        box.pack_start(lbl, True, True, 0)
        ask.show_all()
        if ask.run() == Gtk.ResponseType.OK:
            for name, _d in overrides:
                prof = self.store.profiles.get(name)
                if prof is not None:
                    prof.set(logical, gesture, result)
            self.store.save()
            self._refresh_keys_page()
        ask.destroy()

    def _on_custom_toggle(self, _switch, state: bool) -> bool:
        self.store.custom_mapping_enabled = bool(state)
        self.store.save()
        return False

    def _on_new_profile_from_keys(self, _btn) -> None:
        self._create_profile_dialog()
        self._refresh_keys_page()

    def _create_profile_dialog(self) -> None:
        dialog = Gtk.Dialog(title="新建键位方案", transient_for=self.win, modal=True)
        dialog.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                           Gtk.STOCK_OK, Gtk.ResponseType.OK)
        dialog.set_default_size(420, 150)
        box = dialog.get_content_area()
        box.set_spacing(8)
        box.set_margin_top(12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        name_entry = Gtk.Entry()
        name_entry.set_placeholder_text("方案名 (如 myapp)")
        wm_entry = Gtk.Entry()
        wm_entry.set_placeholder_text("窗口匹配 WM_CLASS (逗号分隔, 如 code,cursor)")
        box.add(name_entry)
        box.add(wm_entry)
        box.show_all()
        if dialog.run() == Gtk.ResponseType.OK:
            name = name_entry.get_text().strip()
            wm = [w.strip().lower() for w in wm_entry.get_text().split(",") if w.strip()]
            if name and name not in self.store.profiles:
                self.store.add_profile(name, wm)
                self.store.save()
                self.current_profile = name
        dialog.destroy()

    def _draw_connector_lines(self, widget, cr):
        if not hasattr(self, "remote_canvas") or not self.key_cards:
            return False
        if not self.remote_canvas.anchors:
            return False
        if not widget.get_realized():
            return False
        off = _translate(self.remote_canvas, widget)
        if off is None:
            return False
        ox, oy = off
        for key, (ax, ay, rx, ry) in self.remote_canvas.anchors.items():
            card = self.key_cards.get(key)
            if card is None:
                continue
            coff = _translate(card, widget)
            if coff is None:
                continue
            cx, cy = coff
            cw = card.get_allocated_width()
            ch = card.get_allocated_height()
            if cw <= 1 or ch <= 1:
                continue
            sx, sy = ox + ax, oy + ay
            if cx + cw <= ox:       # 卡片在左侧列
                tx, ty = cx + cw, cy + ch / 2.0
            elif cx > ox:           # 卡片在右侧列
                tx, ty = cx, cy + ch / 2.0
            else:
                continue
            selected = (key == self.selected_key)
            if selected:
                cr.set_source_rgba(0.31, 0.62, 1.0, 0.95)
                cr.set_line_width(2.2)
            else:
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.20)
                cr.set_line_width(1.2)
            dx = tx - sx
            cr.move_to(sx, sy)
            cr.curve_to(sx + dx * 0.45, sy, tx - dx * 0.45, ty, tx, ty)
            cr.stroke()
            cr.arc(sx, sy, 3.2 if selected else 2.0, 0, 2 * math.pi)
            cr.fill()
            # 小箭头指向卡片
            if selected:
                cr.set_source_rgba(0.31, 0.62, 1.0, 0.95)
                cr.move_to(tx, ty)
                cr.line_to(tx - 6 if dx > 0 else tx + 6, ty - 4)
                cr.line_to(tx - 6 if dx > 0 else tx + 6, ty + 4)
                cr.close_path()
                cr.fill()
        return False

    def _lines_tick(self) -> bool:
        try:
            if self.stack.get_visible_child_name() == "keys" and self.win.get_mapped():
                self.keys_base.queue_draw()
        except Exception:  # noqa: BLE001
            pass
        return True

    # ── 页 2: 聚焦与翻页 (按 App: 输入框聚焦 + 翻页滚动) ──────────────────
    def _build_scroll_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(14)
        page.set_margin_start(18)
        page.set_margin_end(18)
        page.pack_start(_heading(
            "聚焦与翻页",
            "按 App 单独设置输入框聚焦与翻页滚动；只要该 App 在前台就能用，不会改变按键绑定。"),
            False, False, 0)

        self.fs_msg_lbl = Gtk.Label(label="")
        self.fs_msg_lbl.set_xalign(0.0)
        self.fs_msg_lbl.get_style_context().add_class("hint")
        page.pack_start(self.fs_msg_lbl, False, False, 0)

        body = Gtk.Box(spacing=14)
        body.set_vexpand(True)

        # 左列: 已添加的 App
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        left.set_size_request(320, -1)
        lt = Gtk.Label(label="已添加的 App")
        lt.get_style_context().add_class("card-title")
        lt.set_xalign(0.0)
        left.pack_start(lt, False, False, 0)
        self.fs_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        left.pack_start(_scrolled(self.fs_list_box), True, True, 0)
        btn_add = Gtk.Button(label="＋ 添加 App")
        btn_add.connect("clicked", self._on_fs_add_app)
        left.pack_start(btn_add, False, False, 0)
        self.fs_left_col = left
        body.pack_start(left, False, False, 0)

        # 右列: 选中 App 详情
        self.fs_detail_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        body.pack_start(_scrolled(self.fs_detail_box), True, True, 0)
        page.pack_start(body, True, True, 0)
        self._refresh_scroll_page()
        return page

    def _refresh_scroll_page(self) -> None:
        if not hasattr(self, "fs_list_box"):
            return
        self.fs_store.load()
        if self.fs_selected and self.fs_selected not in self.fs_store.apps:
            self.fs_selected = ""
        if not self.fs_selected and self.fs_store.apps:
            self.fs_selected = next(iter(self.fs_store.apps))
        if hasattr(self, "fs_msg_lbl"):
            self.fs_msg_lbl.set_text(self._fs_msg)

        if hasattr(self, "fs_left_col"):
            self.fs_left_col.set_visible(bool(self.fs_store.apps))
        _clear_box(self.fs_list_box)
        if not self.fs_store.apps:
            hint = Gtk.Label(
                label="还没有添加任何 App。添加后可以为它单独设置输入框聚焦和翻页滚动；"
                      "这两项只要该 App 在前台就能用。")
            hint.get_style_context().add_class("hint")
            hint.set_xalign(0.0)
            hint.set_line_wrap(True)
            self.fs_list_box.pack_start(hint, False, False, 0)
        for cls, prof in self.fs_store.apps.items():
            btn = Gtk.Button()
            btn.get_style_context().add_class("fs-app-row")
            if cls == self.fs_selected:
                btn.get_style_context().add_class("selected")
            btn.set_relief(Gtk.ReliefStyle.NONE)
            hb = Gtk.Box(spacing=8)
            hb.pack_start(self._fs_icon_widget(cls), False, False, 0)
            bv = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            nm = Gtk.Label()
            nm.set_markup(f"<b>{GLib.markup_escape_text(prof.name or cls)}</b>")
            nm.set_xalign(0.0)
            sub = Gtk.Label(label=prof.status_line())
            sub.get_style_context().add_class("hint")
            sub.set_xalign(0.0)
            sub.set_line_wrap(True)
            bv.pack_start(nm, False, False, 0)
            bv.pack_start(sub, False, False, 0)
            hb.pack_start(bv, True, True, 0)
            btn.add(hb)
            btn.connect("clicked", self._on_fs_select, cls)
            self.fs_list_box.pack_start(btn, False, False, 0)
        self.fs_list_box.show_all()
        self._rebuild_fs_detail()

    def _on_fs_select(self, _btn, cls: str) -> None:
        self.fs_selected = cls
        self._fs_msg = ""
        self._refresh_scroll_page()

    def _fs_icon_widget(self, cls: str) -> Gtk.Widget:
        """App 列表行的小图标 (复用浮层的图标解析, 无图标时显示首字母)。"""
        area = Gtk.DrawingArea()
        area.set_size_request(24, 24)

        def on_draw(widget, cr):
            try:
                from .overlay import _draw_surface, _fallback_icon_surface
                surf = _fallback_icon_surface(cls)
                if surf is not None:
                    _draw_surface(cr, surf, 0, 0, 22)
                    return False
            except Exception:  # noqa: BLE001
                pass
            cr.new_sub_path()
            cr.arc(12, 12, 11, 0, 2 * 3.1415926)
            cr.set_source_rgb(0.26, 0.29, 0.35)
            cr.fill()
            cr.set_source_rgb(0.93, 0.94, 0.95)
            cr.select_font_face("Sans")
            cr.set_font_size(12)
            ch = (cls or "?")[:1].upper()
            ext = cr.text_extents(ch)
            cr.move_to(12 - ext.width / 2.0, 12 + ext.height / 2.0 - 1)
            cr.show_text(ch)
            return False

        area.connect("draw", on_draw)
        return area

    def _rebuild_fs_detail(self) -> None:
        _clear_box(self.fs_detail_box)
        prof = self.fs_store.apps.get(self.fs_selected) if self.fs_selected else None
        if prof is None:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
            box.set_valign(Gtk.Align.CENTER)
            box.set_halign(Gtk.Align.CENTER)
            box.set_vexpand(True)
            t = Gtk.Label()
            t.set_markup("<span foreground='#b7bdc6'>按 App 单独设置输入框聚焦与翻页滚动，App 在前台即可用。</span>")
            t.set_line_wrap(True)
            b_add = Gtk.Button(label="＋ 添加 App")
            b_add.get_style_context().add_class("accent")
            b_add.set_halign(Gtk.Align.CENTER)
            b_add.connect("clicked", self._on_fs_add_app)
            box.pack_start(t, False, False, 0)
            box.pack_start(b_add, False, False, 0)
            self.fs_detail_box.pack_start(box, True, True, 0)
            self.fs_detail_box.show_all()
            return

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card.get_style_context().add_class("card")
        head = Gtk.Box(spacing=8)
        head.pack_start(self._fs_icon_widget(prof.cls), False, False, 0)
        title = Gtk.Label()
        title.set_markup(
            f"{GLib.markup_escape_text(prof.name or prof.cls)}  "
            f"<span foreground='#7b818a'>{GLib.markup_escape_text(prof.cls)}</span>")
        title.get_style_context().add_class("card-title")
        title.set_xalign(0.0)
        head.pack_start(title, False, False, 0)
        head.pack_start(Gtk.Box(), True, True, 0)
        status = Gtk.Label(label=prof.status_line())
        status.get_style_context().add_class("hint")
        head.pack_end(status, False, False, 0)
        card.pack_start(head, False, False, 0)

        # ── 聚焦方式 (主选项只出现「只打开 App」「打开后自动聚焦」) ────
        sec1 = Gtk.Label()
        sec1.set_markup("<b>聚焦方式</b>")
        sec1.set_xalign(0.0)
        card.pack_start(sec1, False, False, 2)
        opt_row = Gtk.Box(spacing=8)
        for mode, label in (("open_only", "只打开 App"), ("click", "打开后自动聚焦")):
            b = Gtk.Button(label=label)
            b.get_style_context().add_class("pill")
            if prof.focus_mode == mode:
                b.get_style_context().add_class("active")
            b.connect("clicked", self._on_fs_focus_mode, prof.cls, mode)
            opt_row.pack_start(b, False, False, 0)
        card.pack_start(opt_row, False, False, 0)

        if prof.focus_mode == "click":
            if prof.focus_point:
                txt = "聚焦已记录的输入框 (%.0f%%, %.0f%%)" % (
                    prof.focus_point[0] * 100, prof.focus_point[1] * 100)
            else:
                txt = "还没有记录输入框 — 学习只需要把鼠标移到目标 App 的输入框上（无需点击），倒计时结束后自动记录"
            st = Gtk.Label(label=txt)
            st.get_style_context().add_class("hint")
            st.set_xalign(0.0)
            st.set_line_wrap(True)
            card.pack_start(st, False, False, 0)
            brow = Gtk.Box(spacing=8)
            b_learn = Gtk.Button(label="学习输入框位置" if not prof.focus_point else "重新学习输入框位置")
            b_learn.get_style_context().add_class("accent")
            b_learn.connect("clicked", self._on_fs_learn_focus, prof.cls)
            brow.pack_start(b_learn, False, False, 0)
            b_test = Gtk.Button(label="测试聚焦")
            b_test.connect("clicked", self._on_fs_test_focus, prof.cls)
            brow.pack_start(b_test, False, False, 0)
            card.pack_start(brow, False, False, 0)
            hint = Gtk.Label()
            hint.set_markup(
                "<span foreground='#7b818a'>学习：切换到目标 App，把鼠标移到它的输入框上（无需点击），"
                "5 秒倒计时结束后自动记录该位置。执行「聚焦输入框」时会在该位置点击以聚焦输入框，"
                "不读取输入内容；窗口移动/缩放后按相对位置换算。</span>")
            hint.set_xalign(0.0)
            hint.set_line_wrap(True)
            card.pack_start(hint, False, False, 0)
        elif prof.focus_mode == "shortcut":
            stxt = ("聚焦快捷键：" + prof.focus_shortcut) if prof.focus_shortcut else "聚焦快捷键：尚未录入"
            st = Gtk.Label(label="当前使用 App 快捷键聚焦 · " + stxt)
            st.get_style_context().add_class("hint")
            st.set_xalign(0.0)
            card.pack_start(st, False, False, 0)
            brow = Gtk.Box(spacing=8)
            b_rec = Gtk.Button(label="录入聚焦快捷键" if not prof.focus_shortcut else "重新录入聚焦快捷键")
            b_rec.get_style_context().add_class("accent")
            b_rec.connect("clicked", self._on_fs_record_shortcut, prof.cls)
            brow.pack_start(b_rec, False, False, 0)
            b_test = Gtk.Button(label="测试聚焦")
            b_test.connect("clicked", self._on_fs_test_focus, prof.cls)
            brow.pack_start(b_test, False, False, 0)
            b_back = Gtk.Button(label="改回打开后自动聚焦")
            b_back.connect("clicked", self._on_fs_focus_mode, prof.cls, "click")
            brow.pack_start(b_back, False, False, 0)
            card.pack_start(brow, False, False, 0)
            hint = Gtk.Label()
            hint.set_markup(
                "<span foreground='#7b818a'>执行「聚焦输入框」时会先激活该 App 再发送这个快捷键。</span>")
            hint.set_xalign(0.0)
            hint.set_line_wrap(True)
            card.pack_start(hint, False, False, 0)
        else:
            hint = Gtk.Label()
            hint.set_markup("<span foreground='#7b818a'>只打开 App：不自动聚焦输入框。</span>")
            hint.set_xalign(0.0)
            hint.set_line_wrap(True)
            card.pack_start(hint, False, False, 0)

        if prof.focus_mode != "shortcut":
            fb = Gtk.Box(spacing=8)
            fbl = Gtk.Label(label="这个 App 有自带的聚焦快捷键？也可以用它代替学习。")
            fbl.get_style_context().add_class("hint")
            fb.pack_start(fbl, False, False, 0)
            b_fb = Gtk.Button(label="改用 App 快捷键聚焦")
            b_fb.connect("clicked", self._on_fs_focus_mode, prof.cls, "shortcut")
            fb.pack_start(b_fb, False, False, 0)
            card.pack_start(fb, False, False, 2)

        sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        card.pack_start(sep, False, False, 4)

        # ── 翻页滚动 ──────────────────────────────────────────────────
        sec2 = Gtk.Label()
        sec2.set_markup("<b>翻页滚动</b>")
        sec2.set_xalign(0.0)
        card.pack_start(sec2, False, False, 2)
        srow = Gtk.Box(spacing=8)
        for mode, label in SCROLL_MODE_LABELS.items():
            b = Gtk.Button(label=label)
            b.get_style_context().add_class("pill")
            if prof.scroll_mode == mode:
                b.get_style_context().add_class("active")
            b.connect("clicked", self._on_fs_scroll_mode, prof.cls, mode)
            srow.pack_start(b, False, False, 0)
        card.pack_start(srow, False, False, 0)
        if prof.scroll_point:
            stxt = "滚动区域：已学习 (%.0f%%, %.0f%%) · App 在前台即可使用" % (
                prof.scroll_point[0] * 100, prof.scroll_point[1] * 100)
        else:
            stxt = "滚动区域：内置预设（窗口中心）· App 在前台即可使用"
        sl = Gtk.Label(label=stxt)
        sl.get_style_context().add_class("hint")
        sl.set_xalign(0.0)
        sl.set_line_wrap(True)
        card.pack_start(sl, False, False, 0)
        srow2 = Gtk.Box(spacing=8)
        b_learn_s = Gtk.Button(label="学习滚动区域")
        b_learn_s.get_style_context().add_class("accent")
        b_learn_s.connect("clicked", self._on_fs_learn_scroll, prof.cls)
        srow2.pack_start(b_learn_s, False, False, 0)
        b_up = Gtk.Button(label="测试向上翻页")
        b_up.connect("clicked", self._on_fs_test_scroll, prof.cls, "up")
        srow2.pack_start(b_up, False, False, 0)
        b_down = Gtk.Button(label="测试向下翻页")
        b_down.connect("clicked", self._on_fs_test_scroll, prof.cls, "down")
        srow2.pack_start(b_down, False, False, 0)
        b_reset_s = Gtk.Button(label="恢复预置")
        b_reset_s.set_sensitive(bool(prof.scroll_point))
        b_reset_s.connect("clicked", self._on_fs_reset_scroll, prof.cls)
        srow2.pack_start(b_reset_s, False, False, 0)
        card.pack_start(srow2, False, False, 0)
        shint = Gtk.Label()
        shint.set_markup(
            "<span foreground='#7b818a'>翻页动作（向上/向下翻页 0.9 屏、向上/向下翻半页 0.5 屏、"
            "向上/向下滚动 3 行、跳到顶部/底部）按当前前台 App 的滚动区域执行：滚轮路径不移动键盘焦点，"
            "完成后恢复指针；按住可连发（滚动/整页/半页），跳到顶部/底部不连发。"
            "学习滚动区域：把鼠标移到该 App 的内容区，倒计时结束自动记录。</span>")
        shint.set_xalign(0.0)
        shint.set_line_wrap(True)
        card.pack_start(shint, False, False, 0)

        sep2 = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        card.pack_start(sep2, False, False, 4)

        # ── 哪些按键会打开它 (只读, 点击跳到按键页定位) ──────────────
        bindings = self._find_app_bindings(prof.cls)
        sec3 = Gtk.Label()
        sec3.set_markup("<b>哪些按键会打开它</b>")
        sec3.set_xalign(0.0)
        card.pack_start(sec3, False, False, 2)
        if bindings:
            for b in bindings:
                rb = Gtk.Button()
                rb.get_style_context().add_class("fs-binding-row")
                rb.set_relief(Gtk.ReliefStyle.NONE)
                lbl = Gtk.Label(label="• " + b["text"])
                lbl.set_xalign(0.0)
                rb.add(lbl)
                rb.connect("clicked", self._on_fs_jump_binding, b["profile"], b["logical"])
                card.pack_start(rb, False, False, 0)
        else:
            bl = Gtk.Label(
                label="还没有按键会打开这个 App，可在按键映射页的「切换 / 打开应用窗口」里选择它。")
            bl.get_style_context().add_class("hint")
            bl.set_xalign(0.0)
            bl.set_line_wrap(True)
            card.pack_start(bl, False, False, 0)
        brow = Gtk.Box(spacing=8)
        b_keys = Gtk.Button(label="去按键页")
        b_keys.connect("clicked", lambda _b: self._switch_page("keys"))
        brow.pack_start(b_keys, False, False, 0)
        b_del = Gtk.Button(label="删除这个 App 的设置")
        b_del.get_style_context().add_class("danger")
        if bindings:
            b_del.set_sensitive(False)
            b_del.set_tooltip_text(f"还有 {len(bindings)} 处绑定在使用它，先解绑才能删除设置。")
        else:
            b_del.connect("clicked", self._on_fs_delete, prof.cls)
        brow.pack_start(b_del, False, False, 0)
        if bindings:
            blk = Gtk.Label(label=f"还有 {len(bindings)} 处绑定在使用它，先解绑才能删除设置。")
            blk.get_style_context().add_class("hint")
            blk.set_xalign(0.0)
            brow.pack_start(blk, False, False, 0)
        card.pack_start(brow, False, False, 0)

        self.fs_detail_box.pack_start(card, False, False, 0)
        self.fs_detail_box.show_all()

    def _find_app_bindings(self, cls: str) -> list[dict]:
        target = cls.strip().lower()
        out: list[dict] = []

        def matches(act: Action | None) -> bool:
            return (act is not None and act.kind == "app"
                    and str(act.value or "").strip().lower() == target)

        for logical, gestures in self.store.global_keys.items():
            for gesture, act in gestures.items():
                if matches(act) and gesture in ("single", "double", "long"):
                    out.append({
                        "text": f"全局按键 · {KEY_LABELS.get(logical, logical)} · {GESTURE_LABELS.get(gesture, gesture)} → 打开应用",
                        "profile": None, "logical": logical,
                    })
        for pname, profile in self.store.profiles.items():
            for logical, gestures in profile.keys.items():
                if logical in GLOBAL_KEYS:
                    continue
                for gesture, act in gestures.items():
                    if gesture not in ("single", "double", "long"):
                        continue
                    if matches(act):
                        out.append({
                            "text": f"方案 {pname} · {KEY_LABELS.get(logical, logical)} · {GESTURE_LABELS.get(gesture, gesture)} → 打开应用",
                            "profile": pname, "logical": logical,
                        })
        return out

    def _on_fs_jump_binding(self, _btn, profile: str | None, logical: str) -> None:
        if profile and profile in self.store.profiles:
            self.current_profile = profile
        self._switch_page("keys")
        self._select_key(logical)

    def _on_fs_focus_mode(self, _btn, cls: str, mode: str) -> None:
        prof = self.fs_store.apps.get(cls)
        if prof is None:
            return
        prof.focus_mode = mode
        self.fs_store.save()
        self._fs_msg = ""
        self._refresh_scroll_page()

    def _on_fs_scroll_mode(self, _btn, cls: str, mode: str) -> None:
        prof = self.fs_store.apps.get(cls)
        if prof is None:
            return
        prof.scroll_mode = mode
        self.fs_store.save()
        self._refresh_scroll_page()

    def _on_fs_reset_scroll(self, _btn, cls: str) -> None:
        prof = self.fs_store.apps.get(cls)
        if prof is None:
            return
        prof.scroll_point = None
        self.fs_store.save()
        self._fs_msg = "已恢复内置预设（窗口中心）"
        self._refresh_scroll_page()

    def _on_fs_add_app(self, _btn) -> None:
        from ..mapping.engine import APP_LABELS, _SWITCHER_EXCLUDED
        windows = x11_injector.list_running_windows(include_icons=False)
        seen: set[str] = set()
        options: list[tuple[str, str]] = []
        for w in windows:
            cls = str(w.get("cls", ""))
            if not cls or cls in seen or cls in _SWITCHER_EXCLUDED:
                continue
            if (cls.startswith("sogoupinyin") or cls.startswith("ibus")
                    or cls.startswith("gsd-") or cls.startswith("xdg-desktop-portal")
                    or cls.startswith("webkit")):
                continue
            seen.add(cls)
            options.append((cls, APP_LABELS.get(cls, cls)))
        options.sort(key=lambda x: x[1].lower())

        dialog = Gtk.Dialog(title="添加 App", transient_for=self.win, modal=True)
        dialog.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                           Gtk.STOCK_OK, Gtk.ResponseType.OK)
        dialog.set_default_size(460, 220)
        box = dialog.get_content_area()
        box.set_spacing(8)
        box.set_margin_top(12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.pack_start(Gtk.Label(label="选择正在运行的应用："), False, False, 0)
        combo = Gtk.ComboBoxText()
        for cls, label in options:
            combo.append(cls, f"{label}  ({cls})")
        if options:
            combo.set_active(0)
        box.pack_start(combo, False, False, 0)
        box.pack_start(Gtk.Label(label="或手动输入窗口类名 (WM_CLASS)："), False, False, 6)
        entry = Gtk.Entry()
        entry.set_placeholder_text("如 zcode / code / google-chrome")
        box.pack_start(entry, False, False, 0)
        box.show_all()
        if dialog.run() == Gtk.ResponseType.OK:
            cls = entry.get_text().strip().lower() or (combo.get_active_id() or "")
            if cls:
                friendly = APP_LABELS.get(cls, cls)
                # 从运行窗口选项中查名称
                for c, label in options:
                    if c == cls:
                        friendly = label
                        break
                existed = cls in self.fs_store.apps
                prof = self.fs_store.add(cls, name=friendly)
                if not prof.name or prof.name == cls:
                    prof.name = friendly
                self.fs_store.save()
                self.fs_selected = cls
                self._fs_msg = (f"「{prof.name}」已存在，已选中" if existed
                                else f"已添加「{prof.name}」")
                self._refresh_scroll_page()
        dialog.destroy()

    def _on_fs_delete(self, _btn, cls: str) -> None:
        prof = self.fs_store.apps.get(cls)
        if prof is None:
            return
        if self._find_app_bindings(cls):
            self._fs_msg = "还有按键绑定在使用它，先解绑才能删除设置。"
            self._refresh_scroll_page()
            return
        dialog = Gtk.MessageDialog(
            transient_for=self.win, modal=True, message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.YES_NO,
            text=f"删除「{prof.name or cls}」的设置？")
        dialog.format_secondary_text("只会删除 SayAll-Linux 里针对这个 App 的设置（输入框学习记录、聚焦快捷键、滚动区域），不会卸载或改动 App 本身。")
        if dialog.run() == Gtk.ResponseType.YES:
            self.fs_store.remove(cls)
            self.fs_store.save()
            self.fs_selected = ""
            self._fs_msg = "已删除设置"
            self._refresh_scroll_page()
        dialog.destroy()

    # ── 学习输入框位置 / 滚动区域 (5 秒倒计时后读取鼠标下窗口) ──────────
    def _on_fs_learn_focus(self, _btn, cls: str) -> None:
        self._start_fs_capture(cls, "focus")

    def _on_fs_learn_scroll(self, _btn, cls: str) -> None:
        self._start_fs_capture(cls, "scroll")

    def _start_fs_capture(self, cls: str, kind: str) -> None:
        prof = self.fs_store.apps.get(cls)
        if prof is None:
            return
        app_name = prof.name or cls
        what = "输入框" if kind == "focus" else "滚动区域（内容区）"
        win = Gtk.Window(title="学习" + what)
        win.set_transient_for(self.win)
        win.set_modal(False)
        win.set_keep_above(True)
        win.set_decorated(False)
        win.set_default_size(480, 96)
        win.set_accept_focus(False)
        win.set_position(Gtk.WindowPosition.CENTER)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_top(14)
        box.set_margin_bottom(14)
        box.set_margin_start(16)
        box.set_margin_end(16)
        l1 = Gtk.Label()
        l1.set_markup(f"<b>学习「{GLib.markup_escape_text(app_name)}」的{what}</b>")
        l2 = Gtk.Label()
        l2.set_line_wrap(True)
        l2.set_justify(Gtk.Justification.CENTER)
        box.pack_start(l1, False, False, 0)
        box.pack_start(l2, False, False, 0)
        win.add(box)
        win.get_style_context().add_class("fs-capture")
        win.show_all()

        state = {"remain": 5}

        def set_text() -> None:
            l2.set_text(
                f"请切换到「{app_name}」，把鼠标移到它的{what}上（无需点击），"
                f"{state['remain']} 秒后自动记录")

        set_text()

        def tick() -> bool:
            if not win.get_visible():
                return False
            state["remain"] -= 1
            if state["remain"] <= 0:
                win.destroy()
                self._finish_fs_capture(cls, kind, prof)
                return False
            set_text()
            return True

        GLib.timeout_add(1000, tick)

    def _finish_fs_capture(self, cls: str, kind: str, prof) -> None:
        info = x11_injector.window_at_pointer()
        if info is None:
            self._fs_msg = "未检测到鼠标下方的应用窗口，请重试。"
        else:
            got = str(info.get("cls", ""))
            if got != cls and cls not in got and got not in cls:
                self._fs_msg = f"检测到的是「{got}」，不是「{prof.name or cls}」；请切换到目标 App 后重试。"
            else:
                pt = [float(info["rx"]), float(info["ry"])]
                if kind == "focus":
                    prof.focus_point = pt
                    prof.focus_mode = "click"
                    self._fs_msg = "输入框位置已记录，可以直接测试聚焦。"
                else:
                    prof.scroll_point = pt
                    self._fs_msg = "滚动区域已记录，可以直接测试翻页。"
                self.fs_store.save()
        self._refresh_scroll_page()

    def _on_fs_record_shortcut(self, _btn, cls: str) -> None:
        prof = self.fs_store.apps.get(cls)
        if prof is None:
            return
        recorder = Gtk.Dialog(title=f"设置 {prof.name or cls} 的聚焦快捷键",
                              transient_for=self.win, modal=True)
        recorder.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL)
        recorder.set_default_size(360, 110)
        lbl = Gtk.Label(label="按下该 App 用于聚焦输入框的快捷键（按下即捕获）")
        recorder.get_content_area().add(lbl)
        recorder.show_all()
        captured: list[str] = []
        mods_only = {"Control_L", "Control_R", "Shift_L", "Shift_R",
                     "Alt_L", "Alt_R", "Super_L", "Super_R", "Meta_L", "Meta_R"}

        def on_key(_widget, event):
            if event.type == Gdk.EventType.KEY_RELEASE:
                return False
            parts = []
            if event.state & Gdk.ModifierType.CONTROL_MASK:
                parts.append("ctrl")
            if event.state & Gdk.ModifierType.SHIFT_MASK:
                parts.append("shift")
            if event.state & Gdk.ModifierType.MOD1_MASK:
                parts.append("alt")
            if event.state & Gdk.ModifierType.SUPER_MASK:
                parts.append("super")
            keyname = Gdk.keyval_name(event.keyval)
            if keyname and keyname not in mods_only:
                if len(keyname) == 1:
                    keyname = keyname.lower()
                parts.append(keyname)
                captured.append("+".join(parts))
                recorder.response(Gtk.ResponseType.CANCEL)
                return True
            return False

        recorder.connect("key-press-event", on_key)
        recorder.run()
        recorder.destroy()
        if captured:
            prof.focus_shortcut = captured[-1]
            prof.focus_mode = "shortcut"
            self.fs_store.save()
            self._fs_msg = f"聚焦快捷键已录入: {prof.focus_shortcut}"
            self._refresh_scroll_page()

    def _on_fs_test_scroll(self, _btn, cls: str, direction: str) -> None:
        prof = self.fs_store.apps.get(cls)
        if prof is None:
            return
        ok = x11_injector.activate_window_by_class(cls)
        if not ok:
            self._fs_msg = f"未找到运行中的「{prof.name or cls}」窗口。"
            self._refresh_scroll_page()
            return
        import threading
        import time as _time
        rx, ry = (float(prof.scroll_point[0]), float(prof.scroll_point[1])) if prof.scroll_point else (0.5, 0.5)
        mode = prof.scroll_mode

        def _later() -> None:
            _time.sleep(0.5)
            if mode == "keyboard":
                x11_injector.send_keys("Prior" if direction == "up" else "Next")
            else:
                info = x11_injector.active_window_info()
                h = int(info.get("h", 800)) if info else 800
                ticks = max(4, min(40, int(round(h * 0.9 / 60.0))))
                x11_injector.wheel_scroll_at(rx, ry, ticks, direction == "down")

        threading.Thread(target=_later, daemon=True).start()
        self._fs_msg = f"已切换窗口并发送测试翻页（{'向上' if direction == 'up' else '向下'}）。"
        self._refresh_scroll_page()

    def _on_fs_test_focus(self, _btn, cls: str) -> None:
        prof = self.fs_store.apps.get(cls)
        if prof is None:
            return
        ok = x11_injector.activate_window_by_class(cls)
        if not ok:
            self._fs_msg = f"未找到运行中的「{prof.name or cls}」窗口。"
            self._refresh_scroll_page()
            return
        import threading
        import time as _time

        def _later() -> None:
            _time.sleep(0.5)
            if prof.focus_mode == "shortcut" and prof.focus_shortcut:
                x11_injector.send_keys(prof.focus_shortcut)
            elif prof.focus_mode == "click" and prof.focus_point:
                x11_injector.click_window_point(
                    float(prof.focus_point[0]), float(prof.focus_point[1]))

        threading.Thread(target=_later, daemon=True).start()
        self._fs_msg = "已切换窗口并发送测试聚焦。"
        self._refresh_scroll_page()

    # ── 页 3: 组合动作 (宏) ──────────────────────────────────────────────
    def _build_macros_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(14)
        page.set_margin_start(18)
        page.set_margin_end(18)
        header = Gtk.Box(spacing=12)
        header.pack_start(_heading("组合动作", "将多个操作按顺序执行，可绑定到任意按键的单击/双击/长按"), True, True, 0)
        btn_new = Gtk.Button(label="＋ 新建组合动作")
        btn_new.set_valign(Gtk.Align.CENTER)
        btn_new.connect("clicked", self._on_new_macro)
        header.pack_end(btn_new, False, False, 0)
        page.pack_start(header, False, False, 0)
        self.macros_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.pack_start(_scrolled(self.macros_box), True, True, 0)
        return page

    def _rebuild_macros_page(self) -> None:
        _clear_box(self.macros_box)
        for idx, macro in enumerate(self.store.macros):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            card.get_style_context().add_class("card")
            row = Gtk.Box(spacing=8)
            name = Gtk.Label()
            name.set_markup(f"<b>{GLib.markup_escape_text(str(macro.get('name', '未命名')))}</b>")
            name.set_xalign(0.0)
            row.pack_start(name, True, True, 0)
            steps = macro.get("steps", [])
            chip = Gtk.Label(label=f"{len(steps)} 步")
            chip.get_style_context().add_class("chip")
            row.pack_end(chip, False, False, 0)
            btn_edit = Gtk.Button(label="编辑")
            btn_edit.connect("clicked", self._on_edit_macro, idx)
            row.pack_end(btn_edit, False, False, 0)
            btn_del = Gtk.Button(label="删除")
            btn_del.get_style_context().add_class("danger")
            btn_del.connect("clicked", self._on_delete_macro, idx)
            row.pack_end(btn_del, False, False, 0)
            card.pack_start(row, False, False, 0)
            summary = []
            for i, step in enumerate(steps, 1):
                act = Action.from_dict(step if isinstance(step, dict) else step.to_dict())
                delay = int(step.get("meta", {}).get("delay_ms", 80)) if isinstance(step, dict) else 80
                summary.append(f"{i}. {act.display()}  (+{delay}ms)")
            lbl = Gtk.Label(label=" → ".join(summary) if summary else "（空）")
            lbl.get_style_context().add_class("hint")
            lbl.set_xalign(0.0)
            lbl.set_line_wrap(True)
            card.pack_start(lbl, False, False, 0)
            self.macros_box.pack_start(card, False, False, 0)
        if not self.store.macros:
            lbl = Gtk.Label(label="还没有组合动作，点击右上角「新建组合动作」开始。")
            lbl.get_style_context().add_class("hint")
            self.macros_box.pack_start(lbl, False, False, 0)
        self.macros_box.show_all()

    def _on_new_macro(self, _btn) -> None:
        dlg = MacroDialog(self.win, {"name": "", "steps": []}, self.store)
        if dlg.run() == Gtk.ResponseType.OK and dlg.result:
            self.store.macros.append(dlg.result)
            self.store.save()
            self._rebuild_macros_page()
        dlg.destroy()

    def _on_edit_macro(self, _btn, idx: int) -> None:
        if idx >= len(self.store.macros):
            return
        dlg = MacroDialog(self.win, self.store.macros[idx], self.store)
        if dlg.run() == Gtk.ResponseType.OK and dlg.result:
            self.store.macros[idx] = dlg.result
            self.store.save()
            self._rebuild_macros_page()
        dlg.destroy()

    def _on_delete_macro(self, _btn, idx: int) -> None:
        if 0 <= idx < len(self.store.macros):
            self.store.macros.pop(idx)
            self.store.save()
            self._rebuild_macros_page()

    # ── 页 4: 键位方案 ───────────────────────────────────────────────────
    def _build_profiles_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(14)
        page.set_margin_start(18)
        page.set_margin_end(18)
        header = Gtk.Box(spacing=12)
        header.pack_start(_heading("键位方案", "为不同应用保存整套按键方案，切换窗口时自动生效（按 WM_CLASS 匹配）"), True, True, 0)
        btn_new = Gtk.Button(label="＋ 新建方案")
        btn_new.set_valign(Gtk.Align.CENTER)
        btn_new.connect("clicked", self._on_new_profile_btn)
        header.pack_end(btn_new, False, False, 0)
        btn_import = Gtk.Button(label="导入 .sayall…")
        btn_import.set_valign(Gtk.Align.CENTER)
        btn_import.set_tooltip_text("导入无线麦 SayAll 方案文件 (sayall-transfer 1.0)，自动转换为 Linux 快捷键")
        btn_import.connect("clicked", self._on_import_sayall)
        header.pack_end(btn_import, False, False, 6)
        page.pack_start(header, False, False, 0)
        self.profiles_status = Gtk.Label(label="")
        self.profiles_status.set_xalign(0.0)
        self.profiles_status.get_style_context().add_class("hint")
        page.pack_start(self.profiles_status, False, False, 0)
        self.profiles_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.pack_start(_scrolled(self.profiles_box), True, True, 0)
        return page

    def _rebuild_profiles_page(self) -> None:
        _clear_box(self.profiles_box)
        for name, prof in self.store.profiles.items():
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            card.get_style_context().add_class("card")
            row = Gtk.Box(spacing=8)
            is_default = (name == "default")
            nm = Gtk.Label()
            nm.set_markup(f"<b>{GLib.markup_escape_text(name)}</b>")
            nm.set_xalign(0.0)
            row.pack_start(nm, False, False, 0)
            if is_default:
                chip = Gtk.Label(label="默认方案")
                chip.get_style_context().add_class("chip-blue")
                row.pack_start(chip, False, False, 0)
            row.pack_start(Gtk.Box(), True, True, 0)
            btn_keys = Gtk.Button(label="编辑按键")
            btn_keys.connect("clicked", self._on_profile_edit_keys, name)
            row.pack_end(btn_keys, False, False, 0)
            btn_copy = Gtk.Button(label="复制副本")
            btn_copy.connect("clicked", self._on_profile_duplicate, name)
            row.pack_end(btn_copy, False, False, 0)
            if not is_default:
                btn_del = Gtk.Button(label="删除")
                btn_del.get_style_context().add_class("danger")
                btn_del.connect("clicked", self._on_profile_delete, name)
                row.pack_end(btn_del, False, False, 0)
            card.pack_start(row, False, False, 0)
            wm_row = Gtk.Box(spacing=8)
            wm_lbl = Gtk.Label(label="匹配窗口 (WM_CLASS):")
            wm_lbl.get_style_context().add_class("hint")
            wm_row.pack_start(wm_lbl, False, False, 0)
            wm_entry = Gtk.Entry()
            wm_entry.set_text(", ".join(prof.wm_classes))
            wm_entry.set_placeholder_text("如 code, cursor")
            wm_entry.set_hexpand(True)
            wm_row.pack_start(wm_entry, True, True, 0)
            btn_save = Gtk.Button(label="保存")
            btn_save.connect("clicked", self._on_profile_save_wm, name, wm_entry)
            wm_row.pack_start(btn_save, False, False, 0)
            card.pack_start(wm_row, False, False, 0)
            self.profiles_box.pack_start(card, False, False, 0)
        self.profiles_box.show_all()

    def _on_new_profile_btn(self, _btn) -> None:
        self._create_profile_dialog()
        self._rebuild_profiles_page()

    def _on_import_sayall(self, _btn) -> None:
        from ..mapping.sayall_import import import_sayall_file
        chooser = Gtk.FileChooserDialog(
            title="选择 .sayall 键位方案文件", transient_for=self.win,
            action=Gtk.FileChooserAction.OPEN)
        chooser.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                            Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        filt = Gtk.FileFilter()
        filt.set_name("SayAll 方案 (*.sayall)")
        filt.add_pattern("*.sayall")
        chooser.add_filter(filt)
        if chooser.run() == Gtk.ResponseType.OK:
            path = chooser.get_filename()
            chooser.destroy()
            try:
                prof, warnings = import_sayall_file(path)
            except Exception as exc:  # noqa: BLE001
                self.profiles_status.set_markup(
                    f"<span foreground='#ff8080'>导入失败: {GLib.markup_escape_text(str(exc))}</span>")
                return
            name = prof.name
            base = name
            i = 2
            while name in self.store.profiles:
                name = f"{base}-{i}"
                i += 1
            prof.name = name
            self.store.profiles[name] = prof
            self.store.save()
            self._rebuild_profiles_page()
            msg = (f"已导入方案「{name}」({sum(len(v) for v in prof.keys.values())} 个按键配置, "
                   f"匹配窗口: {', '.join(prof.wm_classes) or '未指定'})")
            if warnings:
                msg += "；提示: " + "; ".join(warnings)
            self.profiles_status.set_markup(
                f"<span foreground='#35c759'>{GLib.markup_escape_text(msg)}</span>")
            return
        chooser.destroy()

    def _on_profile_edit_keys(self, _btn, name: str) -> None:
        self.current_profile = name
        self._switch_page("keys")

    def _on_profile_save_wm(self, _btn, name: str, entry: Gtk.Entry) -> None:
        prof = self.store.profiles.get(name)
        if prof is None:
            return
        prof.wm_classes = [w.strip().lower() for w in entry.get_text().split(",") if w.strip()]
        self.store.save()

    def _on_profile_duplicate(self, _btn, name: str) -> None:
        base = name + "-copy"
        new_name = base
        i = 2
        while new_name in self.store.profiles:
            new_name = f"{base}{i}"
            i += 1
        self.store.duplicate_profile(name, new_name)
        self.store.save()
        self._rebuild_profiles_page()

    def _on_profile_delete(self, _btn, name: str) -> None:
        self.store.delete_profile(name)
        if self.current_profile == name:
            self.current_profile = "default"
        self.store.save()
        self._rebuild_profiles_page()

    # ── 页 4b: AI 工具切换 ───────────────────────────────────────────────
    def _build_ai_tools_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.set_margin_top(14)
        page.set_margin_start(18)
        page.set_margin_end(18)
        page.pack_start(_heading(
            "AI 工具切换",
            "「切换下一个 AI 工具」只在下面启用的工具之间按顺序轮换（只切换当前正在运行的工具）"),
            False, False, 0)

        tip = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        tip.get_style_context().add_class("card")
        title = Gtk.Label()
        title.set_markup("<b>触发方式</b>")
        title.get_style_context().add_class("card-title")
        title.set_xalign(0.0)
        tip.pack_start(title, False, False, 0)
        bind_row = Gtk.Box(spacing=10)
        bind_lbl = Gtk.Label()
        bind_lbl.set_markup(
            "<span foreground='#a9afb8'>默认：TV 键单击 = 切换下一个 AI 工具 · 电源键双击 = 切换上一个 AI 工具。\n"
            "也可以到「按键映射」页，为任意按键的单击/双击/长按选择「切换下一个 AI 工具」或「切换上一个 AI 工具」。</span>")
        bind_lbl.set_xalign(0.0)
        bind_lbl.set_line_wrap(True)
        bind_lbl.set_hexpand(True)
        bind_row.pack_start(bind_lbl, True, True, 0)
        btn_keys = Gtk.Button(label="去按键映射设置")
        btn_keys.set_valign(Gtk.Align.CENTER)
        btn_keys.connect("clicked", lambda _b: self._switch_page("keys"))
        bind_row.pack_end(btn_keys, False, False, 0)
        tip.pack_start(bind_row, False, False, 0)
        page.pack_start(tip, False, False, 0)

        head_row = Gtk.Box(spacing=8)
        list_title = Gtk.Label()
        list_title.set_markup("<b>工具清单</b> <span foreground='#8b919a'>（列表顺序即轮换顺序；勾选启用）</span>")
        list_title.set_xalign(0.0)
        head_row.pack_start(list_title, False, False, 0)
        head_row.pack_start(Gtk.Box(), True, True, 0)
        btn_reset = Gtk.Button(label="恢复默认")
        btn_reset.connect("clicked", self._on_ai_tools_reset)
        head_row.pack_end(btn_reset, False, False, 0)
        page.pack_start(head_row, False, False, 0)

        self.ai_tools_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.pack_start(_scrolled(self.ai_tools_box), True, True, 0)

        add_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        add_card.get_style_context().add_class("card")
        t = Gtk.Label(label="添加 AI 工具")
        t.get_style_context().add_class("card-title")
        t.set_xalign(0.0)
        add_card.pack_start(t, False, False, 0)

        row1 = Gtk.Box(spacing=8)
        l1 = Gtk.Label(label="从运行中的窗口添加")
        l1.get_style_context().add_class("hint")
        row1.pack_start(l1, False, False, 0)
        self.ai_win_combo = Gtk.ComboBoxText()
        self.ai_win_combo.set_hexpand(True)
        row1.pack_start(self.ai_win_combo, True, True, 0)
        btn_refresh = Gtk.Button(label="刷新")
        btn_refresh.connect("clicked", lambda _b: self._refresh_ai_tool_windows())
        row1.pack_start(btn_refresh, False, False, 0)
        btn_add_win = Gtk.Button(label="添加所选窗口")
        btn_add_win.get_style_context().add_class("accent")
        btn_add_win.connect("clicked", self._on_ai_add_from_window)
        row1.pack_start(btn_add_win, False, False, 0)
        add_card.pack_start(row1, False, False, 0)

        row2 = Gtk.Box(spacing=8)
        self.ai_name_entry = Gtk.Entry()
        self.ai_name_entry.set_placeholder_text("显示名称（如 Cursor）")
        self.ai_name_entry.set_width_chars(16)
        row2.pack_start(self.ai_name_entry, False, False, 0)
        self.ai_cls_entry = Gtk.Entry()
        self.ai_cls_entry.set_placeholder_text("WM_CLASS（如 cursor，可逗号分隔多个别名）")
        self.ai_cls_entry.set_hexpand(True)
        self.ai_cls_entry.connect("activate", lambda _e: self._on_ai_add_custom(None))
        row2.pack_start(self.ai_cls_entry, True, True, 0)
        btn_add_custom = Gtk.Button(label="添加自定义工具")
        btn_add_custom.connect("clicked", self._on_ai_add_custom)
        row2.pack_start(btn_add_custom, False, False, 0)
        add_card.pack_start(row2, False, False, 0)

        self.ai_tools_msg = Gtk.Label(label="")
        self.ai_tools_msg.set_xalign(0.0)
        self.ai_tools_msg.set_line_wrap(True)
        self.ai_tools_msg.get_style_context().add_class("hint")
        add_card.pack_start(self.ai_tools_msg, False, False, 0)
        page.pack_start(add_card, False, False, 0)
        return page

    def _ai_tools_set_msg(self, text: str, ok: bool = True) -> None:
        if not hasattr(self, "ai_tools_msg"):
            return
        color = "#35c759" if ok else "#ff8080"
        self.ai_tools_msg.set_markup(
            f"<span foreground='{color}'>{GLib.markup_escape_text(text)}</span>")

    def _rebuild_ai_tools_page(self) -> None:
        if not hasattr(self, "ai_tools_box"):
            return
        _clear_box(self.ai_tools_box)
        tools = self.store.ai_tools
        if not tools:
            empty = Gtk.Label(label="清单为空：请从下方添加 AI 工具，或点击「恢复默认」。")
            empty.get_style_context().add_class("hint")
            empty.set_xalign(0.0)
            self.ai_tools_box.pack_start(empty, False, False, 6)
            self.ai_tools_box.show_all()
            return
        for i, tool in enumerate(tools):
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            card.get_style_context().add_class("card")
            chk = Gtk.CheckButton()
            chk.set_active(bool(tool.get("enabled", True)))
            chk.set_tooltip_text("启用 / 停用（只有启用的工具参与轮换）")
            chk.connect("toggled", self._on_ai_tool_toggled, i)
            card.pack_start(chk, False, False, 0)

            num = Gtk.Label(label=str(i + 1))
            num.get_style_context().add_class("rank-num")
            num.set_size_request(20, -1)
            card.pack_start(num, False, False, 0)

            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            info.set_hexpand(True)
            name_lbl = Gtk.Label()
            name_lbl.set_markup(f"<b>{GLib.markup_escape_text(str(tool.get('name') or tool.get('cls') or ''))}</b>")
            name_lbl.set_xalign(0.0)
            classes = tool_classes(tool)
            cls_lbl = Gtk.Label(label="WM_CLASS: " + (", ".join(classes) if classes else "未设置"))
            cls_lbl.get_style_context().add_class("hint")
            cls_lbl.set_xalign(0.0)
            info.pack_start(name_lbl, False, False, 0)
            info.pack_start(cls_lbl, False, False, 0)
            card.pack_start(info, True, True, 0)

            controls = Gtk.Box(spacing=4)
            btn_up = Gtk.Button(label="↑")
            btn_up.set_sensitive(i > 0)
            btn_up.set_tooltip_text("上移（更早切换）")
            btn_up.connect("clicked", self._on_ai_tool_move, i, -1)
            controls.pack_start(btn_up, False, False, 0)
            btn_down = Gtk.Button(label="↓")
            btn_down.set_sensitive(i < len(tools) - 1)
            btn_down.set_tooltip_text("下移（更晚切换）")
            btn_down.connect("clicked", self._on_ai_tool_move, i, 1)
            controls.pack_start(btn_down, False, False, 0)
            btn_del = Gtk.Button(label="删除")
            btn_del.get_style_context().add_class("danger")
            btn_del.connect("clicked", self._on_ai_tool_delete, i)
            controls.pack_start(btn_del, False, False, 0)
            card.pack_end(controls, False, False, 0)

            self.ai_tools_box.pack_start(card, False, False, 0)
        self.ai_tools_box.show_all()

    def _on_ai_tool_toggled(self, chk: Gtk.CheckButton, idx: int) -> None:
        if 0 <= idx < len(self.store.ai_tools):
            self.store.ai_tools[idx]["enabled"] = bool(chk.get_active())
            self.store.save()
            self._ai_tools_set_msg("已更新，立即生效")

    def _on_ai_tool_move(self, _btn, idx: int, delta: int) -> None:
        tools = self.store.ai_tools
        new_idx = idx + delta
        if not (0 <= idx < len(tools) and 0 <= new_idx < len(tools)):
            return
        tools[idx], tools[new_idx] = tools[new_idx], tools[idx]
        self.store.save()
        self._rebuild_ai_tools_page()
        self._ai_tools_set_msg("顺序已更新，立即生效")

    def _on_ai_tool_delete(self, _btn, idx: int) -> None:
        tools = self.store.ai_tools
        if 0 <= idx < len(tools):
            removed = tools.pop(idx)
            self.store.save()
            self._rebuild_ai_tools_page()
            self._ai_tools_set_msg(
                f"已删除「{removed.get('name') or removed.get('cls')}」；可用下方添加或恢复默认")

    def _on_ai_tools_reset(self, _btn) -> None:
        self.store.ai_tools = default_ai_tools()
        self.store.save()
        self._rebuild_ai_tools_page()
        self._refresh_ai_tool_windows()
        self._ai_tools_set_msg("已恢复默认 AI 工具清单")

    def _refresh_ai_tool_windows(self) -> None:
        if not hasattr(self, "ai_win_combo"):
            return
        prev = self.ai_win_combo.get_active_id()
        self.ai_win_combo.remove_all()
        try:
            from ..mapping.engine import APP_LABELS, _SWITCHER_EXCLUDED
        except Exception:  # noqa: BLE001
            APP_LABELS, _SWITCHER_EXCLUDED = {}, set()
        seen: set[str] = set()
        try:
            windows = x11_injector.list_running_windows(include_icons=False)
        except Exception:  # noqa: BLE001
            windows = []
        for win in windows:
            cls = str(win.get("cls", "")).strip()
            if not cls or cls in seen or cls in _SWITCHER_EXCLUDED or cls == "sayall-linux":
                continue
            if cls.startswith(("sogoupinyin", "ibus", "gsd-", "xdg-desktop-portal", "webkit")):
                continue
            seen.add(cls)
            label = APP_LABELS.get(cls, cls)
            self.ai_win_combo.append(cls, f"{label} · {cls}")
        if not seen:
            self.ai_win_combo.append("", "（没有检测到运行中的窗口）")
        elif prev and prev in seen:
            self.ai_win_combo.set_active_id(prev)
        else:
            self.ai_win_combo.set_active(0)

    def _on_ai_add_from_window(self, _btn) -> None:
        cls = (self.ai_win_combo.get_active_id() or "").strip().lower()
        if not cls:
            self._ai_tools_set_msg("请先选择一个运行中的窗口", ok=False)
            return
        text = self.ai_win_combo.get_active_text() or cls
        name = text.split(" · ")[0].strip() or cls
        existing = None
        for tool in self.store.ai_tools:
            if cls in tool_classes(tool):
                existing = tool
                break
        if existing is not None:
            existing["enabled"] = True
            self.store.save()
            self._rebuild_ai_tools_page()
            self._ai_tools_set_msg(f"「{existing.get('name') or cls}」已在清单中，已启用")
            return
        tool = normalize_ai_tool({"name": name, "cls": cls, "enabled": True})
        if tool is not None:
            self.store.ai_tools.append(tool)
            self.store.save()
            self._rebuild_ai_tools_page()
            self._ai_tools_set_msg(f"已添加「{tool['name']}」({cls})，立即生效")

    def _on_ai_add_custom(self, _btn) -> None:
        name = self.ai_name_entry.get_text().strip()
        cls_text = self.ai_cls_entry.get_text().strip()
        if not cls_text:
            self._ai_tools_set_msg("请填写 WM_CLASS（例如 cursor 或 qoder-cn-ide）", ok=False)
            return
        tool = normalize_ai_tool({"name": name or cls_text, "cls": cls_text, "enabled": True})
        if tool is None:
            self._ai_tools_set_msg("WM_CLASS 无效", ok=False)
            return
        for existing in self.store.ai_tools:
            if existing.get("cls", "").lower() == tool["cls"]:
                existing["enabled"] = True
                self.store.save()
                self._rebuild_ai_tools_page()
                self._ai_tools_set_msg(f"「{existing.get('name')}」已存在，已启用")
                return
        self.store.ai_tools.append(tool)
        self.store.save()
        self.ai_name_entry.set_text("")
        self.ai_cls_entry.set_text("")
        self._rebuild_ai_tools_page()
        self._ai_tools_set_msg(f"已添加自定义工具「{tool['name']}」({tool['cls']})，立即生效")

    # ── 页 5: 常用语 ─────────────────────────────────────────────────────
    def _build_phrases_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(14)
        page.set_margin_start(18)
        page.set_margin_end(18)
        page.pack_start(_heading("常用语", "内置 12 条中英双语常用语 · 可在按键映射中绑定「输入常用语」动作"), False, False, 0)
        self.phrases_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.pack_start(_scrolled(self.phrases_box), True, True, 0)
        return page

    def _rebuild_phrases_page(self) -> None:
        _clear_box(self.phrases_box)
        for i, ph in enumerate(self.store.phrases):
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            card.get_style_context().add_class("card")
            num = Gtk.Label(label=f"{ph.get('id', i + 1)}")
            num.set_size_request(22, -1)
            num.get_style_context().add_class("rank-num")
            card.pack_start(num, False, False, 0)
            texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            zh = Gtk.Label()
            zh.set_markup(f"<b>{GLib.markup_escape_text(str(ph.get('zh', '')))}</b>")
            zh.set_xalign(0.0)
            zh.set_line_wrap(True)
            en = Gtk.Label(label=str(ph.get("en", "")))
            en.get_style_context().add_class("hint")
            en.set_xalign(0.0)
            en.set_line_wrap(True)
            texts.pack_start(zh, False, False, 0)
            texts.pack_start(en, False, False, 0)
            card.pack_start(texts, True, True, 0)
            combo = Gtk.ComboBoxText()
            for sid, slabel in SLOT_LABELS:
                combo.append(sid if sid else "_none", slabel)
            combo.set_active_id(ph.get("slot") or "_none")
            combo.connect("changed", self._on_phrase_slot_changed, i)
            card.pack_end(combo, False, False, 0)
            btn_edit = Gtk.Button(label="编辑")
            btn_edit.connect("clicked", self._on_edit_phrase, i)
            card.pack_end(btn_edit, False, False, 0)
            self.phrases_box.pack_start(card, False, False, 0)
        self.phrases_box.show_all()

    def _on_phrase_slot_changed(self, combo: Gtk.ComboBoxText, idx: int) -> None:
        if idx >= len(self.store.phrases):
            return
        sid = combo.get_active_id()
        self.store.phrases[idx]["slot"] = "" if sid in (None, "_none") else sid
        self.store.save()

    def _on_edit_phrase(self, _btn, idx: int) -> None:
        if idx >= len(self.store.phrases):
            return
        ph = self.store.phrases[idx]
        dialog = Gtk.Dialog(title="编辑常用语", transient_for=self.win, modal=True)
        dialog.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                           Gtk.STOCK_OK, Gtk.ResponseType.OK)
        dialog.set_default_size(520, 220)
        box = dialog.get_content_area()
        box.set_spacing(8)
        box.set_margin_top(10)
        box.set_margin_start(10)
        box.set_margin_end(10)
        zh_lbl = Gtk.Label(label="中文内容")
        zh_lbl.set_xalign(0.0)
        zh_entry = Gtk.Entry()
        zh_entry.set_text(str(ph.get("zh", "")))
        en_lbl = Gtk.Label(label="英文内容（双击触发）")
        en_lbl.set_xalign(0.0)
        en_entry = Gtk.Entry()
        en_entry.set_text(str(ph.get("en", "")))
        box.pack_start(zh_lbl, False, False, 0)
        box.pack_start(zh_entry, False, False, 0)
        box.pack_start(en_lbl, False, False, 0)
        box.pack_start(en_entry, False, False, 0)
        box.show_all()
        if dialog.run() == Gtk.ResponseType.OK:
            self.store.phrases[idx]["zh"] = zh_entry.get_text().strip()
            self.store.phrases[idx]["en"] = en_entry.get_text().strip()
            self.store.save()
            self._rebuild_phrases_page()
        dialog.destroy()

    # ── 页 6: 鼠标模式 ───────────────────────────────────────────────────
    def _build_mouse_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(14)
        page.set_margin_start(18)
        page.set_margin_end(18)
        page.pack_start(_heading("鼠标模式", "把遥控器变成无线鼠标：方向键移动指针，OK 左键，返回 右键"), False, False, 0)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card.get_style_context().add_class("card")
        t = Gtk.Label(label="鼠标模式设置")
        t.get_style_context().add_class("card-title")
        t.set_xalign(0.0)
        card.pack_start(t, False, False, 0)

        # 指针速度
        row = Gtk.Box(spacing=10)
        row.pack_start(Gtk.Label(label="指针速度"), False, False, 0)
        self.mouse_speed_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 1, 40, 1)
        self.mouse_speed_scale.set_value(float(self.store.mouse.get("speed", 16)))
        self.mouse_speed_scale.set_size_request(340, -1)
        self.mouse_speed_scale.set_draw_value(False)
        self.mouse_speed_scale.connect("value-changed", self._on_mouse_speed_changed)
        row.pack_start(self.mouse_speed_scale, True, True, 0)
        self.mouse_speed_lbl = Gtk.Label(label=str(self.store.mouse.get("speed", 16)))
        self.mouse_speed_lbl.set_size_request(28, -1)
        row.pack_start(self.mouse_speed_lbl, False, False, 0)
        card.pack_start(row, False, False, 0)

        # 左/右键绑定
        row2 = Gtk.Box(spacing=10)
        row2.pack_start(Gtk.Label(label="左键（点击）"), False, False, 0)
        self.mouse_left_combo = Gtk.ComboBoxText()
        row2.pack_start(self.mouse_left_combo, False, False, 0)
        row2.pack_start(Gtk.Label(label="右键"), False, False, 6)
        self.mouse_right_combo = Gtk.ComboBoxText()
        row2.pack_start(self.mouse_right_combo, False, False, 0)
        for key in ("ok", "back", "menu", "tv", "up", "down", "left", "right"):
            label = KEY_LABELS.get(key, key)
            self.mouse_left_combo.append(key, label)
            self.mouse_right_combo.append(key, label)
        self.mouse_left_combo.set_active_id(str(self.store.mouse.get("left_key", "ok")))
        self.mouse_right_combo.set_active_id(str(self.store.mouse.get("right_key", "back")))
        self.mouse_left_combo.connect("changed", self._on_mouse_click_keys_changed)
        self.mouse_right_combo.connect("changed", self._on_mouse_click_keys_changed)
        card.pack_start(row2, False, False, 0)

        # 快速绑定切换键
        bind_row = Gtk.Box(spacing=10)
        btn_bind = Gtk.Button(label="把 TV 键长按绑定为「切换鼠标模式」")
        btn_bind.connect("clicked", self._on_bind_mouse_toggle)
        bind_row.pack_start(btn_bind, False, False, 0)
        card.pack_start(bind_row, False, False, 0)

        hint = Gtk.Label()
        hint.set_markup(
            "<span foreground='#8b919a'>使用方式: 触发绑定的「切换鼠标模式」键开启后，方向键按住连续移动指针，"
            "OK 左键点击，返回 右键点击；再次触发切换键退出鼠标模式。\n"
            "鼠标模式下，左/右键绑定键优先执行点击动作。修改速度/绑定后后台守护进程 1 秒内自动热生效。</span>")
        hint.set_xalign(0.0)
        hint.set_line_wrap(True)
        card.pack_start(hint, False, False, 0)
        page.pack_start(card, False, False, 0)
        return _scrolled(page)

    def _on_mouse_speed_changed(self, scale: Gtk.Scale) -> None:
        val = int(round(scale.get_value()))
        self.mouse_speed_lbl.set_text(str(val))
        self.store.mouse["speed"] = val
        self.store.save()

    def _on_mouse_click_keys_changed(self, _combo) -> None:
        self.store.mouse["left_key"] = self.mouse_left_combo.get_active_id() or "ok"
        self.store.mouse["right_key"] = self.mouse_right_combo.get_active_id() or "back"
        self.store.save()

    def _on_bind_mouse_toggle(self, btn: Gtk.Button) -> None:
        self.store.global_keys.setdefault("tv", {})["long"] = Action.mouse_toggle()
        self.store.save()
        btn.set_label("已绑定: TV 键长按 = 切换鼠标模式 ✓")

    # ── 页 7: 连接与语音 (实时额度 + API 配置) ───────────────────────────
    def _build_conn_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        page.set_margin_top(14)
        page.set_margin_start(18)
        page.set_margin_end(18)
        page.set_margin_bottom(14)

        # 左列: 设备卡片 + 状态
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        left.set_size_request(380, -1)

        dev_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        dev_card.get_style_context().add_class("card")
        name = Gtk.Label(label="小米蓝牙遥控器 2 Pro")
        name.get_style_context().add_class("big-title")
        name.set_xalign(0.0)
        sub = Gtk.Label(label="小米蓝牙语音遥控器 · RC003")
        sub.get_style_context().add_class("hint")
        sub.set_xalign(0.0)
        dev_card.pack_start(name, False, False, 0)
        dev_card.pack_start(sub, False, False, 0)

        status_row = Gtk.Box(spacing=8)
        self.conn_dot = Gtk.Label(label="●")
        self.conn_dot.get_style_context().add_class("chip")
        self.conn_dot.get_style_context().add_class("chip-amber")
        self.conn_status_lbl = Gtk.Label(label="等待连接")
        self.conn_status_lbl.get_style_context().add_class("chip")
        self.conn_status_lbl.get_style_context().add_class("chip-amber")
        self.conn_battery_lbl = Gtk.Label(label="电量 —")
        self.conn_battery_lbl.get_style_context().add_class("chip")
        status_row.pack_start(self.conn_dot, False, False, 0)
        status_row.pack_start(self.conn_status_lbl, False, False, 0)
        status_row.pack_start(self.conn_battery_lbl, False, False, 6)
        dev_card.pack_start(status_row, False, False, 0)

        self.conn_remote = RemoteCanvas(width=330, height=372, interactive=False)
        self.conn_remote.set_hexpand(True)
        dev_card.pack_start(self.conn_remote, True, True, 0)

        self.conn_line1 = Gtk.Label(label="● 小米遥控器未连接")
        self.conn_line2 = Gtk.Label(label="语音未就绪")
        self.conn_line3 = Gtk.Label(label="语音键已内置：按住说话 / 松手即上屏")
        for lb in (self.conn_line1, self.conn_line2, self.conn_line3):
            lb.set_xalign(0.0)
            lb.get_style_context().add_class("hint")
            dev_card.pack_start(lb, False, False, 0)
        left.pack_start(dev_card, False, False, 0)

        # 服务管理小卡
        svc_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        svc_card.get_style_context().add_class("card")
        st = Gtk.Label(label="后台守护服务")
        st.get_style_context().add_class("card-title")
        st.set_xalign(0.0)
        svc_card.pack_start(st, False, False, 0)
        self.conn_service_lbl = Gtk.Label(label="状态读取中…")
        self.conn_service_lbl.set_xalign(0.0)
        self.conn_service_lbl.get_style_context().add_class("hint")
        svc_card.pack_start(self.conn_service_lbl, False, False, 0)
        btn_row = Gtk.Box(spacing=8)
        b_start = Gtk.Button(label="启动服务")
        b_start.connect("clicked", self._on_start_service)
        b_restart = Gtk.Button(label="重启服务")
        b_restart.connect("clicked", self._on_restart_service)
        btn_row.pack_start(b_start, False, False, 0)
        btn_row.pack_start(b_restart, False, False, 0)
        svc_card.pack_start(btn_row, False, False, 0)
        left.pack_start(svc_card, False, False, 0)

        # 右列: 语音识别 + 豆包额度 + API + 音频设置
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        right.set_hexpand(True)

        # 卡 1: 语音转写 + 免费额度 + API
        stt_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        stt_card.get_style_context().add_class("card")
        hrow = Gtk.Box(spacing=8)
        title = Gtk.Label(label="语音识别与豆包免费额度")
        title.get_style_context().add_class("card-title")
        title.set_xalign(0.0)
        hrow.pack_start(title, True, True, 0)
        self.quota_backend_pill = Gtk.Label(label="本地 SenseVoice")
        self.quota_backend_pill.get_style_context().add_class("chip")
        self.quota_backend_pill.get_style_context().add_class("chip-blue")
        hrow.pack_end(self.quota_backend_pill, False, False, 0)
        stt_card.pack_start(hrow, False, False, 0)

        # 额度进度条
        qrow = Gtk.Box(spacing=8)
        ql = Gtk.Label(label="豆包 20 小时免费额度")
        ql.get_style_context().add_class("hint")
        ql.set_xalign(0.0)
        qrow.pack_start(ql, False, False, 0)
        self.quota_used_lbl = Gtk.Label(label="已用 0秒 / 20小时")
        self.quota_used_lbl.get_style_context().add_class("hint")
        self.quota_used_lbl.set_xalign(1.0)
        qrow.pack_end(self.quota_used_lbl, False, False, 0)
        stt_card.pack_start(qrow, False, False, 0)

        self.quota_bar = Gtk.ProgressBar()
        self.quota_bar.get_style_context().add_class("quota-bar")
        self.quota_bar.set_fraction(0.0)
        stt_card.pack_start(self.quota_bar, False, False, 0)

        self.quota_sub_lbl = Gtk.Label(label="今日语音: 0秒 · 免费额度仅按豆包实际转写音频秒数计费")
        self.quota_sub_lbl.get_style_context().add_class("hint-small")
        self.quota_sub_lbl.set_xalign(0.0)
        self.quota_sub_lbl.set_line_wrap(True)
        stt_card.pack_start(self.quota_sub_lbl, False, False, 0)

        billing = Gtk.Label()
        billing.set_markup(
            "<span foreground='#7b818a'>计费说明: 免费 20 小时（半年有效，火山引擎豆包流式语音识别 2.0），"
            "按住说话说 30 秒扣 30 秒，不说话不扣费（静默 2 秒自动断开）。"
            "用尽后可开通正式版 1 元/小时 或购买 28 元/30 小时资源包；账户无余额/请求失败时自动降级本地离线 SenseVoice（永久免费）。</span>")
        billing.set_xalign(0.0)
        billing.set_line_wrap(True)
        stt_card.pack_start(billing, False, False, 0)

        sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        stt_card.pack_start(sep, False, False, 2)

        # 后端选择 + 自动降级
        brow = Gtk.Box(spacing=10)
        brow.pack_start(Gtk.Label(label="首选后端"), False, False, 0)
        self.backend_combo = Gtk.ComboBoxText()
        self.backend_combo.append("doubao", "豆包流式 ASR 2.0 (云端)")
        self.backend_combo.append("sensevoice", "本地 SenseVoice (离线)")
        self.backend_combo.connect("changed", self._on_backend_changed)
        brow.pack_start(self.backend_combo, False, False, 0)
        brow.pack_start(Gtk.Label(label="失败自动降级到本地"), False, False, 12)
        self.fallback_switch = Gtk.Switch()
        self.fallback_switch.connect("state-set", self._on_fallback_changed)
        brow.pack_start(self.fallback_switch, False, False, 0)
        stt_card.pack_start(brow, False, False, 0)
        self.stt_chain_lbl = Gtk.Label()
        self.stt_chain_lbl.get_style_context().add_class("hint-small")
        self.stt_chain_lbl.set_xalign(0.0)
        stt_card.pack_start(self.stt_chain_lbl, False, False, 0)

        # 豆包 API 配置
        api_title = Gtk.Label()
        api_title.set_markup("<b>豆包 API 配置</b>  <span foreground='#7b818a'>填写后点保存，后台守护进程 3 秒内自动热加载（无需重启）</span>")
        api_title.set_xalign(0.0)
        stt_card.pack_start(api_title, False, False, 4)

        api_grid = Gtk.Grid()
        api_grid.set_row_spacing(6)
        api_grid.set_column_spacing(10)
        cfg = load_config()
        doubao_cfg = cfg.stt.get("doubao", {}) or {}
        self.api_entries: dict[str, Gtk.Entry] = {}
        fields = [
            ("app_id", "App ID", "火山引擎应用 ID（可选，如 123456）", False),
            ("access_key", "Access Key", "访问令牌 Access Token（或只填 API Key）", True),
            ("resource_id", "Resource ID", "如 volc.bigasr.sauc.duration", False),
            ("api_key", "API Key", "新版控制台单 Key 鉴权（X-Api-Key，可选）", True),
            ("model", "模型 model", "bigmodel", False),
        ]
        for row_i, (field, label, placeholder, is_secret) in enumerate(fields):
            fl = Gtk.Label(label=label)
            fl.set_xalign(0.0)
            fl.set_size_request(96, -1)
            entry = Gtk.Entry()
            entry.set_placeholder_text(placeholder)
            entry.set_hexpand(True)
            entry.set_text(str(doubao_cfg.get(field, "") or ("bigmodel" if field == "model" else "")))
            if is_secret:
                entry.set_visibility(False)
            api_grid.attach(fl, 0, row_i, 1, 1)
            api_grid.attach(entry, 1, row_i, 1, 1)
            self.api_entries[field] = entry
        stt_card.pack_start(api_grid, False, False, 0)

        api_row = Gtk.Box(spacing=10)
        btn_save_api = Gtk.Button(label="保存 API 配置并生效")
        btn_save_api.get_style_context().add_class("accent")
        btn_save_api.connect("clicked", self._on_save_api)
        api_row.pack_start(btn_save_api, False, False, 0)
        self.api_status_lbl = Gtk.Label(label="")
        self.api_status_lbl.get_style_context().add_class("hint")
        api_row.pack_start(self.api_status_lbl, False, False, 0)
        stt_card.pack_start(api_row, False, False, 0)
        right.pack_start(stt_card, False, False, 0)

        # 卡 2: 语音增益与音频状态
        audio_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        audio_card.get_style_context().add_class("card")
        at = Gtk.Label(label="语音增益与音频状态")
        at.get_style_context().add_class("card-title")
        at.set_xalign(0.0)
        audio_card.pack_start(at, False, False, 0)

        grow = Gtk.Box(spacing=10)
        grow.pack_start(Gtk.Label(label="麦克风增益"), False, False, 0)
        self.gain_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -24, 24, 1)
        self.gain_scale.set_value(float(cfg.gain_db))
        self.gain_scale.set_size_request(360, -1)
        self.gain_scale.set_draw_value(False)
        self.gain_scale.connect("value-changed", self._on_gain_changed)
        grow.pack_start(self.gain_scale, True, True, 0)
        self.gain_lbl = Gtk.Label(label=f"{cfg.gain_db:+.0f} dB")
        self.gain_lbl.set_size_request(52, -1)
        grow.pack_start(self.gain_lbl, False, False, 0)
        audio_card.pack_start(grow, False, False, 0)

        gh = Gtk.Label()
        gh.set_markup(
            "<span foreground='#7b818a'>实测 RC003 解码 PCM 峰值接近 0 dBFS（容易削波），默认 -6 dB 衰减；"
            "觉得识别偏小可调高到 0~+6 dB。修改后后台自动热生效。</span>")
        gh.set_xalign(0.0)
        gh.set_line_wrap(True)
        audio_card.pack_start(gh, False, False, 0)

        self.audio_status_lbl = Gtk.Label(label="音频状态: 内置直出（BLE 通道内存解码）· 系统默认输出设备未被修改")
        self.audio_status_lbl.get_style_context().add_class("hint")
        self.audio_status_lbl.set_xalign(0.0)
        self.audio_status_lbl.set_line_wrap(True)
        audio_card.pack_start(self.audio_status_lbl, False, False, 0)

        vm_row = Gtk.Box(spacing=10)
        vm_lbl = Gtk.Label(label="输出到虚拟麦克风 SayAll_Mic（可选，供第三方听写/录音软件选择）")
        vm_lbl.set_xalign(0.0)
        vm_row.pack_start(vm_lbl, True, True, 0)
        self.vmic_switch = Gtk.Switch()
        self.vmic_switch.set_active(cfg.virtual_mic_enabled)
        self.vmic_switch.connect("state-set", self._on_vmic_toggled)
        vm_row.pack_end(self.vmic_switch, False, False, 0)
        audio_card.pack_start(vm_row, False, False, 0)
        vm_hint = Gtk.Label()
        vm_hint.set_markup(
            "<span foreground='#7b818a'>开启后语音会同时写入 PulseAudio 源「SayAll_Mic」，"
            "在第三方软件中选择该麦克风即可；不修改系统默认输入/输出设备。修改后后台 3 秒内热生效。</span>")
        vm_hint.set_xalign(0.0)
        vm_hint.set_line_wrap(True)
        audio_card.pack_start(vm_hint, False, False, 0)

        ar = Gtk.Box(spacing=8)
        b_reload = Gtk.Button(label="保存并刷新状态")
        b_reload.connect("clicked", self._on_gain_save_now)
        ar.pack_start(b_reload, False, False, 0)
        b_reconn = Gtk.Button(label="重新连接遥控器")
        b_reconn.connect("clicked", self._on_restart_service)
        ar.pack_start(b_reconn, False, False, 0)
        audio_card.pack_start(ar, False, False, 0)
        right.pack_start(audio_card, False, False, 0)

        page.pack_start(_scrolled(left), False, False, 0)
        page.pack_start(_scrolled(right), True, True, 0)
        self._refresh_conn()
        return page

    def _on_start_service(self, _btn) -> None:
        start_daemon_detached()
        self._refresh_conn()

    def _on_restart_service(self, _btn) -> None:
        restart_daemon()
        self._refresh_conn()

    def _on_gain_changed(self, scale: Gtk.Scale) -> None:
        val = float(scale.get_value())
        self.gain_lbl.set_text(f"{val:+.0f} dB")
        if self._gain_save_id:
            GLib.source_remove(self._gain_save_id)
        self._gain_save_id = GLib.timeout_add(350, self._save_gain_now)

    def _save_gain_now(self) -> bool:
        self._gain_save_id = 0
        self._write_gain_config(float(self.gain_scale.get_value()))
        return False

    def _on_gain_save_now(self, _btn) -> None:
        self._write_gain_config(float(self.gain_scale.get_value()))
        self.api_status_lbl.set_markup("<span color='#35c759'>增益已保存 ✓ 后台自动生效</span>")
        self._refresh_conn()

    def _write_gain_config(self, val: float) -> None:
        cfg = load_config()
        raw = dict(cfg.raw)
        voice = dict(raw.get("voice", {}))
        voice["gain_db"] = round(val, 1)
        raw["voice"] = voice
        save_config(raw)

    def _on_save_api(self, _btn) -> None:
        cfg = load_config()
        raw = dict(cfg.raw)
        stt = dict(raw.get("stt", {}))
        doubao = dict(stt.get("doubao", {}))
        for field, entry in self.api_entries.items():
            doubao[field] = entry.get_text().strip()
        stt["doubao"] = doubao
        raw["stt"] = stt
        save_config(raw)
        self.api_status_lbl.set_markup(
            "<span color='#35c759'>已保存 ✓ 后台守护进程 3 秒内自动生效（无需重启）</span>")
        self._refresh_conn(skip_entries=True)

    def _on_backend_changed(self, combo: Gtk.ComboBoxText) -> None:
        if getattr(self, "_conn_loading", False):
            return
        backend = combo.get_active_id()
        if not backend:
            return
        cfg = load_config()
        raw = dict(cfg.raw)
        stt = dict(raw.get("stt", {}))
        stt["backend"] = backend
        raw["stt"] = stt
        save_config(raw)
        self._refresh_conn(skip_entries=True)

    def _on_vmic_toggled(self, _switch, state: bool) -> bool:
        if getattr(self, "_conn_loading", False):
            return False
        cfg = load_config()
        raw = dict(cfg.raw)
        audio = dict(raw.get("audio", {})) if isinstance(raw.get("audio"), dict) else {}
        vm = dict(audio.get("virtual_mic", {})) if isinstance(audio.get("virtual_mic"), dict) else {}
        vm["enabled"] = bool(state)
        audio["virtual_mic"] = vm
        raw["audio"] = audio
        save_config(raw)
        self.audio_status_lbl.set_text(
            "虚拟麦克风 SayAll_Mic 已开启（后台 3 秒内自动生效，第三方软件选择该麦克风）"
            if state else
            "虚拟麦克风 SayAll_Mic 已关闭 · 音频状态: 内置直出（不修改系统默认设备）")
        return False

    def _on_fallback_changed(self, _switch, state: bool) -> bool:
        if getattr(self, "_conn_loading", False):
            return False
        cfg = load_config()
        raw = dict(cfg.raw)
        stt = dict(raw.get("stt", {}))
        stt["auto_fallback"] = bool(state)
        raw["stt"] = stt
        save_config(raw)
        self._refresh_conn(skip_entries=True)
        return False

    def _refresh_conn(self, skip_entries: bool = False) -> None:
        if not hasattr(self, "conn_status_lbl"):
            return
        st = read_status()
        connected = bool(st.get("ble_connected"))
        voice_ready = bool(st.get("voice_ready"))
        battery = st.get("battery")
        running = bool(st.get("running"))

        for lb in (self.conn_dot, self.conn_status_lbl):
            ctx = lb.get_style_context()
            ctx.remove_class("chip-green")
            ctx.remove_class("chip-amber")
            if connected:
                ctx.add_class("chip-green")
            else:
                ctx.add_class("chip-amber")
        self.conn_status_lbl.set_text("已连接" if connected else "等待连接")
        self.conn_battery_lbl.set_text(f"电量 {battery}%" if battery is not None else "电量 —")

        for lb, cond, ok_text, wait_text in (
            (self.conn_line1, connected, "● 小米遥控器已连接", "● 小米遥控器未连接"),
            (self.conn_line2, voice_ready, "语音已就绪，按住麦克风键即可说话", "语音未就绪（等待蓝牙连接）"),
        ):
            lb.set_text(ok_text if cond else wait_text)
            ctx = lb.get_style_context()
            ctx.remove_class("row-accent")
            if cond:
                ctx.add_class("row-accent")

        self.conn_service_lbl.set_text(
            f"运行中 · PID {st.get('pid', 0)} · 电量 {battery if battery is not None else '—'}%"
            if running else "未运行（点击下方按钮启动）")

        # 额度与统计 (实时)
        summ = usage.summarize_usage()
        used = float(summ["doubao_voice_seconds"])
        quota = float(summ["doubao_quota_seconds"])
        remain = float(summ["doubao_remaining_seconds"])
        self.quota_bar.set_fraction(min(1.0, used / quota) if quota > 0 else 0.0)
        self.quota_used_lbl.set_text(
            f"已用 {usage.format_duration(used)} / 20 小时 · 剩余 {usage.format_duration(remain)}")
        self.quota_sub_lbl.set_text(
            f"今日语音: {usage.format_duration(summ['today_voice_seconds'])} · "
            f"本周语音: {usage.format_duration(summ['week_voice_seconds'])} · "
            f"本地 SenseVoice 兜底不消耗豆包额度")

        backend = st.get("stt_backend") or "sensevoice"
        self.quota_backend_pill.set_text(
            "豆包流式 ASR 2.0" if backend == "doubao" else "本地 SenseVoice")
        ctx = self.quota_backend_pill.get_style_context()
        ctx.remove_class("chip-green")
        ctx.remove_class("chip-blue")
        ctx.add_class("chip-green" if backend == "doubao" else "chip-blue")

        # 配置界面同步（仅首次/外部变动时更新条目, 避免打断输入）
        if not skip_entries:
            cfg = load_config()
            self._conn_loading = True
            try:
                self.backend_combo.set_active_id(
                    cfg.stt_backend if cfg.stt_backend in ("doubao", "sensevoice") else "sensevoice")
                self.fallback_switch.set_active(cfg.stt_auto_fallback)
                if hasattr(self, "vmic_switch"):
                    self.vmic_switch.set_active(cfg.virtual_mic_enabled)
            finally:
                self._conn_loading = False
            chain = ("豆包流式 ASR 2.0 (云) ──失败/未配置──▶ 本地 SenseVoice (离线)"
                     if cfg.stt_auto_fallback else "豆包流式 ASR 2.0 (云) [无自动降级]")
            if cfg.stt_backend == "sensevoice":
                chain = "本地 SenseVoice (离线)"
            self.stt_chain_lbl.set_text(f"当前链路: {chain}")

    # ── 页 8: 回眸 (本地转写文字历史 + 只读 MCP) ────────────────────────
    def _build_history_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(14)
        page.set_margin_start(18)
        page.set_margin_end(18)
        page.pack_start(_heading(
            "回眸",
            "把通过 SayAll-Linux 输入的最终文字保存在本机（默认关闭），并可通过只读 MCP 授权给 AI 客户端"),
            False, False, 0)

        ctrl = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        ctrl.get_style_context().add_class("card")
        cfg = load_config()

        row1 = Gtk.Box(spacing=10)
        l1 = Gtk.Label(label="开启回眸（保存最终转写文字到本机 SQLite，不保存音频）")
        l1.set_xalign(0.0)
        row1.pack_start(l1, True, True, 0)
        self.history_switch = Gtk.Switch()
        self.history_switch.set_active(bool(cfg.history.get("enabled", False)))
        self.history_switch.connect("state-set", self._on_history_toggle)
        row1.pack_end(self.history_switch, False, False, 0)
        ctrl.pack_start(row1, False, False, 0)

        row2 = Gtk.Box(spacing=10)
        l2 = Gtk.Label(label="本地 Agent 访问（只读 MCP Server，stdio，不监听任何网络端口）")
        l2.set_xalign(0.0)
        row2.pack_start(l2, True, True, 0)
        self.mcp_switch = Gtk.Switch()
        mcp_cfg = cfg.raw.get("mcp", {}) if isinstance(cfg.raw.get("mcp"), dict) else {}
        self.mcp_switch.set_active(bool(mcp_cfg.get("enabled", False)))
        self.mcp_switch.connect("state-set", self._on_mcp_toggle)
        row2.pack_end(self.mcp_switch, False, False, 0)
        ctrl.pack_start(row2, False, False, 0)

        mcp_hint = Gtk.Label()
        mcp_hint.set_markup(
            "<span foreground='#7b818a'>MCP 配置示例（MCP Host / Codex / Claude Desktop）: "
            "command = 本项目的 .venv/bin/sayall-linux，args = [&quot;mcp&quot;]；"
            "若在 config.yaml 的 mcp.token 设置了令牌，请通过环境变量 SAYALL_MCP_TOKEN 传入。"
            "提供只读工具 list_transcript_apps / query_transcripts。</span>")
        mcp_hint.set_xalign(0.0)
        mcp_hint.set_line_wrap(True)
        ctrl.pack_start(mcp_hint, False, False, 0)

        row3 = Gtk.Box(spacing=10)
        btn_clear = Gtk.Button(label="清空回眸历史")
        btn_clear.get_style_context().add_class("danger")
        btn_clear.connect("clicked", self._on_clear_history)
        row3.pack_start(btn_clear, False, False, 0)
        self.history_status = Gtk.Label(label="")
        self.history_status.get_style_context().add_class("hint")
        row3.pack_start(self.history_status, False, False, 0)
        ctrl.pack_start(row3, False, False, 0)
        page.pack_start(ctrl, False, False, 0)

        self.history_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.pack_start(_scrolled(self.history_box), True, True, 0)
        self._refresh_history_page()
        return page

    def _load_save_section_flag(self, section: str, enabled: bool) -> None:
        cfg = load_config()
        raw = dict(cfg.raw)
        sec = dict(raw.get(section, {})) if isinstance(raw.get(section), dict) else {}
        sec["enabled"] = bool(enabled)
        raw[section] = sec
        save_config(raw)

    def _on_history_toggle(self, _switch, state: bool) -> bool:
        self._load_save_section_flag("history", bool(state))
        self._refresh_history_page()
        return False

    def _on_mcp_toggle(self, _switch, state: bool) -> bool:
        self._load_save_section_flag("mcp", bool(state))
        self._refresh_history_page()
        return False

    def _on_clear_history(self, _btn) -> None:
        from ..history import store as history_store
        dialog = Gtk.MessageDialog(
            transient_for=self.win, modal=True, message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.YES_NO, text="确定清空回眸历史吗？")
        dialog.format_secondary_text("本机保存的全部转写文字记录将被删除，无法恢复（不会删除音频，因为从不保存音频）。")
        resp = dialog.run()
        dialog.destroy()
        if resp == Gtk.ResponseType.YES:
            history_store.clear_transcripts()
            self.history_status.set_text("已清空回眸历史")
            self._refresh_history_page()

    def _refresh_history_page(self) -> None:
        if not hasattr(self, "history_box"):
            return
        from ..history import store as history_store
        _clear_box(self.history_box)
        cfg = load_config()
        enabled = bool(cfg.history.get("enabled", False))
        if not enabled:
            lbl = Gtk.Label(
                label="回眸当前关闭。开启后，通过遥控器语音输入的最终文字会保存在本机 "
                      "~/.local/share/sayall-linux/transcripts.sqlite（只存文字/时间/应用/时长，不存音频）。")
            lbl.get_style_context().add_class("hint")
            lbl.set_xalign(0.0)
            lbl.set_line_wrap(True)
            self.history_box.pack_start(lbl, False, False, 0)
            self.history_box.show_all()
            return
        items = history_store.list_transcripts(limit=100)
        if not items:
            lbl = Gtk.Label(label="还没有回眸记录。开启后按住遥控器语音键说一句话，松手上屏后就会出现在这里。")
            lbl.get_style_context().add_class("hint")
            lbl.set_xalign(0.0)
            self.history_box.pack_start(lbl, False, False, 0)
        for it in items:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            card.get_style_context().add_class("card")
            top = Gtk.Box(spacing=8)
            app = Gtk.Label(label=str(it.get("app") or "未知应用"))
            app.get_style_context().add_class("row-accent")
            app.set_xalign(0.0)
            ts = Gtk.Label(label=str(it.get("ts", "")))
            ts.get_style_context().add_class("hint")
            ts.set_xalign(0.0)
            dur = Gtk.Label(label=usage.format_duration(float(it.get("seconds", 0.0) or 0.0)))
            dur.get_style_context().add_class("hint")
            be = Gtk.Label(label="豆包" if it.get("backend") == "doubao" else "本地")
            be.get_style_context().add_class("chip")
            top.pack_start(app, False, False, 0)
            top.pack_start(ts, False, False, 0)
            top.pack_start(be, False, False, 0)
            top.pack_end(dur, False, False, 0)
            card.pack_start(top, False, False, 0)
            text = Gtk.Label(label=str(it.get("text", "")))
            text.set_xalign(0.0)
            text.set_line_wrap(True)
            text.set_max_width_chars(90)
            text.set_selectable(True)
            card.pack_start(text, False, False, 0)
            self.history_box.pack_start(card, False, False, 0)
        self.history_box.show_all()

    # ── 页 9: 设置 ───────────────────────────────────────────────────────
    def _build_settings_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(14)
        page.set_margin_start(18)
        page.set_margin_end(18)
        page.pack_start(_heading("设置"), False, False, 0)

        # 应用信息卡
        info = Gtk.Box(spacing=14)
        info.get_style_context().add_class("card")
        if artwork.ICON_PNG_PATH.exists():
            try:
                pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                    str(artwork.ICON_PNG_PATH), 60, 60, True)
                info.pack_start(Gtk.Image.new_from_pixbuf(pix), False, False, 0)
            except Exception:  # noqa: BLE001
                pass
        info_txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        nm = Gtk.Label()
        nm.set_markup("<b>SayAll-Linux</b>")
        nm.get_style_context().add_class("big-title")
        nm.set_xalign(0.0)
        ds = Gtk.Label(label="让语音触手可及 · 小米蓝牙语音遥控器 2 Pro (RC003) 专版")
        ds.get_style_context().add_class("hint")
        ds.set_xalign(0.0)
        info_txt.pack_start(nm, False, False, 0)
        info_txt.pack_start(ds, False, False, 0)
        info.pack_start(info_txt, True, True, 0)
        ver = Gtk.Label(label="当前版本 2.0.0 · Ubuntu 22.04 X11")
        ver.get_style_context().add_class("hint")
        info.pack_end(ver, False, False, 0)
        page.pack_start(info, False, False, 0)

        # 权限与服务
        perm = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        perm.get_style_context().add_class("card")
        pt = Gtk.Label(label="权限与服务")
        pt.get_style_context().add_class("card-title")
        pt.set_xalign(0.0)
        perm.pack_start(pt, False, False, 0)
        self.set_status_lbls = {}
        for key, label in (("bluetooth", "蓝牙连接"), ("hid", "按键设备 (evdev)"),
                           ("service", "后台守护服务"), ("audio", "系统音频")):
            row = Gtk.Box(spacing=10)
            nl = Gtk.Label(label=label)
            nl.set_size_request(150, -1)
            nl.set_xalign(0.0)
            row.pack_start(nl, False, False, 0)
            sl = Gtk.Label(label="…")
            sl.set_xalign(0.0)
            sl.set_hexpand(True)
            row.pack_start(sl, True, True, 0)
            self.set_status_lbls[key] = sl
            if key == "bluetooth":
                b = Gtk.Button(label="打开蓝牙设置")
                b.connect("clicked", self._on_open_bluetooth_settings)
                row.pack_end(b, False, False, 0)
            elif key == "service":
                b = Gtk.Button(label="重启后台服务")
                b.connect("clicked", self._on_restart_service)
                row.pack_end(b, False, False, 0)
            perm.pack_start(row, False, False, 0)
        page.pack_start(perm, False, False, 0)

        # 通用
        general = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        general.get_style_context().add_class("card")
        gt = Gtk.Label(label="通用")
        gt.get_style_context().add_class("card-title")
        gt.set_xalign(0.0)
        general.pack_start(gt, False, False, 0)

        row_auto = Gtk.Box(spacing=10)
        al = Gtk.Label(label="登录后自动启动后台服务")
        al.set_xalign(0.0)
        row_auto.pack_start(al, True, True, 0)
        self.autostart_switch = Gtk.Switch()
        self.autostart_switch.set_active(self._autostart_enabled())
        self.autostart_switch.connect("state-set", self._on_autostart_toggled)
        row_auto.pack_end(self.autostart_switch, False, False, 0)
        general.pack_start(row_auto, False, False, 0)

        row_svc = Gtk.Box(spacing=10)
        svc_lbl = Gtk.Label(label="systemd 用户服务（推荐：登录自启 + 崩溃自动恢复）")
        svc_lbl.set_xalign(0.0)
        row_svc.pack_start(svc_lbl, True, True, 0)
        b_svc = Gtk.Button(label="安装并启用 systemd 服务")
        b_svc.connect("clicked", self._on_install_systemd)
        row_svc.pack_end(b_svc, False, False, 0)
        general.pack_start(row_svc, False, False, 0)

        row_desk = Gtk.Box(spacing=10)
        dl = Gtk.Label(label="桌面快捷方式")
        dl.set_xalign(0.0)
        row_desk.pack_start(dl, True, True, 0)
        b_desk = Gtk.Button(label="创建 / 修复桌面图标")
        b_desk.connect("clicked", self._on_install_desktop)
        row_desk.pack_end(b_desk, False, False, 0)
        general.pack_start(row_desk, False, False, 0)

        row_cfg = Gtk.Box(spacing=10)
        cl = Gtk.Label(label="配置文件")
        cl.set_xalign(0.0)
        row_cfg.pack_start(cl, True, True, 0)
        b_cfg = Gtk.Button(label="打开配置目录")
        b_cfg.connect("clicked", self._on_open_config_dir)
        row_cfg.pack_end(b_cfg, False, False, 0)
        general.pack_start(row_cfg, False, False, 0)

        row_reset = Gtk.Box(spacing=10)
        rl = Gtk.Label(label="使用统计")
        rl.set_xalign(0.0)
        row_reset.pack_start(rl, True, True, 0)
        b_reset = Gtk.Button(label="重置使用统计")
        b_reset.get_style_context().add_class("danger")
        b_reset.connect("clicked", self._on_reset_usage)
        row_reset.pack_end(b_reset, False, False, 0)
        general.pack_start(row_reset, False, False, 0)

        self.general_status = Gtk.Label(label="")
        self.general_status.get_style_context().add_class("hint")
        self.general_status.set_xalign(0.0)
        general.pack_start(self.general_status, False, False, 0)
        page.pack_start(general, False, False, 0)

        about = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        about.get_style_context().add_class("card")
        at = Gtk.Label(label="关于")
        at.get_style_context().add_class("card-title")
        at.set_xalign(0.0)
        about.pack_start(at, False, False, 0)
        desc = Gtk.Label()
        desc.set_markup(
            "<span foreground='#8b919a'>小米蓝牙语音遥控器 2 Pro (RC003) Ubuntu 一体化语音桥接守护进程："
            "BLE ATVV 语音直采 → 本地/豆包语音转写 → 窗口感知粘贴上屏；13 键可编程映射、"
            "App 专属方案自动切换、组合动作、常用语、鼠标模式；对标无线麦 SayAll.app 全功能。"
            "语音不从系统麦克风读取，不修改任何 PulseAudio 默认设备。</span>")
        desc.set_xalign(0.0)
        desc.set_line_wrap(True)
        about.pack_start(desc, False, False, 0)
        page.pack_start(about, False, False, 0)
        return _scrolled(page)

    def _autostart_file(self) -> Path:
        return Path.home() / ".config" / "autostart" / "sayall-linux-daemon.desktop"

    def _autostart_enabled(self) -> bool:
        return self._autostart_file().exists()

    def _on_autostart_toggled(self, _switch, state: bool) -> bool:
        from ..runtime_state import set_autostart
        set_autostart(bool(state))
        self.general_status.set_text(
            "开机自启动已开启（登录后自动启动后台守护服务）" if state else "开机自启动已关闭")
        return False

    def _on_install_systemd(self, _btn) -> None:
        from ..runtime_state import install_systemd_service
        ok, msg = install_systemd_service()
        self.general_status.set_text(("✓ " if ok else "失败: ") + msg)
        self._refresh_settings()

    def _on_install_desktop(self, _btn) -> None:
        from ..runtime_state import install_desktop_shortcuts
        paths = install_desktop_shortcuts()
        self.general_status.set_text("已创建桌面图标: " + " , ".join(str(p) for p in paths))

    def _on_open_config_dir(self, _btn) -> None:
        try:
            subprocess.Popen(["xdg-open", str(CONFIG_PATH.parent)],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        except OSError:
            pass
        self.general_status.set_text(f"配置目录: {CONFIG_PATH.parent}")

    def _on_reset_usage(self, _btn) -> None:
        dialog = Gtk.MessageDialog(
            transient_for=self.win, modal=True, message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.YES_NO,
            text="确定重置使用统计吗？")
        dialog.format_secondary_text("累计按键次数、语音时长、排行榜与豆包额度用量将清零，无法恢复。")
        resp = dialog.run()
        dialog.destroy()
        if resp == Gtk.ResponseType.YES:
            usage.reset_usage()
            self.general_status.set_text("使用统计已重置")
            self._refresh_settings()
            self._refresh_center()

    def _on_open_bluetooth_settings(self, _btn) -> None:
        try:
            subprocess.Popen(["gnome-control-center", "bluetooth"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        except OSError:
            pass

    def _refresh_settings(self) -> None:
        if not hasattr(self, "set_status_lbls"):
            return
        st = read_status()

        def _set(key: str, text: str, ok: bool | None):
            lbl = self.set_status_lbls.get(key)
            if lbl is None:
                return
            ctx = lbl.get_style_context()
            for cls in ("row-ok", "row-warn"):
                ctx.remove_class(cls)
            if ok is True:
                ctx.add_class("row-ok")
            elif ok is False:
                ctx.add_class("row-warn")
            lbl.set_text(text)

        _set("bluetooth", "已开启 · 遥控器已连接" if st.get("ble_connected") else "已开启 · 等待遥控器连接",
             bool(st.get("ble_connected")))
        _set("hid", "已连接（/dev/input 小米蓝牙语音遥控器）" if st.get("hid_connected") else "等待设备连接",
             bool(st.get("hid_connected")))
        _set("service", f"运行中 · PID {st.get('pid', 0)}" if st.get("running") else "未运行",
             bool(st.get("running")))
        _set("audio", "系统默认音频设备未被修改（BLE 直采，不出现在系统中）", True)
        if hasattr(self, "autostart_switch"):
            active = self._autostart_enabled()
            if self.autostart_switch.get_active() != active:
                self.autostart_switch.set_active(active)

    # ── 页 10: 个人中心 (图 3) ───────────────────────────────────────────
    def _build_center_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(14)
        page.set_margin_start(18)
        page.set_margin_end(18)
        hdr = Gtk.Box(spacing=12)
        hdr.pack_start(_heading("个人中心", "本机使用统计（不记录音频与听写内容）"), True, True, 0)
        b_reset = Gtk.Button(label="清空统计")
        b_reset.get_style_context().add_class("danger")
        b_reset.set_valign(Gtk.Align.CENTER)
        b_reset.connect("clicked", self._on_reset_usage)
        hdr.pack_end(b_reset, False, False, 0)
        page.pack_start(hdr, False, False, 0)

        # 4 张指标卡
        cards_row = Gtk.Box(spacing=12, homogeneous=True)
        self.stat_value_lbls: dict[str, Gtk.Label] = {}
        for key, label in (
            ("total_keys", "累计按键次数"),
            ("total_voice", "累计语音时长"),
            ("week_keys", "本周按键"),
            ("longest_voice", "最长单次语音"),
        ):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            card.get_style_context().add_class("card")
            val = Gtk.Label(label="0")
            val.get_style_context().add_class("stat-value")
            val.set_xalign(0.0)
            lb = Gtk.Label(label=label)
            lb.get_style_context().add_class("stat-label")
            lb.set_xalign(0.0)
            card.pack_start(val, False, False, 0)
            card.pack_start(lb, False, False, 0)
            cards_row.pack_start(card, True, True, 0)
            self.stat_value_lbls[key] = val
        page.pack_start(cards_row, False, False, 0)

        # 下两列: 排行榜 + 图表/单次排行
        bottom = Gtk.Box(spacing=12)
        rank_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        rank_card.get_style_context().add_class("card")
        rank_card.set_size_request(400, -1)
        rt = Gtk.Label(label="排行榜")
        rt.get_style_context().add_class("card-title")
        rt.set_xalign(0.0)
        rank_card.pack_start(rt, False, False, 0)
        sub1 = Gtk.Label(label="常用快捷键 / 动作")
        sub1.get_style_context().add_class("hint")
        sub1.set_xalign(0.0)
        rank_card.pack_start(sub1, False, False, 0)
        self.action_rank_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        rank_card.pack_start(self.action_rank_box, False, False, 0)
        sub2 = Gtk.Label(label="实体按键排行")
        sub2.get_style_context().add_class("hint")
        sub2.set_xalign(0.0)
        rank_card.pack_start(sub2, False, False, 6)
        self.key_rank_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        rank_card.pack_start(self.key_rank_box, False, False, 0)

        right_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        chart_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        chart_card.get_style_context().add_class("card")
        ct = Gtk.Label(label="最近 14 天语音时长")
        ct.get_style_context().add_class("card-title")
        ct.set_xalign(0.0)
        chart_card.pack_start(ct, False, False, 0)
        self.chart = BarChart()
        chart_card.pack_start(self.chart, True, True, 0)
        right_col.pack_start(chart_card, False, False, 0)

        sess_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        sess_card.get_style_context().add_class("card")
        st = Gtk.Label(label="单次语音时长排行")
        st.get_style_context().add_class("card-title")
        st.set_xalign(0.0)
        sess_card.pack_start(st, False, False, 0)
        self.session_rank_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        sess_card.pack_start(self.session_rank_box, False, False, 0)
        right_col.pack_start(sess_card, False, False, 0)

        bottom.pack_start(rank_card, False, False, 0)
        bottom.pack_start(right_col, True, True, 0)
        page.pack_start(_scrolled(bottom), True, True, 0)
        return page

    def _refresh_center(self) -> None:
        if not hasattr(self, "stat_value_lbls"):
            return
        summ = usage.summarize_usage()
        self.stat_value_lbls["total_keys"].set_text(str(summ["total_key_presses"]))
        self.stat_value_lbls["total_voice"].set_text(usage.format_duration(summ["total_voice_seconds"]))
        self.stat_value_lbls["week_keys"].set_text(str(summ["week_key_presses"]))
        self.stat_value_lbls["longest_voice"].set_text(usage.format_hms(summ["longest_voice_seconds"]))

        _clear_box(self.action_rank_box)
        if not summ["top_actions"]:
            hint = Gtk.Label(label="暂无数据")
            hint.get_style_context().add_class("hint")
            hint.set_xalign(0.0)
            self.action_rank_box.pack_start(hint, False, False, 0)
        for i, (name, cnt) in enumerate(summ["top_actions"], 1):
            self.action_rank_box.pack_start(self._rank_row(i, name, cnt), False, False, 0)

        _clear_box(self.key_rank_box)
        if not summ["top_keys"]:
            hint = Gtk.Label(label="暂无数据")
            hint.get_style_context().add_class("hint")
            hint.set_xalign(0.0)
            self.key_rank_box.pack_start(hint, False, False, 0)
        for i, (key, cnt) in enumerate(summ["top_keys"], 1):
            self.key_rank_box.pack_start(
                self._rank_row(i, KEY_LABELS.get(key, key), cnt), False, False, 0)

        self.chart.set_data([
            {"label": d["label"], "value": d["voice_seconds"]} for d in summ["last14"]
        ])

        _clear_box(self.session_rank_box)
        if not summ["top_sessions"]:
            hint = Gtk.Label(label="暂无语音记录")
            hint.get_style_context().add_class("hint")
            hint.set_xalign(0.0)
            self.session_rank_box.pack_start(hint, False, False, 0)
        for i, s in enumerate(summ["top_sessions"], 1):
            row = Gtk.Box(spacing=10)
            num = Gtk.Label(label=str(i))
            num.get_style_context().add_class("rank-num")
            num.set_size_request(18, -1)
            dur = Gtk.Label(label=usage.format_hms(float(s.get("seconds", 0.0))))
            dur.set_size_request(72, -1)
            dur.set_xalign(0.0)
            app = Gtk.Label(label=str(s.get("app", "未知应用")))
            app.set_xalign(0.0)
            app.set_hexpand(True)
            ts = Gtk.Label(label=str(s.get("ts", "")))
            ts.get_style_context().add_class("hint")
            row.pack_start(num, False, False, 0)
            row.pack_start(dur, False, False, 0)
            row.pack_start(app, True, True, 0)
            row.pack_start(ts, False, False, 0)
            self.session_rank_box.pack_start(row, False, False, 0)
        self.action_rank_box.show_all()
        self.key_rank_box.show_all()
        self.session_rank_box.show_all()

    @staticmethod
    def _rank_row(rank: int, name: str, count: int) -> Gtk.Widget:
        row = Gtk.Box(spacing=10)
        row.get_style_context().add_class("rank-row")
        num = Gtk.Label(label=str(rank))
        num.get_style_context().add_class("rank-num")
        num.set_size_request(20, -1)
        nm = Gtk.Label(label=name)
        nm.get_style_context().add_class("rank-name")
        nm.set_xalign(0.0)
        nm.set_ellipsize(Pango.EllipsizeMode.END)
        nm.set_hexpand(True)
        cnt = Gtk.Label(label=f"{count} 次")
        cnt.get_style_context().add_class("rank-count")
        row.pack_start(num, False, False, 0)
        row.pack_start(nm, True, True, 0)
        row.pack_start(cnt, False, False, 0)
        return row

    # ── 实时心跳刷新 ─────────────────────────────────────────────────────
    def _on_tick(self) -> bool:
        try:
            page = self.stack.get_visible_child_name()
            st = read_status()
            # 侧栏状态点
            if st.get("ble_connected"):
                bat = st.get("battery")
                self.sidebar_status.set_text(
                    f"● 已连接{f'  {bat}%' if bat is not None else ''}")
                ctx = self.sidebar_status.get_style_context()
                ctx.remove_class("chip-amber")
                ctx.add_class("chip-green")
            else:
                self.sidebar_status.set_text("● 等待连接")
                ctx = self.sidebar_status.get_style_context()
                ctx.remove_class("chip-green")
                ctx.add_class("chip-amber")
            if page == "conn":
                self._refresh_conn()
            elif page == "center":
                self._refresh_center()
            elif page == "settings":
                self._refresh_settings()
        except Exception as exc:  # noqa: BLE001
            log.debug("tick error: %s", exc)
        return True


# ── 动作编辑对话框 ────────────────────────────────────────────────────────
class ActionDialog(Gtk.Dialog):
    """动作选择器: 按功能命名的动作清单。

    支持分类筛选、关键词搜索、单击即应用; 保留「自定义快捷键(可录制) /
    自定义应用 / 自定义常用语」入口。
    """

    def __init__(self, parent, current: Action | None, store: ProfileStore | None = None) -> None:
        super().__init__(title="选择动作", transient_for=parent, modal=True)
        self.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                         Gtk.STOCK_OK, Gtk.ResponseType.OK)
        self.set_default_size(620, 600)
        self.set_size_request(520, 460)
        self.result: Action = current if current is not None else Action.disabled()
        self.store = store
        self._current = current
        self._pending: Action | None = None
        self._special_kind = ""
        self._groups = build_catalog(store)

        box = self.get_content_area()
        box.set_spacing(8)
        box.set_margin_top(10)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_margin_bottom(8)

        cur_text = current.display() if (current and current.kind != "disabled") else "无动作"
        cur_lbl = Gtk.Label()
        cur_lbl.set_markup(
            f"<span foreground='#7b818a'>当前动作：{GLib.markup_escape_text(cur_text)}"
            f"  ·  点选下面的功能名即可直接应用</span>")
        cur_lbl.set_xalign(0.0)
        box.pack_start(cur_lbl, False, False, 0)

        top_row = Gtk.Box(spacing=8)
        self.search_entry = Gtk.Entry()
        self.search_entry.set_placeholder_text("搜索功能（如 查找 / 翻页 / 复制 / ZCode / 常用语）")
        self.search_entry.connect("changed", lambda *_a: self._rebuild_list())
        top_row.pack_start(self.search_entry, True, True, 0)
        self.group_combo = Gtk.ComboBoxText()
        self.group_combo.append("all", "全部分类")
        for grp in self._groups:
            self.group_combo.append(grp.key, grp.label)
        self.group_combo.set_active_id("all")
        self.group_combo.connect("changed", lambda *_a: self._rebuild_list())
        top_row.pack_start(self.group_combo, False, False, 0)
        box.pack_start(top_row, False, False, 0)

        self.list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.pack_start(_scrolled(self.list_box), True, True, 0)

        # 自定义输入面板 (点击特殊项后显示)
        self.special_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.special_hint = Gtk.Label()
        self.special_hint.set_xalign(0.0)
        self.special_hint.set_line_wrap(True)
        self.special_entry = Gtk.Entry()
        self.special_btn_row = Gtk.Box(spacing=8)
        self.special_btn_record = Gtk.Button(label="录制")
        self.special_btn_record.connect("clicked", self._on_record_special)
        self.special_btn_row.pack_start(self.special_entry, True, True, 0)
        self.special_btn_row.pack_start(self.special_btn_record, False, False, 0)
        self.special_box.pack_start(self.special_hint, False, False, 0)
        self.special_box.pack_start(self.special_btn_row, False, False, 0)
        self.special_box.set_no_show_all(True)
        box.pack_start(self.special_box, False, False, 0)

        self.connect("response", self._on_response)
        self._rebuild_list()
        self.show_all()
        self._ok_btn = self.get_widget_for_response(Gtk.ResponseType.OK)
        if self._ok_btn is not None:
            self._ok_btn.set_sensitive(False)

    def _rebuild_list(self) -> None:
        if not hasattr(self, "list_box"):
            return
        _clear_box(self.list_box)
        query = self.search_entry.get_text().strip().lower()
        only_group = self.group_combo.get_active_id() if hasattr(self, "group_combo") else "all"
        shown = 0
        for grp in self._groups:
            if only_group not in (None, "all") and grp.key != only_group:
                continue
            items: list[CatalogItem] = []
            for it in grp.items:
                hay = (it.label + " " + it.hint + " " + grp.label).lower()
                if query and query not in hay:
                    continue
                items.append(it)
            if not items:
                continue
            header = Gtk.Label()
            header.set_markup(f"<b>{GLib.markup_escape_text(grp.label)}</b>")
            header.set_xalign(0.0)
            header.get_style_context().add_class("card-sub")
            self.list_box.pack_start(header, False, False, 4)
            for it in items:
                btn = Gtk.Button()
                btn.get_style_context().add_class("action-row")
                btn.set_relief(Gtk.ReliefStyle.NONE)
                hb = Gtk.Box(spacing=10)
                lbl = Gtk.Label(label=it.label)
                lbl.set_xalign(0.0)
                lbl.set_hexpand(True)
                lbl.get_style_context().add_class("action-row-name")
                hb.pack_start(lbl, True, True, 0)
                if it.hint:
                    hl = Gtk.Label(label=it.hint)
                    hl.set_xalign(1.0)
                    hl.get_style_context().add_class("hint-small")
                    hl.set_ellipsize(Pango.EllipsizeMode.END)
                    hl.set_max_width_chars(34)
                    hb.pack_end(hl, False, False, 0)
                btn.add(hb)
                btn.connect("clicked", self._on_item_clicked, it)
                self.list_box.pack_start(btn, False, False, 0)
                shown += 1
        if shown == 0:
            none = Gtk.Label(label="没有匹配的动作，换个关键词或分类试试。")
            none.get_style_context().add_class("hint")
            none.set_xalign(0.0)
            self.list_box.pack_start(none, False, False, 8)
        self.list_box.show_all()

    def _on_item_clicked(self, _btn, item: CatalogItem) -> None:
        if item.action is not None:
            self._pending = item.action
            self.response(Gtk.ResponseType.OK)
            return
        self._special_kind = item.special or ""
        self.special_box.set_no_show_all(False)
        self.special_box.show_all()
        self.special_entry.set_text("")
        if self._special_kind == "custom_shortcut":
            self.special_hint.set_markup(
                "<span foreground='#b7bdc6'>自定义快捷键：输入 xdotool 语法"
                "（如 ctrl+shift+p / Return / alt+Tab），或点「录制」直接按键盘组合。</span>")
            self.special_entry.set_placeholder_text("如 ctrl+shift+p / Return / alt+Tab")
            self.special_btn_record.set_visible(True)
        elif self._special_kind == "custom_app":
            self.special_hint.set_markup(
                "<span foreground='#b7bdc6'>自定义应用：输入窗口类名 WM_CLASS"
                "（如 zcode / code / google-chrome）或可执行程序名。</span>")
            self.special_entry.set_placeholder_text("WM_CLASS 或程序名")
            self.special_btn_record.set_visible(False)
        elif self._special_kind == "custom_phrase":
            self.special_hint.set_markup(
                "<span foreground='#b7bdc6'>自定义常用语：输入要粘贴上屏的文字。</span>")
            self.special_entry.set_placeholder_text("要输入的文字")
            self.special_btn_record.set_visible(False)
        if self._ok_btn is not None:
            self._ok_btn.set_sensitive(True)
        self.special_entry.grab_focus()

    def _on_record_special(self, _btn) -> None:
        recorder = Gtk.Dialog(title="请按键盘组合键…", transient_for=self, modal=True)
        recorder.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL)
        recorder.set_default_size(340, 100)
        lbl = Gtk.Label(label="按下组合键（如 Ctrl+Shift+P），按下后自动填充")
        recorder.get_content_area().add(lbl)
        recorder.show_all()
        captured: list[str] = []
        mods_only = {"Control_L", "Control_R", "Shift_L", "Shift_R",
                     "Alt_L", "Alt_R", "Super_L", "Super_R", "Meta_L", "Meta_R"}

        def on_key(_widget, event):
            if event.type == Gdk.EventType.KEY_RELEASE:
                return False
            parts = []
            if event.state & Gdk.ModifierType.CONTROL_MASK:
                parts.append("ctrl")
            if event.state & Gdk.ModifierType.SHIFT_MASK:
                parts.append("shift")
            if event.state & Gdk.ModifierType.MOD1_MASK:
                parts.append("alt")
            if event.state & Gdk.ModifierType.SUPER_MASK:
                parts.append("super")
            keyname = Gdk.keyval_name(event.keyval)
            if keyname and keyname not in mods_only:
                if len(keyname) == 1:
                    keyname = keyname.lower()
                parts.append(keyname)
                captured.append("+".join(parts))
                recorder.response(Gtk.ResponseType.CANCEL)
                return True
            return False

        recorder.connect("key-press-event", on_key)
        recorder.run()
        if captured:
            self.special_entry.set_text(captured[-1])
        recorder.destroy()

    def _on_response(self, dialog, response_id):
        if response_id != Gtk.ResponseType.OK:
            return
        if self._pending is not None:
            self.result = self._pending
            return
        if self._special_kind == "custom_shortcut":
            keys = self.special_entry.get_text().strip()
            if keys:
                self.result = Action.shortcut(keys)
        elif self._special_kind == "custom_app":
            wm = self.special_entry.get_text().strip()
            if wm:
                self.result = Action.app(wm)
        elif self._special_kind == "custom_phrase":
            text = self.special_entry.get_text().strip()
            if text:
                self.result = Action.phrase(text)


class MacroDialog(Gtk.Dialog):
    def __init__(self, parent, macro: dict, store: ProfileStore) -> None:
        super().__init__(title="编辑组合动作", transient_for=parent, modal=True)
        self.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                         Gtk.STOCK_OK, Gtk.ResponseType.OK)
        self.set_default_size(560, 420)
        self.store = store
        self.result: dict | None = None
        self.steps: list[dict] = [dict(s) for s in (macro.get("steps") or [])]
        box = self.get_content_area()
        box.set_spacing(8)
        box.set_margin_top(10)
        box.set_margin_start(10)
        box.set_margin_end(10)

        name_row = Gtk.Box(spacing=8)
        name_row.pack_start(Gtk.Label(label="名称"), False, False, 0)
        self.name_entry = Gtk.Entry()
        self.name_entry.set_text(str(macro.get("name", "")))
        self.name_entry.set_placeholder_text("组合动作名称")
        name_row.pack_start(self.name_entry, True, True, 0)
        box.pack_start(name_row, False, False, 0)

        self.steps_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.pack_start(_scrolled(self.steps_box), True, True, 0)

        btn_add = Gtk.Button(label="＋ 添加步骤")
        btn_add.connect("clicked", self._on_add_step)
        box.pack_start(btn_add, False, False, 0)
        self._rebuild_steps()
        self.connect("response", self._on_response)
        self.show_all()

    def _rebuild_steps(self) -> None:
        _clear_box(self.steps_box)
        if not self.steps:
            lbl = Gtk.Label(label="还没有步骤，点击下方「添加步骤」")
            lbl.get_style_context().add_class("hint")
            lbl.set_xalign(0.0)
            self.steps_box.pack_start(lbl, False, False, 0)
        for i, step in enumerate(self.steps):
            act = Action.from_dict(step)
            row = Gtk.Box(spacing=8)
            num = Gtk.Label(label=f"{i + 1}.")
            num.set_size_request(20, -1)
            desc = Gtk.Label(label=act.display())
            desc.set_xalign(0.0)
            desc.set_ellipsize(Pango.EllipsizeMode.END)
            desc.set_hexpand(True)
            delay_lbl = Gtk.Label(label="延迟ms")
            delay_lbl.get_style_context().add_class("hint")
            spin = Gtk.SpinButton.new_with_range(0, 5000, 50)
            spin.set_value(float(step.get("meta", {}).get("delay_ms", 80)))
            spin.connect("value-changed", self._on_delay_changed, i)
            b_edit = Gtk.Button(label="编辑")
            b_edit.connect("clicked", self._on_edit_step, i)
            b_del = Gtk.Button(label="✕")
            b_del.connect("clicked", self._on_del_step, i)
            row.pack_start(num, False, False, 0)
            row.pack_start(desc, True, True, 0)
            row.pack_start(delay_lbl, False, False, 0)
            row.pack_start(spin, False, False, 0)
            row.pack_start(b_edit, False, False, 0)
            row.pack_start(b_del, False, False, 0)
            self.steps_box.pack_start(row, False, False, 0)
        self.steps_box.show_all()

    def _on_delay_changed(self, spin: Gtk.SpinButton, idx: int) -> None:
        if 0 <= idx < len(self.steps):
            meta = dict(self.steps[idx].get("meta", {}))
            meta["delay_ms"] = int(spin.get_value())
            self.steps[idx]["meta"] = meta

    def _on_add_step(self, _btn) -> None:
        dlg = ActionDialog(self, None, store=self.store)
        if dlg.run() == Gtk.ResponseType.OK and dlg.result.kind != "disabled":
            d = dlg.result.to_dict()
            d.setdefault("meta", {})["delay_ms"] = 80
            self.steps.append(d)
            self._rebuild_steps()
        dlg.destroy()

    def _on_edit_step(self, _btn, idx: int) -> None:
        if not (0 <= idx < len(self.steps)):
            return
        dlg = ActionDialog(self, Action.from_dict(self.steps[idx]), store=self.store)
        if dlg.run() == Gtk.ResponseType.OK:
            d = dlg.result.to_dict()
            d.setdefault("meta", {})["delay_ms"] = int(self.steps[idx].get("meta", {}).get("delay_ms", 80))
            self.steps[idx] = d
            self._rebuild_steps()
        dlg.destroy()

    def _on_del_step(self, _btn, idx: int) -> None:
        if 0 <= idx < len(self.steps):
            self.steps.pop(idx)
            self._rebuild_steps()

    def _on_response(self, _dialog, response_id):
        if response_id == Gtk.ResponseType.OK:
            name = self.name_entry.get_text().strip() or "未命名组合"
            self.result = {"name": name, "steps": self.steps}


def main(initial_page: str = "keys") -> int:
    logging.basicConfig(level=logging.INFO, stream=sys.stdout)
    GLib.set_prgname("sayall-linux")
    GLib.set_application_name("SayAll-Linux")
    app = SettingsApp(initial_page=initial_page)  # noqa: F841 (保持引用直到 Gtk.main 退出)
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
