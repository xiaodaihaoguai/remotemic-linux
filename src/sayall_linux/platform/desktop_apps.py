"""桌面快捷启动栏 (Ubuntu Dock) 固定应用读取与启动。

对标用户需求: 「快速切换应用」直接使用桌面快捷启动栏里的应用 —
读取 org.gnome.shell favorite-apps (GNOME 42 Ubuntu Dock), 解析对应
.desktop 得到显示名/图标/窗口类; 提供 gtk-launch 启动。
"""
from __future__ import annotations

import ast
import logging
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)

_DESKTOP_DIRS = [
    Path.home() / ".local" / "share" / "applications",
    Path("/usr/share/applications"),
    Path("/var/lib/snapd/desktop/applications"),
]

_cache: tuple[float, list[dict[str, Any]]] = (0.0, [])


def _parse_desktop(path: Path) -> Optional[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    name = None
    icon = None
    wm_class = None
    exec_first = None
    in_entry = False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            in_entry = (line == "[Desktop Entry]")
            continue
        if not in_entry:
            continue
        if line.startswith("Name[") and name is None:
            name = line.split("=", 1)[1].strip()
        elif line.startswith("Name=") and name is None:
            name = line.split("=", 1)[1].strip()
        elif line.startswith("Icon="):
            icon = line[5:].strip()
        elif line.startswith("StartupWMClass="):
            wm_class = line[15:].strip().lower()
        elif line.startswith("Exec=") and exec_first is None:
            exec_first = line[5:].strip().split()[0].strip('"')
    if not name:
        return None
    # WM_CLASS 猜测: StartupWMClass > Exec 程序名 > 文件名主干
    if not wm_class:
        if exec_first:
            wm_class = os.path.basename(exec_first).lower()
            if wm_class.endswith(".appimage"):
                wm_class = wm_class[:-9]
        else:
            wm_class = path.stem.lower()
    return {"name": name, "icon": icon or "", "wm_class": wm_class}


def _find_desktop(desktop_id: str) -> Optional[Path]:
    d = Path(desktop_id)
    if d.is_absolute() and d.exists():
        return d
    for base in _DESKTOP_DIRS:
        cand = base / desktop_id
        if cand.exists():
            return cand
    return None


def favorite_apps(force: bool = False) -> list[dict[str, Any]]:
    """读取快捷启动栏固定应用: [{id, name, icon, wm_class}] (30s 缓存)。"""
    global _cache
    now = time.monotonic()
    if not force and _cache[1] and now - _cache[0] < 30.0:
        return list(_cache[1])
    apps: list[dict[str, Any]] = []
    try:
        out = subprocess.run(
            ["gsettings", "get", "org.gnome.shell", "favorite-apps"],
            capture_output=True, text=True, timeout=5.0).stdout.strip()
        ids = ast.literal_eval(out) if out else []
    except (OSError, subprocess.TimeoutExpired, ValueError, SyntaxError):
        ids = []
    for did in ids:
        path = _find_desktop(str(did))
        if path is None:
            continue
        info = _parse_desktop(path)
        if info is None:
            continue
        info["id"] = str(did)
        apps.append(info)
    _cache = (now, list(apps))
    return list(apps)


def primary_monitor_geometry() -> Optional[dict]:
    """xrandr 主显示器几何 {x,y,w,h} (Ubuntu Dock 默认只显示在主显示器)。"""
    try:
        out = subprocess.run(["xrandr", "--listmonitors"],
                             capture_output=True, text=True, timeout=5.0).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in out.splitlines():
        m = re.search(r"\+\*([\w-]+)\s+(\d+)/\d+x(\d+)/\d+\+(\d+)\+(\d+)", line)
        if m:
            return {"x": int(m.group(4)), "y": int(m.group(5)),
                    "w": int(m.group(2)), "h": int(m.group(3))}
    for line in out.splitlines():
        m = re.search(r"\+([\w-]+)\s+(\d+)/\d+x(\d+)/\d+\+(\d+)\+(\d+)", line)
        if m:
            return {"x": int(m.group(4)), "y": int(m.group(5)),
                    "w": int(m.group(2)), "h": int(m.group(3))}
    return None


def capture_dock_strip(mon: dict, out_png: str) -> bool:
    """截图主显示器底部 120px (dock 所在区域)。"""
    h = 120
    y = max(0, int(mon["y"]) + int(mon["h"]) - h)
    cmd = ["import", "-window", "root", "-crop",
           f"{int(mon['w'])}x{h}+{int(mon['x'])}+{y}", out_png]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=8.0)
        return res.returncode == 0 and Path(out_png).exists()
    except (OSError, subprocess.TimeoutExpired):
        return False


