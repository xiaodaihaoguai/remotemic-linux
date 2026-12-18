"""动作目录 — 对标无线麦 SayAll 原版的功能命名动作清单 (Linux 适配)。

来源:
  - SayAll macOS 官方中文动作名 (`action.*` 文案) 与 Windows 版预设快捷键分组
    (`shortcut-presets.ts`: 基础按键 / 系统与媒体)，按 Linux 键位习惯适配
    (⌘→Ctrl, Win→Super 等)。
  - 额外补充 Linux Vibe Coding 常用动作与我们的系统动作 (翻页滚动/输入框聚焦/
    常用语轮盘/编码应用轮换/鼠标模式/组合动作)。

按键映射编辑器用它展示「功能名 + 快捷键提示」清单，用户直接按功能选择，
不需要记住快捷键；仍保留「自定义快捷键 / 自定义应用 / 自定义常用语」入口。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .actions import Action
from .profiles import ProfileStore


@dataclass
class CatalogItem:
    label: str                       # 功能显示名 (直接显示在按键卡片上)
    hint: str = ""                   # 右侧灰色提示 (快捷键 / 说明)
    action: Optional[Action] = None  # None 表示特殊项 (打开自定义输入面板)
    special: str = ""                # custom_shortcut | custom_app | custom_phrase


@dataclass
class CatalogGroup:
    key: str
    label: str
    items: list[CatalogItem] = field(default_factory=list)


def _sc(label: str, keys: str, hint: str = "") -> CatalogItem:
    return CatalogItem(label=label, hint=hint or keys, action=Action.shortcut(keys, label))


def _sys(label: str, action_id: str, hint: str = "") -> CatalogItem:
    return CatalogItem(label=label, hint=hint, action=Action.system(action_id, label))


# 打开应用预设 (SayAll 风格: 打开ZCode / 打开 VS Code / 打开微信 ...)
OPEN_APP_PRESETS: list[tuple[str, str]] = [
    ("ZCode", "zcode"),
    ("Qoder", "qoder"),
    ("VS Code", "code"),
    ("Cherry Studio", "cherrystudio"),
    ("Codex", "codex"),
    ("Cursor", "cursor"),
    ("Claude", "claude"),
    ("OpenCode", "opencode"),
    ("Chrome", "google-chrome"),
    ("终端", "gnome-terminal"),
    ("文件", "org.gnome.nautilus"),
    ("微信", "wechat"),
    ("飞书", "bytedance-feishu"),
    ("钉钉", "com.alibabainc.dingtalk"),
    ("Obsidian", "md.obsidian.obsidian"),
]


def _open_app_label(name: str) -> str:
    if name and name[0].isascii() and name[0].isalnum():
        return f"启动 {name}"
    return f"启动{name}"


def build_catalog(store: ProfileStore | None = None) -> list[CatalogGroup]:
    groups: list[CatalogGroup] = []

    # ── 其他: 禁用 + 自定义入口 ─────────────────────────────────────────
    groups.append(CatalogGroup("other", "禁用 / 自定义", [
        CatalogItem("禁用（无动作）", "不执行任何动作", Action.disabled()),
        CatalogItem("自定义快捷键…", "输入或录制任意快捷键", None, "custom_shortcut"),
        CatalogItem("自定义应用…", "输入窗口类名 (WM_CLASS) 打开应用", None, "custom_app"),
        CatalogItem("自定义快捷短语…", "输入任意文本并粘贴上屏", None, "custom_phrase"),
    ]))

    # ── 基础按键 (对齐 Windows SayAll 基础按键组 + Linux 常用) ──────────
    basic = CatalogGroup("basic", "基础按键", [
        _sc("回车 / 发送", "Return", "Enter"),
        _sc("Esc 取消 / 停止", "Escape", "Esc"),
        _sc("空格", "space", "Space"),
        _sc("Tab", "Tab", "Tab"),
        _sc("退格", "BackSpace", "Backspace"),
        _sc("删除", "Delete", "Delete"),
        _sc("↑", "Up", "上方向键"),
        _sc("↓", "Down", "下方向键"),
        _sc("←", "Left", "左方向键"),
        _sc("→", "Right", "右方向键"),
        _sc("Home", "Home", "Home (行首)"),
        _sc("End", "End", "End (行尾)"),
        _sc("复制", "ctrl+c", "Ctrl+C"),
        _sc("粘贴", "ctrl+v", "Ctrl+V"),
        _sc("剪切", "ctrl+x", "Ctrl+X"),
        _sc("全选", "ctrl+a", "Ctrl+A"),
        _sc("撤销", "ctrl+z", "Ctrl+Z"),
        _sc("重做", "ctrl+y", "Ctrl+Y"),
        _sc("查找", "ctrl+f", "Ctrl+F"),
        _sc("保存", "ctrl+s", "Ctrl+S"),
        _sc("发送 / 插话", "ctrl+Return", "Ctrl+Enter"),
        _sc("换行", "shift+Return", "Shift+Enter"),
        _sc("右键菜单", "shift+F10", "Shift+F10"),
        _sc("刷新", "F5", "F5"),
        _sc("删到行首", "ctrl+u", "Ctrl+U"),
        _sc("新建会话 / 窗口", "ctrl+n", "Ctrl+N"),
        _sc("新建标签页", "ctrl+t", "Ctrl+T"),
        _sc("关闭标签页", "ctrl+w", "Ctrl+W"),
        _sc("上一个标签页", "ctrl+shift+Tab", "Ctrl+Shift+Tab"),
        _sc("下一个标签页", "ctrl+Tab", "Ctrl+Tab"),
        _sc("命令面板", "ctrl+shift+p", "Ctrl+Shift+P"),
        _sc("快速打开文件", "ctrl+p", "Ctrl+P"),
        _sc("全局搜索", "ctrl+shift+f", "Ctrl+Shift+F"),
        _sc("切换侧边栏", "ctrl+b", "Ctrl+B"),
        _sc("切换终端", "ctrl+grave", "Ctrl+`"),
        _sc("全屏切换", "F11", "F11"),
        _sc("单词左移", "ctrl+Left", "Ctrl+←"),
        _sc("单词右移", "ctrl+Right", "Ctrl+→"),
        _sc("后退", "alt+Left", "Alt+←"),
        _sc("前进", "alt+Right", "Alt+→"),
    ])
    groups.append(basic)

    # ── AI 工具切换 (在自定义清单中轮换运行中的 AI 编程工具) ─────────────
    enabled_names: list[str] = []
    if store is not None:
        enabled_names = [str(t.get("name") or t.get("cls") or "")
                         for t in store.enabled_ai_tools()]
    ai_hint = ("当前: " + " / ".join(enabled_names) + " · 可在「AI 工具切换」页自定义"
               if enabled_names else "请在设置「AI 工具切换」页添加/启用工具")
    groups.append(CatalogGroup("ai_tools", "AI 工具切换", [
        _sys("切换下一个 AI 工具", "cycle_next_app", ai_hint),
        _sys("切换上一个 AI 工具", "cycle_prev_app", ai_hint),
    ]))

    # ── 系统与媒体 (对齐 Windows SayAll 系统与媒体组 + 编码切换) ────────
    groups.append(CatalogGroup("system", "系统与媒体", [
        CatalogItem("切换应用", "Alt+Tab 列表 (方向键选, OK 确认)",
                    Action.system("app_switcher", "切换应用")),
        _sys("系统 Alt+Tab", "alt_tab", "Alt+Tab · 按住循环: 再按同键=下一个"),
        _sys("Alt+Tab 反向", "alt_tab_prev", "Alt+Shift+Tab · 切到上一个"),
        _sys("显示桌面", "show_desktop", "Super+D"),
        _sc("关闭当前窗口", "alt+F4", "Alt+F4"),
        _sc("关闭窗口", "ctrl+w", "Ctrl+W"),
        _sc("锁定屏幕", "super+l", "Super+L"),
        _sc("系统搜索", "Super_L", "Super"),
        _sc("截屏", "Print", "Print"),
        _sys("静音", "mute", "系统静音"),
        _sys("音量 +", "volume_up", "系统音量加"),
        _sys("音量 −", "volume_down", "系统音量减"),
        _sys("播放 / 暂停", "media_play_pause", "媒体键"),
        _sys("上一首", "media_prev", "媒体键"),
        _sys("下一首", "media_next", "媒体键"),
        CatalogItem("切换鼠标模式", "方向键移动指针 · OK 左键 · 返回右键",
                    Action.mouse_toggle()),
    ]))

    # ── 翻页与滚动 ──────────────────────────────────────────────────────
    groups.append(CatalogGroup("scroll", "翻页与滚动", [
        _sys("向上滚动 (3 行)", "scroll_up", "滚轮向上"),
        _sys("向下滚动 (3 行)", "scroll_down", "滚轮向下"),
        _sys("向上翻页", "page_up", "可视区域 × 0.9 · 可按住连发"),
        _sys("向下翻页", "page_down", "可视区域 × 0.9 · 可按住连发"),
        _sys("向上翻半屏", "page_up_half", "可视区域 × 0.5 · 可按住连发"),
        _sys("向下翻半屏", "page_down_half", "可视区域 × 0.5 · 可按住连发"),
        _sys("滚到最顶", "scroll_top", "跳到内容最顶部"),
        _sys("滚到最底", "scroll_bottom", "跳到内容最底部"),
    ]))

    # ── 输入框与语音 ────────────────────────────────────────────────────
    groups.append(CatalogGroup("input", "输入框与语音", [
        _sys("定位输入框", "focus_input", "按 App 的聚焦配置定位输入框"),
        _sys("打开快捷短语盘", "phrases_wheel", "五向轮盘 · 单击中文 / 双击英文"),
    ]))

    # ── 常用语 (来自当前常用语表) ───────────────────────────────────────
    phrase_group = CatalogGroup("phrases", "快捷短语")
    if store is not None:
        for ph in store.phrases:
            zh = str(ph.get("zh", "")).strip()
            en = str(ph.get("en", "")).strip()
            if not zh:
                continue
            short = zh if len(zh) <= 12 else zh[:12] + "…"
            phrase_group.items.append(CatalogItem(
                label=f"快捷短语：{short}", hint=en[:28],
                action=Action.phrase(zh, short)))
    groups.append(phrase_group)

    # ── 启动应用 ────────────────────────────────────────────────────────
    app_group = CatalogGroup("apps", "启动应用")
    for name, wm in OPEN_APP_PRESETS:
        app_group.items.append(CatalogItem(
            label=_open_app_label(name), hint=wm, action=Action.app(wm, name)))
    # 已在「聚焦与翻页」添加的自定义 App 也并入清单
    try:
        from .focus_scroll import FocusScrollStore
        fs = FocusScrollStore()
        fs.load()
        existing = {wm for _, wm in OPEN_APP_PRESETS}
        for prof in fs.list_profiles():
            if prof.cls not in existing:
                app_group.items.append(CatalogItem(
                    label=_open_app_label(prof.name or prof.cls), hint=prof.cls,
                    action=Action.app(prof.cls, prof.name or prof.cls)))
    except Exception:  # noqa: BLE001
        pass
    groups.append(app_group)

    # ── 组合动作 ────────────────────────────────────────────────────────
    macro_group = CatalogGroup("macros", "组合动作")
    if store is not None:
        for m in store.macros:
            steps = [dict(s) if isinstance(s, dict) else s.to_dict()
                     for s in (m.get("steps") or [])]
            if not steps:
                continue
            name = str(m.get("name", "组合动作"))
            macro_group.items.append(CatalogItem(
                label=f"组合：{name}", hint=f"{len(steps)} 步",
                action=Action.macro(steps, name=name)))
    groups.append(macro_group)

    return groups
