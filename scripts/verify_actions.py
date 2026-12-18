#!/usr/bin/env python3
"""全量功能动作验证工具。

静态校验: 校验所有方案 / 全局按键 / 动作目录 / 组合动作 / 系统动作中的 Action
  - shortcut: keysym 全部有效 (xdotool 可发送)
  - system:   动作 id 存在于 SYSTEM_ACTIONS
  - app / phrase / macro: 参数非空且步骤合法

动态实测: 在一个受控 GTK 测试窗口里真实执行动作并断言结果
  - 「删除到行首」/退格: Entry 文本实际变化
  - 滚动 / 翻页 / 翻半页 / 跳到顶底: Scroll 位置实际变化方向与幅度
  - click_window_point / window_at_pointer / 鼠标模式移动
  - 手势状态机: 单击 / 双击 / 长按(>0.55s) 事件正确

用法: .venv/bin/python scripts/verify_actions.py
退出码 0 = 全部通过。
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

os.environ.setdefault("DISPLAY", ":0")

CHILD_SOURCE = r'''
import gi, json, sys, time
gi.require_version("Gtk", "3.0"); gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk, GLib
GLib.set_prgname("remotemicverify")
Gdk.set_program_class("RemoteMicVerify")
STATE = sys.argv[1]
state = {"ready": False, "entry": "", "scroll": 0.0, "page": 0.0, "upper": 0.0,
         "click_root": None, "clicks": []}
def save():
    try:
        with open(STATE, "w", encoding="utf-8") as f:
            json.dump(state, f)
    except OSError:
        pass
win = Gtk.Window(title="RemoteMicVerify")
win.set_default_size(700, 520)
win.move(220, 140)
win.set_keep_above(True)
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
entry = Gtk.Entry()
entry.set_text("hello world")
box.pack_start(entry, False, False, 0)
sw = Gtk.ScrolledWindow()
sw.set_vexpand(True)
tv = Gtk.TextView()
tv.get_buffer().set_text("\n".join(f"line {i}" for i in range(900)))
sw.add(tv)
box.pack_start(sw, True, True, 0)
win.add(box)
adj = sw.get_vadjustment()
def on_scroll(a):
    state["scroll"] = float(a.get_value()); state["page"] = float(a.get_page_size()); state["upper"] = float(a.get_upper()); save()
adj.connect("value-changed", on_scroll)
def on_entry(e):
    state["entry"] = entry.get_text(); save()
entry.connect("changed", on_entry)
def _click(widget, event):
    try:
        xr, yr = int(event.x_root), int(event.y_root)
    except Exception:
        return False
    state["click_root"] = [xr, yr]
    state["clicks"] = (state.get("clicks") or [])[-5:] + [{"xr": xr, "yr": yr, "type": int(event.type)}]
    save()
    return False
for w in (win, entry, sw, tv):
    try:
        w.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK)
        w.connect("button-press-event", _click)
    except Exception:
        pass
def tick():
    state["ready"] = True
    state["entry"] = entry.get_text()
    state["scroll"] = float(adj.get_value()); state["page"] = float(adj.get_page_size()); state["upper"] = float(adj.get_upper())
    save()
    return True
win.show_all()
GLib.timeout_add(150, tick)
save()
GLib.timeout_add(120000, Gtk.main_quit)
Gtk.main()
'''


def main() -> int:
    failures: list[str] = []
    passed = 0

    def check(cond: bool, name: str, detail: str = "") -> None:
        nonlocal passed
        if cond:
            passed += 1
            print(f"  ✓ {name}")
        else:
            failures.append(f"{name}: {detail}")
            print(f"  ✗ {name}  {detail}")

    # ═══════════════════ 一、静态校验 ═══════════════════
    print("═══ 一、静态校验 (方案/目录/系统动作 keysym 与参数) ═══")
    import ctypes
    _libX11 = ctypes.CDLL("libX11.so.6")
    _libX11.XStringToKeysym.restype = ctypes.c_ulong
    _libX11.XStringToKeysym.argtypes = [ctypes.c_char_p]

    def is_keysym(name: str) -> bool:
        try:
            return bool(_libX11.XStringToKeysym(name.encode("utf-8")))
        except Exception:  # noqa: BLE001
            return False

    from sayall_linux.mapping.actions import Action, SYSTEM_ACTIONS
    from sayall_linux.mapping.catalog import build_catalog
    from sayall_linux.mapping.profiles import ProfileStore, default_ai_tools
    from sayall_linux.mapping.presets import build_presets

    MODS = {"ctrl", "shift", "alt", "super"}

    def valid_keys(keys: str) -> bool:
        parts = str(keys or "").split("+")
        if not parts or any(p == "" for p in parts):
            return False
        last_is_key = False
        for i, p in enumerate(parts):
            if p in MODS:
                if i != len(parts) - 1:
                    last_is_key = True
                continue
            if not is_keysym(p):
                return False
            last_is_key = True
        return last_is_key

    def validate_action(act: Action, where: str) -> None:
        if act is None or act.kind == "disabled":
            return
        if act.kind == "shortcut":
            if not valid_keys(act.value):
                failures.append(f"{where}: 无效快捷键 {act.value!r}")
        elif act.kind == "system":
            if act.value not in SYSTEM_ACTIONS:
                failures.append(f"{where}: 未知系统动作 {act.value!r}")
        elif act.kind == "app":
            if not str(act.value or "").strip():
                failures.append(f"{where}: 打开应用缺少 WM_CLASS")
        elif act.kind == "phrase":
            if not str(act.value or "").strip():
                failures.append(f"{where}: 快捷短语为空")
        elif act.kind == "macro":
            steps = act.value or []
            if not steps:
                failures.append(f"{where}: 组合动作为空")
            for j, s in enumerate(steps):
                validate_action(Action.from_dict(s) if isinstance(s, dict) else s, f"{where}[{j}]")
        elif act.kind == "mouse":
            pass
        else:
            failures.append(f"{where}: 未知动作类型 {act.kind!r}")

    # 系统动作表里的 keysym
    for sid, (label, keys) in SYSTEM_ACTIONS.items():
        if keys.startswith("__"):
            continue
        if not valid_keys(keys):
            failures.append(f"SYSTEM_ACTIONS[{sid}]: 无效 keysym {keys!r}")
    # 目录
    store = ProfileStore()
    store.load(presets=build_presets())
    catalog = build_catalog(store)
    cat_count = 0
    for grp in catalog:
        for it in grp.items:
            if it.action is not None:
                cat_count += 1
                validate_action(it.action, f"目录/{grp.label}/{it.label}")
    # 所有方案 + 全局按键 + 宏
    action_count = 0
    for pname, prof in store.profiles.items():
        for logical, gs in prof.keys.items():
            for g, act in gs.items():
                action_count += 1
                validate_action(act, f"方案 {pname}/{logical}/{g}")
    for logical, gs in store.global_keys.items():
        for g, act in gs.items():
            action_count += 1
            validate_action(act, f"全局/{logical}/{g}")
    for m in store.macros:
        for j, s in enumerate(m.get("steps", []) or []):
            action_count += 1
            validate_action(Action.from_dict(s) if isinstance(s, dict) else s, f"宏 {m.get('name')}[{j}]")

    check(not failures, f"静态校验: {action_count} 个已存动作 + {cat_count} 个目录动作",
          f"发现 {len([x for x in failures if not x.startswith('SYSTEM')])} 个问题")
    if failures:
        for f in failures[:20]:
            print("      - " + f)

    # 全新预设仓库 (不读用户 profiles.yaml, 用于校验内置默认值)
    _fresh = ProfileStore(Path(tempfile.mkdtemp()) / "profiles.yaml")
    _fresh.load(presets=build_presets())
    # 音量键当前行为检查 (全新预设仓库)
    z = _fresh.profiles.get("zcode")
    zvol = z.keys.get("volume_up", {}) if z else {}
    zvol_d = z.keys.get("volume_down", {}) if z else {}
    check("double" not in zvol and zvol.get("single") is not None
          and zvol["single"].value in ("scroll_up", "volume_up"),
          "zcode 音量键无双击冲突 (单击滚动/音量立即触发)",
          f"volume_up={ {g: a.display() for g, a in zvol.items()} }")
    check(zvol.get("long") is not None and zvol["long"].value == "scroll_top"
          and zvol_d.get("long") is not None and zvol_d["long"].value == "scroll_bottom",
          "AI 方案音量键长按 = 滚到顶部/底部",
          f"long={zvol.get('long')} / {zvol_d.get('long')}")

    # AI 工具切换: 动作目录 + 可自定义清单
    ai_grp = next((g for g in catalog if g.key == "ai_tools"), None)
    ai_labels = [it.label for it in ai_grp.items] if ai_grp else []
    check("切换下一个 AI 工具" in ai_labels and "切换上一个 AI 工具" in ai_labels
          and any(it.action and it.action.value == "cycle_next_app"
                  for it in (ai_grp.items if ai_grp else [])),
          "动作目录含「AI 工具切换」分类 (切换下一个/上一个 AI 工具)", str(ai_labels))
    default_tools = _fresh.enabled_ai_tools()   # 用全新预设, 不受用户自定义清单影响
    default_classes = [t["cls"] for t in default_tools]
    check(all(c in default_classes for c in ("zcode", "qoder-cn-ide", "code", "cherrystudio"))
          and len(default_tools) >= 6,
          "默认 AI 工具清单含 ZCode/Qoder/VS Code/Cherry Studio 等",
          str(default_classes))

    # 方案匹配精确性 (短类名 st 不能误匹配 cherrystudio 等)
    match_cases = {
        "cherrystudio": "cherrystudio",
        "zcode": "zcode",
        "qoder": "qoder",
        "code": "vscode",
        "meta.code": "vscode",
        "gnome-terminal": "terminal",
        "google-chrome": "chrome",
        "com.alibabainc.dingtalk": "default",
    }
    bad_match = {k: store.match(k).name for k, v in match_cases.items()
                 if store.match(k).name != v}
    check(not bad_match, "方案匹配: 各应用 WM_CLASS 命中正确方案 (精确优先/忽略过短类名)",
          str(bad_match))

    # ═══════════════════ 二、动态实测 ═══════════════════
    print("═══ 二、动态实测 (受控 GTK 测试窗口) ═══")
    from sayall_linux.platform import x11_injector
    from sayall_linux.mapping.actions import ActionExecutor
    from sayall_linux.mapping.engine import MappingEngine

    tmpdir = Path(tempfile.mkdtemp(prefix="remotemic_verify_"))
    child_py = tmpdir / "target.py"
    state_path = tmpdir / "state.json"
    child_py.write_text(CHILD_SOURCE, encoding="utf-8")
    env = os.environ.copy()
    env["DISPLAY"] = os.environ.get("DISPLAY", ":0")
    child = subprocess.Popen([sys.executable, str(child_py), str(state_path)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env)
    engine = None

    def read_state() -> dict:
        try:
            return json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}

    def wait_for(pred, timeout=3.0, interval=0.04):
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            st = read_state()
            if pred(st):
                return st
            time.sleep(interval)
        return read_state()

    def click_abs(x: int, y: int):
        subprocess.run(["xdotool", "mousemove", str(x), str(y), "click", "1"],
                       capture_output=True, timeout=3, env=env)

    def key(keys: str):
        subprocess.run(["xdotool", "key", "--delay", "12", keys],
                       capture_output=True, timeout=3, env=env)

    def type_text(text: str):
        subprocess.run(["xdotool", "type", "--delay", "10", text],
                       capture_output=True, timeout=5, env=env)

    try:
        st = wait_for(lambda s: s.get("ready"), timeout=6.0)
        check(bool(st.get("ready")), "测试窗口启动")
        # 找到并激活测试窗口
        wins = x11_injector.list_running_windows(include_icons=False)
        cls_list = [w["cls"] for w in wins if "remotemicverify" in w["cls"]]
        check(bool(cls_list), "测试窗口 WM_CLASS 可见", str(cls_list))
        ok_act = x11_injector.activate_window_by_class("remotemicverify")
        info = None
        for _ in range(40):
            info = x11_injector.active_window_info()
            if info and "remotemicverify" in info.get("cls", ""):
                break
            time.sleep(0.05)
        check(bool(info and "remotemicverify" in info.get("cls", "") and ok_act),
              "activate_window_by_class 激活精确 WM_CLASS", str(info))

        if info:
            wx, wy, ww, wh = info["x"], info["y"], info["w"], info["h"]
            executor = ActionExecutor()

            # ── 1) 退格 / 删除到行首 ──
            click_abs(wx + ww // 2, wy + 16)  # 点 Entry
            time.sleep(0.2)
            key("End")
            time.sleep(0.15)
            asyncio.run(executor.execute(Action.shortcut("BackSpace")))
            st = wait_for(lambda s: s.get("entry") != "hello world", timeout=1.5)
            check(st.get("entry") == "hello worl", "快捷键 退格 → Entry 文本变化",
                  f"entry={st.get('entry')!r}")
            # 重置 Entry
            key("ctrl+a"); time.sleep(0.15)
            type_text("hello world"); time.sleep(0.25)
            key("End"); time.sleep(0.15)
            st0 = read_state()
            asyncio.run(executor.execute(Action.system("delete_to_line_start")))
            st = wait_for(lambda s: s.get("entry") != "hello world", timeout=1.5)
            check(st.get("entry") == "", "系统动作 删除到行首 → Entry 清到行首",
                  f"before={st0.get('entry')!r} after={st.get('entry')!r}")

            # ── 2) 滚动 / 翻页 / 半页 / 顶底 (走完整 Action→engine→x11 链路) ──
            engine = MappingEngine()
            # AI 工具轮换目标: 只含自定义清单中启用的工具, 按清单顺序, 忽略非 AI 窗口
            saved_tools = [dict(t, aliases=list(t.get("aliases") or []))
                           for t in engine.store.ai_tools]
            engine.store.ai_tools = default_ai_tools()
            wins = [{"cls": "google-chrome"}, {"cls": "code"}, {"cls": "zcode"},
                    {"cls": "qoder-cn-ide"}, {"cls": "cherrystudio"},
                    {"cls": "sayall-linux"}, {"cls": "nonexistent"}]
            labels = [t["label"] for t in engine.cycle_targets(wins)]
            check(labels == ["ZCode", "Qoder", "VS Code", "Cherry Studio"],
                  "AI 工具轮换: 默认顺序命中运行中的工具 (忽略其他窗口)",
                  str(labels))
            for t in engine.store.ai_tools:
                if t["cls"] == "qoder-cn-ide":
                    t["enabled"] = False
            engine.store.ai_tools.sort(key=lambda t: 0 if t["cls"] == "code" else 1)
            labels2 = [t["label"] for t in engine.cycle_targets(wins)]
            check(labels2 == ["VS Code", "ZCode", "Cherry Studio"],
                  "AI 工具轮换: 停用/重排自定义立即生效", str(labels2))
            engine.store.ai_tools = saved_tools
            # 确保测试窗口仍是前台
            x11_injector.activate_window_by_class("remotemicverify")
            time.sleep(0.25)

            def scroll_val() -> dict:
                return wait_for(lambda s: s.get("page", 0) > 0, timeout=2.0)

            base = scroll_val()
            v0 = float(base.get("scroll", 0.0))
            page = float(base.get("page", 0.0))
            upper = float(base.get("upper", 0.0))
            check(page > 100 and upper > page * 3, "测试窗口可滚动区域就绪",
                  f"page={page} upper={upper}")

            asyncio.run(engine.executor.execute(Action.system("scroll_down")))
            st = wait_for(lambda s: float(s.get("scroll", 0)) > v0 + 5, timeout=1.5)
            v1 = float(st.get("scroll", 0.0))
            d_scroll = v1 - v0
            check(d_scroll > 10, "roll_down 向下滚动 3 行 → 位置增加", f"Δ={d_scroll:.1f}px")
            asyncio.run(engine.executor.execute(Action.system("scroll_up")))
            st = wait_for(lambda s: float(s.get("scroll", 0)) < v1 - 5, timeout=1.5)
            v2 = float(st.get("scroll", 0.0))
            check(v2 < v1, "scroll_up 向上滚动 3 行 → 位置减少", f"Δ={v2 - v1:.1f}px")

            asyncio.run(engine.executor.execute(Action.system("page_down")))
            st = wait_for(lambda s: float(s.get("scroll", 0)) > v2 + page * 0.4, timeout=2.0)
            v3 = float(st.get("scroll", 0.0))
            d_page = v3 - v2
            check(d_page > page * 0.45, "page_down 向下翻页 → 近似一屏",
                  f"Δ={d_page:.1f}px page={page:.1f} ({d_page / page:.2f} 屏)")

            asyncio.run(engine.executor.execute(Action.system("page_up")))
            st = wait_for(lambda s: float(s.get("scroll", 0)) < v3 - page * 0.4, timeout=2.0)
            v4 = float(st.get("scroll", 0.0))
            check(v4 < v3, "page_up 向上翻页 → 位置回落", f"Δ={v4 - v3:.1f}px")

            asyncio.run(engine.executor.execute(Action.system("page_down_half")))
            st = wait_for(lambda s: float(s.get("scroll", 0)) > v4 + page * 0.2, timeout=2.0)
            v5 = float(st.get("scroll", 0.0))
            d_half = v5 - v4
            check(d_half > page * 0.25 and d_half < d_page * 0.95,
                  "page_down_half 向下翻半页 → 明显小于整页",
                  f"Δhalf={d_half:.1f}px Δpage={d_page:.1f}px page={page:.1f}")

            asyncio.run(engine.executor.execute(Action.system("page_up_half")))
            st = wait_for(lambda s: float(s.get("scroll", 0)) < v5 - page * 0.2, timeout=2.0)
            v6 = float(st.get("scroll", 0.0))
            check(v6 < v5, "page_up_half 向上翻半页 → 位置回落", f"Δ={v6 - v5:.1f}px")

            asyncio.run(engine.executor.execute(Action.system("scroll_bottom")))
            deadline = time.monotonic() + 6.0
            st = read_state()
            while time.monotonic() < deadline:
                st = read_state()
                max_scroll = max(0.0, float(st.get("upper", upper)) - float(st.get("page", page)))
                if abs(float(st.get("scroll", 0.0)) - max_scroll) <= max(3.0, max_scroll * 0.02):
                    break
                time.sleep(0.1)
            v_bot = float(st.get("scroll", 0.0))
            max_scroll = max(0.0, float(st.get("upper", upper)) - float(st.get("page", page)))
            check(abs(v_bot - max_scroll) <= max(3.0, max_scroll * 0.02),
                  "scroll_bottom 滚到底部 → 到达内容末端",
                  f"value={v_bot:.1f} max={max_scroll:.1f}")

            asyncio.run(engine.executor.execute(Action.system("scroll_top")))
            deadline = time.monotonic() + 6.0
            st = read_state()
            while time.monotonic() < deadline:
                st = read_state()
                if float(st.get("scroll", 0.0)) <= 3.0:
                    break
                time.sleep(0.1)
            v_top = float(st.get("scroll", 0.0))
            check(v_top <= 3.0, "scroll_top 滚到顶部 → 回到起点", f"value={v_top:.1f}")

            # ── 3) click_window_point / window_at_pointer ──
            tx = (0.5, 0.65)
            exp_x = int(wx + tx[0] * ww)
            exp_y = int(wy + tx[1] * wh)
            asyncio.run(asyncio.to_thread(x11_injector.click_window_point, tx[0], tx[1]))
            st = wait_for(lambda s: (s.get("click_root") is not None), timeout=1.5)
            cr = st.get("click_root")
            if cr:
                check(abs(cr[0] - exp_x) <= 6 and abs(cr[1] - exp_y) <= 6,
                      "click_window_point 点击落在归一化坐标对应像素",
                      f"got {cr} expect ({exp_x},{exp_y})")
            else:
                check(False, "click_window_point 点击被窗口收到", "无 click 事件")

            px = int(wx + 0.25 * ww)
            py = int(wy + 0.5 * wh)
            old_x, old_y = x11_injector._pointer_pos()
            subprocess.run(["xdotool", "mousemove", str(px), str(py)],
                           capture_output=True, timeout=3, env=env)
            time.sleep(0.1)
            wap = x11_injector.window_at_pointer()
            subprocess.run(["xdotool", "mousemove", str(old_x), str(old_y)],
                           capture_output=True, timeout=3, env=env)
            check(bool(wap and "remotemicverify" in wap.get("cls", "")
                       and abs(wap["rx"] - 0.25) <= 0.03 and abs(wap["ry"] - 0.5) <= 0.03),
                  "window_at_pointer 返回正确窗口类与归一化坐标", str(wap))

            # ── 4) 鼠标模式相对移动 ──
            from sayall_linux.mapping.actions import MouseController
            mc = MouseController(speed=12)
            mc.enabled = True
            before = x11_injector._pointer_pos()
            asyncio.run(mc.handle("down", "press"))
            time.sleep(0.1)
            after = x11_injector._pointer_pos()
            mc.enabled = False
            check(abs((after[1] - before[1]) - 12) <= 3,
                  "鼠标模式 方向键下 → 指针下移 12px",
                  f"before={before} after={after}")

            # ── 5) 滚轮单格与滚轮 3 行一致 (x11 层) ──
            v_a = float(read_state().get("scroll", 0.0))
            ok_w = x11_injector.wheel_scroll_at(0.5, 0.5, 1, down=True)
            time.sleep(0.25)
            v_b = float(read_state().get("scroll", 0.0))
            check(ok_w and v_b > v_a, "wheel_scroll_at 单格向下有效", f"{v_a:.1f} -> {v_b:.1f}")

            # ── 6) 手势状态机 (长按/双击/单击) ──
            from sayall_linux.device.hid_listener import HIDListener, GestureConfig
            evs: list[tuple[str, str]] = []

            async def on_g(k, g):
                evs.append((k, g))

            async def gesture_test():
                hl = HIDListener(GestureConfig(), on_gesture=on_g,
                                 should_delay_single=lambda k: True)
                # 长按 0.65s
                await hl._handle("back", 1); await asyncio.sleep(0.65); await hl._handle("back", 0)
                await asyncio.sleep(0.05)
                long_ok = ("back", "long_press_start") in evs
                evs.clear()
                # 单击
                await hl._handle("ok", 1); await asyncio.sleep(0.05); await hl._handle("ok", 0)
                await asyncio.sleep(0.4)
                single_ok = ("ok", "press") in evs
                evs.clear()
                # 双击
                await hl._handle("down", 1); await asyncio.sleep(0.05); await hl._handle("down", 0)
                await asyncio.sleep(0.08)
                await hl._handle("down", 1); await asyncio.sleep(0.05); await hl._handle("down", 0)
                await asyncio.sleep(0.1)
                double_ok = ("down", "double") in evs
                return long_ok, single_ok, double_ok

            long_ok, single_ok, double_ok = asyncio.run(gesture_test())
            check(long_ok, "手势状态机: 按住 0.65s 触发 long_press_start")
            check(single_ok, "手势状态机: 短按 释放触发 press")
            check(double_ok, "手势状态机: 快速两击触发 double")

    finally:
        try:
            child.terminate()
            child.wait(timeout=2)
        except Exception:  # noqa: BLE001
            try:
                child.kill()
            except Exception:  # noqa: BLE001
                pass
        try:
            child_py.unlink(missing_ok=True)
            state_path.unlink(missing_ok=True)
            tmpdir.rmdir()
        except OSError:
            pass

    print()
    print(f"结果: 通过 {passed} 项, 失败 {len(failures)} 项")
    if failures:
        print("失败明细:")
        for f in failures:
            print("  - " + f)
        return 1
    print("全部通过 ✓")
    return 0


if __name__ == "__main__":
    sys.exit(main())
