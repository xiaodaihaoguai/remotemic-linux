"""后台守护进程状态共享与进程控制 (~/.local/state/sayall-linux/status.json)。

用于:
  - daemon 实时上报蓝牙连接、电量、语音就绪、当前方案、鼠标模式等状态给设置 UI
  - 桌面启动器判断 daemon 是否存活, 没跑时一键拉起
  - 设置页「权限与服务」实时展示并支持一键启动/重启
"""
from __future__ import annotations

import json
import logging
import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

STATE_DIR = Path.home() / ".local" / "state" / "sayall-linux"
STATUS_PATH = STATE_DIR / "status.json"
LOG_PATH = STATE_DIR / "daemon.log"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
VENV_BIN = PROJECT_ROOT / ".venv" / "bin" / "sayall-linux"


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def read_status(path: Path = STATUS_PATH) -> dict[str, Any]:
    base: dict[str, Any] = {
        "running": False,
        "pid": 0,
        "ble_connected": False,
        "voice_ready": False,
        "hid_connected": False,
        "battery": None,
        "model": "RC003",
        "firmware": "",
        "active_profile": "default",
        "active_window": "",
        "mouse_mode": False,
        "custom_mapping_enabled": True,
        "stt_backend": "sensevoice",
        "gain_db": -6.0,
        "updated_at": 0,
    }
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                base.update(raw)
        except (OSError, json.JSONDecodeError):
            pass
    pid = int(base.get("pid", 0))
    # 心跳超过 30 秒或进程不存在 -> 标记未运行
    fresh = (time.time() - float(base.get("updated_at", 0))) < 30.0
    base["running"] = bool(base.get("running")) and _pid_alive(pid) and fresh
    return base


def write_status(updates: dict[str, Any], path: Path = STATUS_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    data.update(updates)
    data["pid"] = os.getpid()
    data["updated_at"] = time.time()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def start_daemon_detached() -> tuple[bool, str]:
    """若后台 daemon 未运行, 以脱离终端方式启动; 返回 (started_new, message)。"""
    st = read_status()
    if st.get("running"):
        return False, f"后台服务已在运行 (PID {st['pid']})"
    cmd = [str(VENV_BIN), "run"] if VENV_BIN.exists() else ["python3", "-m", "sayall_linux.daemon"]
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.setdefault("DISPLAY", ":0")
    with open(LOG_PATH, "ab") as logf:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=logf,
            stderr=logf,
            start_new_session=True,
            env=env,
        )
    return True, f"已启动后台服务 (PID {proc.pid})"


def stop_daemon() -> bool:
    st = read_status()
    pid = int(st.get("pid", 0))
    if pid and _pid_alive(pid):
        try:
            os.kill(pid, signal.SIGTERM)
            return True
        except OSError:
            return False
    return False


def restart_daemon() -> str:
    stop_daemon()
    time.sleep(0.5)
    _, msg = start_daemon_detached()
    return msg


# ── 桌面快捷方式与开机自启动 ──────────────────────────────────────────────
DESKTOP_ENTRY_NAME = "sayall-linux.desktop"


DESKTOP_ICON_PATH = Path.home() / ".local" / "share" / "icons" / "hicolor" / "256x256" / "apps" / "sayall-linux-render.png"


def _desktop_entry_text() -> str:
    icon = DESKTOP_ICON_PATH
    exec_path = str(VENV_BIN) if VENV_BIN.exists() else "python3 -m sayall_linux.cli"
    return f"""[Desktop Entry]
Type=Application
Version=1.0
Name=SayAll 语音遥控
Name[en]=SayAll-Linux
Comment=小米蓝牙语音遥控器 2 Pro 语音输入与按键映射
Exec={exec_path} gui
Icon={icon}
Terminal=false
Categories=Utility;Accessibility;
StartupNotify=true
StartupWMClass=sayall-linux
"""


