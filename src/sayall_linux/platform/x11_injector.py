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


def activate_window_by_class(wm_class: str) -> bool:
    """按 WM_CLASS 唤起已有窗口 (快速切换器用)。"""
    out = _run(["xdotool", "search", "--class", wm_class])
    if not out:
        return False
    for wid in out.splitlines():
        if _run(["xdotool", "windowactivate", wid]):
            return True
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


def list_running_classes() -> list[str]:
    """枚举当前 X11 顶层窗口的 WM_CLASS (小写去重, 保持窗口顺序)。"""
    try:
        dpy = _x_display()
        root = dpy.screen().root
        tree = root.query_tree()
        out: list[str] = []
        seen: set[str] = set()
        for win in tree.children:
            try:
                wm = win.get_wm_class()
            except Exception:  # noqa: BLE001
                continue
            if not wm:
                continue
            cls = (wm[1] or wm[0] or "").strip().lower()
            if not cls or cls in seen:
                continue
            seen.add(cls)
            out.append(cls)
        return out
    except Exception:  # noqa: BLE001
        return []
