"""SayAll-Linux CLI: 守护进程与诊断工具。"""
from __future__ import annotations

import argparse
import sys


def _cmd_run(args: argparse.Namespace) -> int:
    from .daemon import main as daemon_main
    return daemon_main()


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
        print(f"bleak {bleak.__version__} ✓")
    except Exception as exc:  # noqa: BLE001
        print(f"bleak 不可用: {exc}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="sayall-linux", description="RC003 语音桥接守护进程")
    sub = parser.add_subparsers(dest="cmd")
    p_run = sub.add_parser("run", help="启动守护进程")
    p_run.set_defaults(func=_cmd_run)
    p_cfg = sub.add_parser("config", help="配置管理")
    p_cfg.add_argument("--show", action="store_true", help="打印当前配置")
    p_cfg.set_defaults(func=_cmd_config)
    p_doc = sub.add_parser("doctor", help="环境自检")
    p_doc.set_defaults(func=_cmd_doctor)

    args = parser.parse_args()
    if not hasattr(args, "func"):
        parser.print_help()
        return 1
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
