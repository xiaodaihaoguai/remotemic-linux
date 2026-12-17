"""X11 窗口感知注入 — 焦点窗口识别 + 剪贴板安全粘贴。

策略 (Ubuntu 22.04 X11, 本机 fcitx 输入法在跑):
  - 文本上屏走剪贴板: 备份当前剪贴板 -> 写入文本 -> 按窗口类型发粘贴键
    (终端 Ctrl+Shift+V, 其余 Ctrl+V) -> 延迟恢复原剪贴板。
  - 快捷键注入走 xdotool key。
  - 窗口类型按 WM_CLASS 判定 (xprop / xdotool getactivewindow)。
"""
from __future__ import annotations

import logging
import subprocess
import threading
import time

log = logging.getLogger(__name__)

_tls = threading.local()


def _x_display():
    """线程本地 python-xlib Display (免 fork, 空闲 CPU 几乎为 0)。"""
    from Xlib import display
    dpy = getattr(_tls, "dpy", None)
    if dpy is None:
        dpy = display.Display()
        _tls.dpy = dpy
    return dpy


def _active_window_class_xlib() -> str:
    from Xlib import X
    dpy = _x_display()
    root = dpy.screen().root
    atom = dpy.intern_atom("_NET_ACTIVE_WINDOW")
    prop = root.get_full_property(atom, X.AnyPropertyType)
    if prop is None or not len(prop.value):
        return ""
    wid = int(prop.value[0])
    if wid == 0:
        return ""
    win = dpy.create_resource_object("window", wid)
    wm = win.get_wm_class()          # (instance, class) 或 None
    if wm:
        return (wm[1] or wm[0] or "").lower()
    return ""

TERMINAL_CLASSES = (
    "gnome-terminal", "alacritty", "kitty", "wezterm", "xterm",
    "uxterm", "tilix", "konsole", "st", "terminator", "xfce4-terminal",
    "foot", "pantheon-terminal", "org.gnome.terminal",
)


def _run(cmd: list[str], timeout: float = 5.0) -> str:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def active_window_class() -> str:
    """当前焦点窗口的 WM_CLASS (小写, 用于方案匹配)。

    快路径: python-xlib 直读根窗口 _NET_ACTIVE_WINDOW (无子进程 fork, 空闲零开销);
    失败时回退 xprop (xdotool 2016 版无 getwindowclassname 命令)。
    """
    try:
        return _active_window_class_xlib()
    except Exception:  # noqa: BLE001
        pass
    wid = _run(["xdotool", "getactivewindow"], timeout=2.0)
    if not wid:
        return ""
    out = _run(["xprop", "-id", wid, "WM_CLASS"], timeout=2.0)
    if not out:
        return ""
    # WM_CLASS(STRING) = "instance", "Class"
    parts = out.split("=", 1)[-1].strip().strip('"').split('", "')
    return parts[-1].lower() if parts else ""


def is_terminal(wm_class: str | None = None) -> bool:
    wm_class = (wm_class or active_window_class()).lower()
    return wm_class in TERMINAL_CLASSES or any(
        t in wm_class for t in ("terminal", "alacritty", "kitty", "wezterm"))


def send_keys(keys: str, delay_ms: int = 12) -> bool:
    """发送按键组合, 如 "ctrl+shift+v" / "Return" / "ctrl+c"。"""
    if not keys:
        return False
    return _run(["xdotool", "key", "--delay", str(delay_ms), keys]) is not None


def send_text_type(text: str) -> bool:
    """直接模拟键入 (仅 ASCII 可靠; 中文请走 paste_text)。"""
    return _run(["xdotool", "type", "--delay", "0", text]) is not None


def paste_text(text: str, restore_delay_ms: float = 200.0,
               terminal: bool | None = None) -> bool:
    """剪贴板安全粘贴: 备份 -> 写入 -> 粘贴 -> 恢复。"""
    if terminal is None:
        terminal = is_terminal()

    # 1. 备份剪贴板 (stdin 方式, 避免 xclip 等待 X selection owner 的坑)
    backup = _clipboard_get()
    # 2. 写入新文本 (xclip 会 fork 守护子进程, 必须用 DEVNULL 避免其继承管道
    #    导致 subprocess.run 卡到超时)
    try:
        proc = subprocess.run(
            ["xclip", "-selection", "clipboard", "-in"],
            input=text.encode("utf-8"),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=5.0,
        )
        if proc.returncode != 0:
            log.warning("xclip 写入失败")
            return False
    except (OSError, subprocess.TimeoutExpired):
        return False
    # 3. 粘贴
    keys = "ctrl+shift+v" if terminal else "ctrl+v"
    send_keys(keys)
    # 4. 延迟恢复原剪贴板
    if restore_delay_ms > 0:
        time.sleep(restore_delay_ms / 1000.0)
    _clipboard_set(backup)
    return True


