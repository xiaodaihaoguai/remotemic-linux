"""图标资源与小米蓝牙遥控器 2 Pro (RC003) 实物图渲染。

遥控器实物图来源: 无线麦 SayAll 开源仓库 (HD838A/remote-mic-app, GPL-3.0)
`Resources/RC003-remote-photo.png` (1024x1536 透明底), 已裁剪透明边距存为
`assets/rc003_remote.png` (362x1449)。下方 `_PHOTO_ANCHORS` 为实测 13 键像素锚点,
用于按压高亮、点击命中与「按键映射」页的贝塞尔引线。

应用图标由 Cairo 矢量绘制 (深色圆角 + 遥控器剪影 + 蓝色声波)。
"""
from __future__ import annotations

import math
from pathlib import Path

import cairo

PROJECT_ROOT = Path(__file__).resolve().parents[3]
ICON_SVG_PATH = PROJECT_ROOT / "assets" / "sayall-linux.svg"
ICON_PNG_PATH = Path.home() / ".local" / "share" / "icons" / "hicolor" / "256x256" / "apps" / "sayall-linux.png"
REMOTE_PHOTO_PATH = PROJECT_ROOT / "assets" / "rc003_remote.png"

# 裁剪后的实物图尺寸
PHOTO_W = 362.0
PHOTO_H = 1449.0

# 13 键在实物图上的像素锚点: key -> (cx, cy, rx, ry)
_PHOTO_ANCHORS: dict[str, tuple[float, float, float, float]] = {
    "power": (89.0, 89.5, 42.0, 42.0),
    "voice": (272.5, 90.0, 42.0, 42.0),
    "ok": (181.0, 306.0, 72.0, 72.0),
    "up": (181.0, 200.0, 52.0, 46.0),
    "down": (181.0, 412.0, 52.0, 46.0),
    "left": (76.0, 306.0, 46.0, 52.0),
    "right": (286.0, 306.0, 46.0, 52.0),
    "back": (107.5, 522.5, 60.0, 60.0),
    "volume_up": (253.5, 527.0, 60.0, 62.0),
    "volume_down": (253.5, 652.0, 60.0, 62.0),
    "home": (107.5, 656.0, 60.0, 60.0),
    "menu": (108.0, 790.5, 60.0, 60.0),
    "tv": (253.0, 791.5, 60.0, 60.0),
}

_remote_surface_cache: cairo.ImageSurface | None = None