def detect_dock_icons(png: str, mon: dict) -> list[tuple[int, int]]:
    """从 dock 截图里找出图标中心绝对坐标 [(cx, cy)] (按亮度聚类)。"""
    try:
        from PIL import Image
        im = Image.open(png).convert("RGB")
        w, h = im.size
        strip_y = int(mon["y"]) + int(mon["h"]) - h
        cols: list[int] = []
        for x in range(w):
            bright = 0
            for y in range(34, h - 6):
                r, g, b = im.getpixel((x, y))
                if r + g + b > 560:
                    bright += 1
            if bright >= 5:
                cols.append(x)
        groups: list[list[int]] = []
        for x in cols:
            if groups and x - groups[-1][-1] <= 14:
                groups[-1].append(x)
            else:
                groups.append([x])
        cy = strip_y + h - 42          # 图标中心 ~ 距底 42px (48px 图标)
        centers: list[tuple[int, int]] = []
        for g in groups:
            if 6 <= len(g) <= 110:     # 图标宽度范围, 过滤文字细线/过宽色块
                centers.append((int(mon["x"]) + int(round(sum(g) / len(g))), cy))
        return centers
    except Exception:  # noqa: BLE001
        return []


class DockNav:
    """真实 Ubuntu Dock 的鼠标式导航 (GNOME 42 的 dock 不支持键盘焦点导航)。

    流程: Super 打开概览 (dock 固定在主屏底部) -> 截图识别真实图标位置 ->
    遥控器左右键把指针移到相邻图标 (dock 自身悬停高亮+名称气泡) -> OK 点击。
    """

    @staticmethod
    def prepare(x11_injector) -> Optional[dict]:
        mon = primary_monitor_geometry()
        if not mon:
            return None
        try:
            pointer = x11_injector._pointer_pos()
        except Exception:  # noqa: BLE001
            pointer = None
        tmp = "/tmp/sayall-dock-strip.png"
        x11_injector.send_keys("Super_L")       # 打开概览, dock 必然可见
        time.sleep(1.0)
        if not capture_dock_strip(mon, tmp):
            return None
        icons = detect_dock_icons(tmp, mon)
        if len(icons) < 2:
            log.warning("Dock 图标识别失败 (找到 %d 个)", len(icons))
            return None
        # 第一个图标通常是「显示应用」九宫格按钮, 默认悬停在第一个真实应用上
        idx = 1 if len(icons) > 1 else 0
        x11_injector.move_pointer(int(icons[idx][0]), int(icons[idx][1]))
        time.sleep(0.25)
        return {"mon": mon, "icons": icons, "idx": idx,
                "pointer": pointer, "via_overview": True}


def launch(desktop_id: str) -> bool:
    """启动快捷启动栏里的应用 (gtk-launch 优先, 回退 gio launch)。"""
    try:
        res = subprocess.run(
            ["gtk-launch", desktop_id],
            capture_output=True, timeout=15.0,
            stdin=subprocess.DEVNULL)
        if res.returncode == 0:
            return True
    except (OSError, subprocess.TimeoutExpired):
        pass
    path = _find_desktop(desktop_id)
    if path is not None:
        try:
            res = subprocess.run(
                ["gio", "launch", str(path)],
                capture_output=True, timeout=15.0,
                stdin=subprocess.DEVNULL)
            return res.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            pass
    return False