def _clipboard_get() -> str:
    try:
        proc = subprocess.run(
            ["xclip", "-selection", "clipboard", "-out"],
            capture_output=True, timeout=1.5,
        )
        return proc.stdout.decode("utf-8", errors="replace") if proc.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _clipboard_set(text: str) -> None:
    try:
        subprocess.run(
            ["xclip", "-selection", "clipboard", "-in"],
            input=text.encode("utf-8"),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=3.0,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def _visible_windows_with_class() -> list[tuple[int, str]]:
    """当前可见应用客户窗口 [(window_id, wm_class小写)] (最上层优先)。"""
    return [(int(win.id), cls) for win, _x, _y, _w, _h, cls in _visible_clients()]


def activate_window_by_class(wm_class: str) -> bool:
    """按 WM_CLASS 唤起已有窗口 (优先精确匹配, 其次包含匹配; 避免 code 误中 zcode)。"""
    target = (wm_class or "").strip().lower()
    if not target:
        return False
    wins = _visible_windows_with_class()
    exact = [wid for wid, cls in wins if cls == target]
    partial = [wid for wid, cls in wins if cls != target and target in cls]
    for wid in exact + partial:
        try:
            res = subprocess.run(["xdotool", "windowactivate", str(wid)],
                                 capture_output=True, timeout=2.0)
            if res.returncode == 0:
                return True
        except (OSError, subprocess.TimeoutExpired):
            continue
    return False


def mouse_move_relative(dx: int, dy: int) -> None:
    _run(["xdotool", "mousemove_relative", "--", str(dx), str(dy)], timeout=2.0)


def mouse_click(button: int) -> None:
    _run(["xdotool", "click", str(button)], timeout=2.0)


def mouse_scroll(clicks: int = 5, down: bool = False) -> None:
    """X11 滚轮: button 4=向上, button 5=向下 (不依赖输入框焦点)。"""
    btn = "5" if down else "4"
    _run(["xdotool", "click", "--repeat", str(max(1, clicks)), "--delay", "20", btn], timeout=2.0)


def launch_detached(cmd: list[str]) -> bool:
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return True
    except OSError:
        return False


# ── WM 图标提取 (_NET_WM_ICON → cairo ImageSurface) ───────────────────────
# 保活像素缓冲区 (cairo.ImageSurface.create_for_data 需要底层 buffer 存活)
_ICON_BUFFERS: list[bytes] = []


def _decode_net_wm_icon(prop_value) -> "object | None":
    """解析 _NET_WM_ICON ARGB 数组, 选择合适尺寸帧并转 premultiplied cairo surface。"""
    try:
        import numpy as np
        import cairo
    except Exception:  # noqa: BLE001
        return None
    try:
        arr = np.asarray(prop_value, dtype=np.uint32)
        if arr.size < 3:
            return None
        frames: list[tuple[int, int, np.ndarray]] = []
        i = 0
        n = int(arr.size)
        while i + 2 <= n:
            w = int(arr[i]); h = int(arr[i + 1]); i += 2
            if w <= 0 or h <= 0 or i + w * h > n:
                break
            pixels = arr[i:i + w * h].reshape((h, w))
            frames.append((w, h, pixels))
            i += w * h
        if not frames:
            return None
        # 偏好 48~128 范围内最大的帧; 否则取最接近 64 的帧
        small = [f for f in frames if max(f[0], f[1]) <= 128]
        if small:
            w, h, pixels = max(small, key=lambda f: f[0] * f[1])
        else:
            w, h, pixels = min(frames, key=lambda f: abs(max(f[0], f[1]) - 64))
        if w > 256 or h > 256:   # 极端大图缩放采样代价高时直接降采样 1/4
            step = max(1, max(w, h) // 128)
            pixels = pixels[::step, ::step]
            h, w = pixels.shape
        px = pixels.astype(np.uint32)
        a = (px >> 24) & 0xFF
        r = (px >> 16) & 0xFF
        g = (px >> 8) & 0xFF
        b = px & 0xFF
        af = a.astype(np.float32) / 255.0
        r2 = (r.astype(np.float32) * af + 0.5).astype(np.uint32)
        g2 = (g.astype(np.float32) * af + 0.5).astype(np.uint32)
        b2 = (b.astype(np.float32) * af + 0.5).astype(np.uint32)
        premul = (a << 24) | (r2 << 16) | (g2 << 8) | b2
        buf = bytearray(premul.astype("<u4").tobytes())
        surf = cairo.ImageSurface.create_for_data(buf, cairo.FORMAT_ARGB32, w, h, w * 4)
        _ICON_BUFFERS.append(buf)  # noqa: B023
        return surf
    except Exception:  # noqa: BLE001
        return None




def _visible_clients():
    """枚举当前可见的应用客户窗口 (最上层优先)。

    返回 [(window_obj, root_x, root_y, w, h, wm_class)]。
    部分窗口 (GTK/CSD 等) 会被 WM 外框/容器包一层, 这里最多向下钻 3 层
    找到带 WM_CLASS 的客户窗口, 避免漏掉窗口或点到错误窗口。
    """
    try:
        from Xlib import X
        dpy = _x_display()
        root = dpy.screen().root
        out = []
        seen: set[int] = set()

        def scan(parent, depth: int) -> None:
            try:
                kids = parent.query_tree().children
            except Exception:  # noqa: BLE001
                return
            for ch in reversed(kids):
                if ch.id == root.id or ch.id in seen:
                    continue
                try:
                    if ch.get_attributes().map_state != X.IsViewable:
                        continue
                except Exception:  # noqa: BLE001
                    continue
                try:
                    wm = ch.get_wm_class()
                except Exception:  # noqa: BLE001
                    wm = None
                if wm:
                    cls = (wm[1] or wm[0] or "").strip().lower()
                    if cls:
                        try:
                            g = ch.get_geometry()
                            tr = root.translate_coords(ch, 0, 0)
                            out.append((ch, int(tr.x), int(tr.y),
                                        max(1, int(g.width)), max(1, int(g.height)), cls))
                            seen.add(ch.id)
                        except Exception:  # noqa: BLE001
                            pass
                    continue
                if depth < 3:
                    scan(ch, depth + 1)

        scan(root, 0)
        return out
    except Exception:  # noqa: BLE001
        return []


def list_running_windows(include_icons: bool = False) -> list[dict]:
    """枚举当前 X11 应用窗口 (按 WM_CLASS 小写去重, 最上层优先)。

    返回 [{"cls": str, "icon": cairo.ImageSurface | None}]。
    """
    try:
        from Xlib import X
        dpy = _x_display()
        icon_atom = dpy.intern_atom("_NET_WM_ICON") if include_icons else None
        out: list[dict] = []
        index: dict[str, int] = {}
        for win, _x, _y, _w, _h, cls in _visible_clients():
            icon = None
            if include_icons:
                try:
                    prop = win.get_full_property(icon_atom, X.AnyPropertyType)
                    if prop is not None and getattr(prop, "value", None) is not None:
                        icon = _decode_net_wm_icon(prop.value)
                except Exception:  # noqa: BLE001
                    icon = None
            if cls in index:
                if icon is not None and out[index[cls]]["icon"] is None:
                    out[index[cls]]["icon"] = icon
                continue
            index[cls] = len(out)
            out.append({"cls": cls, "icon": icon})
        return out
    except Exception:  # noqa: BLE001
        return []


def list_running_classes() -> list[str]:
    """枚举当前 X11 顶层窗口的 WM_CLASS (小写去重, 保持窗口顺序)。"""
    return [w["cls"] for w in list_running_windows(include_icons=False)]


def window_at_pointer() -> dict | None:
    """返回当前鼠标指针下方最上层应用窗口的信息 (用于学习输入框/滚动区域)。

    结果: {"cls", "x", "y", "w", "h", "rx", "ry", "px", "py"} — rx/ry 为指针在
    窗口客户区内的归一化坐标 (0..1); 找不到返回 None。
    """
    try:
        dpy = _x_display()
        root = dpy.screen().root
        probe = root.query_pointer()
        px, py = int(probe.root_x), int(probe.root_y)
        for _win, x, y, w, h, cls in _visible_clients():
            if x <= px < x + w and y <= py < y + h:
                return {
                    "cls": cls,
                    "x": x, "y": y, "w": w, "h": h,
                    "rx": round((px - x) / w, 4),
                    "ry": round((py - y) / h, 4),
                    "px": px, "py": py,
                }
        return None
    except Exception:  # noqa: BLE001
        return None


def active_window_info() -> dict | None:
    """当前前台 (激活) 窗口信息: {"id", "cls", "x", "y", "w", "h"}。"""
    try:
        from Xlib import X
        dpy = _x_display()
        root = dpy.screen().root
        atom = dpy.intern_atom("_NET_ACTIVE_WINDOW")
        prop = root.get_full_property(atom, X.AnyPropertyType)
        if prop is None or not len(prop.value):
            return None
        wid = int(prop.value[0])
        if wid == 0:
            return None
        win = dpy.create_resource_object("window", wid)
        wm = win.get_wm_class()
        cls = ""
        if wm:
            cls = (wm[1] or wm[0] or "").strip().lower()
        geom = win.get_geometry()
        tr = root.translate_coords(win, 0, 0)
        return {
            "id": wid, "cls": cls,
            "x": int(tr.x), "y": int(tr.y),
            "w": max(1, int(geom.width)), "h": max(1, int(geom.height)),
        }
    except Exception:  # noqa: BLE001
        return None


def _pointer_pos() -> tuple[int, int]:
    try:
        dpy = _x_display()
        p = dpy.screen().root.query_pointer()
        return int(p.root_x), int(p.root_y)
    except Exception:  # noqa: BLE001
        return 0, 0


def click_window_point(rx: float, ry: float) -> bool:
    """在激活窗口的归一化坐标 (rx, ry) 处点击左键 (聚焦输入框), 随后恢复指针。"""
    info = active_window_info()
    if info is None:
        return False
    px = int(info["x"] + max(0.0, min(1.0, rx)) * info["w"])
    py = int(info["y"] + max(0.0, min(1.0, ry)) * info["h"])
    old_x, old_y = _pointer_pos()
    ok = _run(["xdotool", "mousemove", str(px), str(py), "click", "1"], timeout=2.0) is not None
    _run(["xdotool", "mousemove", str(old_x), str(old_y)], timeout=2.0)
    return ok


def wheel_scroll_at(rx: float, ry: float, ticks: int = 10, down: bool = False) -> bool:
    """在激活窗口归一化坐标 (rx, ry) 处发送滚轮事件 (button 4 上 / 5 下), 随后恢复指针。"""
    info = active_window_info()
    if info is None:
        return False
    px = int(info["x"] + max(0.0, min(1.0, rx)) * info["w"])
    py = int(info["y"] + max(0.0, min(1.0, ry)) * info["h"])
    old_x, old_y = _pointer_pos()
    btn = "5" if down else "4"
    n = max(1, min(1500, int(ticks)))
    _run(["xdotool", "mousemove", str(px), str(py)], timeout=2.0)
    # 让应用 (尤其 Electron/Chromium 类, 如 ZCode) 处理完指针移动并命中滚动区域,
    # 否则立刻发送滚轮/立刻移回指针会被忽略或滚到旧位置。
    time.sleep(0.05)
    remaining = n
    while remaining > 0:
        chunk = min(remaining, 600)
        delay = 12 if n <= 20 else 2
        timeout = 2.0 + chunk * delay / 1000.0 + 2.0
        _run(["xdotool", "click", "--repeat", str(chunk), "--delay", str(delay), btn],
             timeout=timeout)
        remaining -= chunk
        if remaining > 0:
            time.sleep(0.02)
    time.sleep(0.05)
    _run(["xdotool", "mousemove", str(old_x), str(old_y)], timeout=2.0)
    return True


def send_key_event(op: str, key: str) -> bool:
    """发送原始按键事件 (op ∈ keydown/keyup, 用于 Alt+Tab 按住式切换)。"""
    return bool(_run(["xdotool", op, key], timeout=2.0))


def move_pointer(x: int, y: int) -> bool:
    """移动鼠标指针到绝对坐标 (真实 Dock 导航用)。"""
    return bool(_run(["xdotool", "mousemove", str(int(x)), str(int(y))], timeout=2.0))


def click_current_pointer() -> bool:
    """在当前指针位置左键单击。"""
    return bool(_run(["xdotool", "click", "1"], timeout=2.0))


def activate_window_by_wm_class(wm_class: str) -> bool:
    """按 WM_CLASS 激活窗口 (精确/包含匹配)。"""
    return activate_window_by_class(wm_class)
