"""SayAll-Linux CLI: 守护进程、图形界面与诊断工具。"""
from __future__ import annotations

from . import __version__

import argparse
import sys


def _cmd_run(args: argparse.Namespace) -> int:
    from .daemon import main as daemon_main
    return daemon_main()


def _cmd_gui(args: argparse.Namespace) -> int:
    """单实例启动图形设置界面; 后台守护进程未运行时自动拉起。"""
    import os
    from pathlib import Path

    lock_dir = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp")
    lock_path = lock_dir / "sayall-linux-gui.lock"
    lock_file = open(lock_path, "w")  # noqa: SIM115 (需持有至界面退出)
    try:
        import fcntl
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        # 已有实例: 尝试把窗口唤起并提示
        try:
            import subprocess
            subprocess.run(["xdotool", "search", "--class", "sayall-linux", "windowactivate"],
                           capture_output=True, timeout=2)
            subprocess.run(["notify-send", "SayAll-Linux", "设置窗口已在运行"],
                           capture_output=True, timeout=2)
        except Exception:  # noqa: BLE001
            pass
        lock_file.close()
        return 0
    lock_file.write(str(os.getpid()))
    lock_file.flush()

    try:
        from .runtime_state import read_status, start_daemon_detached
        st = read_status()
        if not st.get("running"):
            start_daemon_detached()
    except Exception:  # noqa: BLE001
        pass

    from .ui.settings import main as settings_main
    try:
        return settings_main()
    finally:
        try:
            import fcntl
            fcntl.flock(lock_file, fcntl.LOCK_UN)
        except Exception:  # noqa: BLE001
            pass
        lock_file.close()


def _cmd_settings(args: argparse.Namespace) -> int:
    return _cmd_gui(args)


def _cmd_config(args: argparse.Namespace) -> int:
    from .config import CONFIG_PATH, EXAMPLE_PATH, load_config

    if args.show:
        cfg = load_config()
        import json
        print(json.dumps(cfg.raw, indent=2, ensure_ascii=False))
        return 0
    print(f"配置目录: {CONFIG_PATH.parent}")
    print(f"示例配置: {EXAMPLE_PATH}")
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    """环境自检: 依赖、蓝牙、evdev 权限、xdotool/xclip。"""
    import shutil

    issues = []
    for cmd in ("xdotool", "xclip", "bluetoothctl"):
        if shutil.which(cmd) is None:
            issues.append(f"缺少命令: {cmd} (sudo bash scripts/setup_ubuntu.sh)")
    if issues:
        print("发现问题:")
        for i in issues:
            print(f"  - {i}")
    else:
        print("基础命令齐全 ✓")
    try:
        import evdev
        devs = evdev.list_devices()
        print(f"evdev 可用 ✓ ({len(devs) if devs else 0} 个设备)")
    except Exception as exc:  # noqa: BLE001
        print(f"evdev 不可用: {exc}")
    try:
        import bleak
        print(f"bleak {getattr(bleak, '__version__', '?')} ✓")
    except Exception as exc:  # noqa: BLE001
        print(f"bleak 不可用: {exc}")
    from .runtime_state import read_status
    st = read_status()
    print(f"后台服务: {'运行中 PID ' + str(st.get('pid')) if st.get('running') else '未运行'}")
    print(f"蓝牙连接: {'已连接' if st.get('ble_connected') else '未连接'}")
    return 0


def _cmd_mcp(args: argparse.Namespace) -> int:
    """只读 stdio MCP Server (回眸历史查询)。"""
    from .history.mcp_server import main as mcp_main
    return mcp_main(getattr(args, "token", "") or "")


def _cmd_launcher(args: argparse.Namespace) -> int:
    """安装桌面快捷方式图标 (并可选择开启开机自启动)。"""
    from .runtime_state import install_desktop_shortcuts, set_autostart
    paths = install_desktop_shortcuts()
    for p in paths:
        print(f"已写入: {p}")
    if getattr(args, "autostart", False):
        set_autostart(True)
        print("已开启登录后自动启动后台服务")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="sayall-linux", description="RC003 语音桥接守护进程")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="cmd")
    p_run = sub.add_parser("run", help="启动后台守护进程")
    p_run.set_defaults(func=_cmd_run)
    p_gui = sub.add_parser("gui", help="打开图形设置界面 (自动拉起后台服务, 单实例)")
    p_gui.set_defaults(func=_cmd_gui)
    p_set = sub.add_parser("settings", help="打开设置界面 (同 gui)")
    p_set.set_defaults(func=_cmd_settings)
    p_cfg = sub.add_parser("config", help="配置管理")
    p_cfg.add_argument("--show", action="store_true", help="打印当前配置")
    p_cfg.set_defaults(func=_cmd_config)
    p_doc = sub.add_parser("doctor", help="环境自检")
    p_doc.set_defaults(func=_cmd_doctor)
    p_l = sub.add_parser("install-launcher", help="创建桌面快捷方式图标")
    p_l.add_argument("--autostart", action="store_true", help="同时开启登录后自启动后台服务")
    p_l.set_defaults(func=_cmd_launcher)
    p_mcp = sub.add_parser("mcp", help="只读 stdio MCP 服务 (回眸历史, 供 Agent 调用)")
    p_mcp.add_argument("--token", default="", help="访问令牌 (config.yaml mcp.token 配置时必填)")
    p_mcp.set_defaults(func=_cmd_mcp)

    args = parser.parse_args()
    if not hasattr(args, "func"):
        parser.print_help()
        return 1
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