def _rounded_rect(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    r = min(r, w / 2.0, h / 2.0)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def render_app_icon_png(path: Path = ICON_PNG_PATH, size: int = 256) -> Path:
    """渲染高清晰深色圆角应用图标 (科技蓝麦克风遥控器)。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    cr = cairo.Context(surf)
    s = size / 256.0
    cr.scale(s, s)

    # 圆角深色背景 + 顶部微弱蓝光渐变
    _rounded_rect(cr, 8, 8, 240, 240, 52)
    bg = cairo.LinearGradient(0, 8, 0, 248)
    bg.add_color_stop_rgb(0.0, 0.14, 0.19, 0.28)
    bg.add_color_stop_rgb(0.55, 0.10, 0.12, 0.16)
    bg.add_color_stop_rgb(1.0, 0.07, 0.09, 0.12)
    cr.set_source(bg)
    cr.fill_preserve()
    cr.set_source_rgba(0.32, 0.58, 1.0, 0.32)
    cr.set_line_width(3.0)
    cr.stroke()

    # 中心迷你遥控器剪影 (银白渐变)
    _rounded_rect(cr, 90, 44, 76, 168, 34)
    rg = cairo.LinearGradient(90, 44, 166, 212)
    rg.add_color_stop_rgb(0.0, 0.90, 0.93, 0.98)
    rg.add_color_stop_rgb(0.5, 0.68, 0.74, 0.82)
    rg.add_color_stop_rgb(1.0, 0.48, 0.53, 0.60)
    cr.set_source(rg)
    cr.fill()

    # 语音麦克风高亮蓝点 + 声波弧
    cr.set_source_rgb(0.23, 0.56, 1.0)
    cr.arc(128, 72, 11, 0, 2 * math.pi)
    cr.fill()
    cr.set_source_rgb(0.11, 0.14, 0.19)
    cr.arc(128, 72, 5.5, 0, 2 * math.pi)
    cr.fill()

    # 方向环 + OK
    cr.set_source_rgb(0.14, 0.16, 0.21)
    cr.arc(128, 118, 25, 0, 2 * math.pi)
    cr.fill()
    cr.set_source_rgb(0.28, 0.32, 0.39)
    cr.arc(128, 118, 13, 0, 2 * math.pi)
    cr.fill()

    # 底部 4 键点缀
    cr.set_source_rgb(0.16, 0.18, 0.23)
    for (bx, by, br) in [(111, 158, 9), (145, 158, 9), (111, 182, 9), (145, 182, 9)]:
        cr.arc(bx, by, br, 0, 2 * math.pi)
        cr.fill()

    # 两侧蓝色语音声波弧线
    cr.set_source_rgba(0.35, 0.65, 1.0, 0.9)
    cr.set_line_width(5.5)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    for side in (-1, 1):
        for rad in (28, 44):
            a0 = (-0.52 if side == 1 else math.pi - 0.52)
            a1 = (0.52 if side == 1 else math.pi + 0.52)
            cr.new_sub_path()
            cr.arc(128, 72, rad, a0, a1)
            cr.stroke()

    surf.write_to_png(str(path))
    return path


def load_remote_surface() -> cairo.ImageSurface | None:
    """加载 RC003 实物图 Cairo Surface (缓存)。"""
    global _remote_surface_cache
    if _remote_surface_cache is not None:
        return _remote_surface_cache
    if not REMOTE_PHOTO_PATH.exists():
        return None
    try:
        _remote_surface_cache = cairo.ImageSurface.create_from_png(str(REMOTE_PHOTO_PATH))
        return _remote_surface_cache
    except Exception:  # noqa: BLE001
        return None


def draw_rc003_remote(
    cr: cairo.Context,
    cx: float,
    cy: float,
    width: float,
    height: float,
    selected: str = "",
    dark_mode: bool = True,
) -> dict[str, tuple[float, float, float, float]]:
    """在 Cairo 绘制 RC003 实物图 (保持宽高比居中适配 box), 并高亮选中按键。

    返回 dict[logical_key] = (cx, cy, rx, ry) — 绝对坐标, 用于点击命中与连线。
    """
    surf = load_remote_surface()
    scale = min(width / PHOTO_W, height / PHOTO_H)
    dw = PHOTO_W * scale
    dh = PHOTO_H * scale
    x0 = cx - dw / 2.0
    y0 = cy - dh / 2.0

    # 柔和投影
    cr.save()
    _rounded_rect(cr, x0 + 2, y0 + 6, dw, dh, 14 * scale + 4)
    sh = cairo.LinearGradient(0, y0 + dh - 40, 0, y0 + dh + 14)
    sh.add_color_stop_rgba(0.0, 0.0, 0.0, 0.0, 0.0)
    sh.add_color_stop_rgba(1.0, 0.0, 0.0, 0.0, 0.40)
    cr.set_source(sh)
    cr.fill()
    cr.restore()

    if surf is not None:
        cr.save()
        cr.translate(x0, y0)
        cr.scale(scale, scale)
        cr.set_source_surface(surf, 0, 0)
        try:
            cr.get_source().set_filter(cairo.FILTER_GOOD)
        except Exception:  # noqa: BLE001
            pass
        cr.paint()
        cr.restore()
    else:
        # 兜底: 实物图缺失时画一个简化的银色机身占位
        _rounded_rect(cr, x0, y0, dw, dh, 14 * scale + 4)
        cr.set_source_rgb(0.78, 0.80, 0.82)
        cr.fill()

    anchors: dict[str, tuple[float, float, float, float]] = {}
    for key, (px, py, prx, pry) in _PHOTO_ANCHORS.items():
        ax = x0 + px * scale
        ay = y0 + py * scale
        rx = prx * scale
        ry = pry * scale
        anchors[key] = (ax, ay, rx, ry)

    # 高亮选中按键: 蓝色描边 + 柔和光晕
    if selected and selected in anchors:
        ax, ay, rx, ry = anchors[selected]
        cr.save()
        cr.translate(ax, ay)
        cr.scale(rx * 1.12, ry * 1.12)
        cr.arc(0, 0, 1, 0, 2 * math.pi)
        cr.restore()
        cr.set_source_rgba(0.31, 0.62, 1.0, 0.22)
        cr.fill_preserve()
        cr.set_source_rgba(0.35, 0.66, 1.0, 0.98)
        cr.set_line_width(3.0)
        cr.stroke()
        cr.arc(ax, ay, 3.0, 0, 2 * math.pi)
        cr.set_source_rgba(0.88, 0.95, 1.0, 0.95)
        cr.fill()

    return anchors