def install_desktop_shortcuts() -> list[Path]:
    """创建应用菜单项 + 桌面快捷方式图标, 并标记可信。返回写入的文件列表。"""
    # 总是重新渲染多尺寸图标 (保证图标更新后桌面/启动器立即同步)
    try:
        from .ui.artwork import render_app_icon_sizes
        render_app_icon_sizes()
        src = Path.home() / ".local" / "share" / "icons" / "hicolor" / "256x256" / "apps" / "sayall-linux.png"
        if src.exists():
            DESKTOP_ICON_PATH.parent.mkdir(parents=True, exist_ok=True)
            DESKTOP_ICON_PATH.write_bytes(src.read_bytes())
    except Exception as exc:  # noqa: BLE001
        log.warning("渲染图标失败: %s", exc)

    content = _desktop_entry_text()
    written: list[Path] = []

    app_dir = Path.home() / ".local" / "share" / "applications"
    app_dir.mkdir(parents=True, exist_ok=True)
    app_file = app_dir / DESKTOP_ENTRY_NAME
    app_file.write_text(content, encoding="utf-8")
    app_file.chmod(0o755)
    written.append(app_file)

    # 桌面目录 (优先 xdg-user-dir)
    desktop_dir = Path.home() / "Desktop"
    try:
        out = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True,
                             text=True, timeout=3).stdout.strip()
        if out and Path(out).is_dir():
            desktop_dir = Path(out)
    except (OSError, subprocess.TimeoutExpired):
        pass
    if desktop_dir.is_dir():
        desk_file = desktop_dir / DESKTOP_ENTRY_NAME
        desk_file.write_text(content, encoding="utf-8")
        desk_file.chmod(0o755)
        written.append(desk_file)

    # 标记为可信 (GNOME 桌面要求 metadata::trusted 才允许直接双击启动)
    for f in written:
        try:
            subprocess.run(["gio", "set", str(f), "metadata::trusted", "true"],
                           capture_output=True, timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            pass
    return written


def _autostart_path() -> Path:
    return Path.home() / ".config" / "autostart" / "sayall-linux-daemon.desktop"


def set_autostart(enabled: bool) -> None:
    """开启/关闭登录后自动启动后台守护进程。"""
    path = _autostart_path()
    if enabled:
        path.parent.mkdir(parents=True, exist_ok=True)
        exec_path = str(VENV_BIN) if VENV_BIN.exists() else "python3 -m sayall_linux.daemon"
        path.write_text(
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=SayAll-Linux 后台服务\n"
            "Comment=小米蓝牙语音遥控器 2 Pro 语音桥接守护进程\n"
            f"Exec={exec_path} run\n"
            "Terminal=false\n"
            "X-GNOME-Autostart-enabled=true\n"
            "NoDisplay=true\n",
            encoding="utf-8",
        )
        path.chmod(0o755)
    else:
        try:
            path.unlink()
        except OSError:
            pass


# ── systemd 用户服务 ──────────────────────────────────────────────────────
def systemd_unit_path() -> Path:
    return Path.home() / ".config" / "systemd" / "user" / "sayall-linux.service"


def write_systemd_unit() -> Path:
    path = systemd_unit_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    exec_path = str(VENV_BIN) if VENV_BIN.exists() else "python3 -m sayall_linux.daemon"
    display = os.environ.get("DISPLAY", ":0")
    xauth = os.environ.get("XAUTHORITY", "")
    lines = [
        "[Unit]",
        "Description=SayAll-Linux RC003 voice bridge daemon",
        "After=bluetooth.target graphical-session.target",
        "",
        "[Service]",
        "Type=simple",
        f"ExecStart={exec_path} run",
        "Restart=on-failure",
        "RestartSec=3",
        f"Environment=DISPLAY={display}",
    ]
    if xauth:
        lines.append(f"Environment=XAUTHORITY={xauth}")
    lines += ["", "[Install]", "WantedBy=default.target", ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def install_systemd_service() -> tuple[bool, str]:
    """写入并启用 systemd --user 服务 (取代脱离终端启动)。"""
    unit = write_systemd_unit()
    try:
        stop_daemon()
    except Exception:  # noqa: BLE001
        pass
    try:
        subprocess.run(["systemctl", "--user", "daemon-reload"],
                       capture_output=True, text=True, timeout=10)
        res = subprocess.run(["systemctl", "--user", "enable", "--now", "sayall-linux.service"],
                             capture_output=True, text=True, timeout=15)
        if res.returncode == 0:
            return True, f"systemd 用户服务已安装并启动: {unit}"
        err = (res.stderr or res.stdout or "systemctl 调用失败").strip()
        return False, err
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"systemctl 不可用: {exc}"


def systemd_service_active() -> bool:
    try:
        res = subprocess.run(["systemctl", "--user", "is-active", "sayall-linux.service"],
                             capture_output=True, text=True, timeout=5)
        return res.stdout.strip() == "active"
    except (OSError, subprocess.TimeoutExpired):
        return False
