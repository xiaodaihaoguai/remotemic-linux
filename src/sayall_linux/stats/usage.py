"""本机使用统计与豆包 20 小时免费额度追踪 (~/.local/share/sayall-linux/usage.json)。

只记录次数、时长、日期与动作/按键名，不保存音频内容。
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

USAGE_PATH = Path.home() / ".local" / "share" / "sayall-linux" / "usage.json"
DOUBAO_FREE_QUOTA_SECONDS = 20 * 3600.0  # 火山引擎豆包流式 ASR 2.0 免费试用 20 小时

_LOCK = threading.Lock()


def _empty_data() -> dict[str, Any]:
    return {
        "total_voice_seconds": 0.0,
        "doubao_voice_seconds": 0.0,
        "local_voice_seconds": 0.0,
        "longest_voice_seconds": 0.0,
        "total_key_presses": 0,
        "key_counts": {},       # logical_key -> count
        "action_counts": {},    # action display name -> count
        "voice_sessions": [],   # [{seconds, app, backend, ts}] (保留最近 200 条)
        "daily": {},            # "YYYY-MM-DD" -> {"voice_seconds": float, "keys": int}
    }


def load_usage(path: Path = USAGE_PATH) -> dict[str, Any]:
    data = _empty_data()
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data.update(raw)
        except (OSError, json.JSONDecodeError):
            pass
    return data


def _save_usage(data: dict[str, Any], path: Path = USAGE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _today_str() -> str:
    return date.today().isoformat()


def record_key_press(logical: str, action_name: str = "",
                     path: Path = USAGE_PATH) -> None:
    """记录一次实体按键与触发的动作。"""
    with _LOCK:
        data = load_usage(path)
        today = _today_str()
        data["total_key_presses"] = int(data.get("total_key_presses", 0)) + 1
        kc = data.setdefault("key_counts", {})
        kc[logical] = int(kc.get(logical, 0)) + 1
        if action_name:
            ac = data.setdefault("action_counts", {})
            ac[action_name] = int(ac.get(action_name, 0)) + 1
        daily = data.setdefault("daily", {})
        day_entry = daily.setdefault(today, {"voice_seconds": 0.0, "keys": 0})
        day_entry["keys"] = int(day_entry.get("keys", 0)) + 1
        _save_usage(data, path)


def record_voice_session(seconds: float, backend: str = "sensevoice",
                         app_name: str = "", path: Path = USAGE_PATH) -> None:
    """记录一次完整语音会话时长 (用于实时统计豆包 20h 免费额度)。"""
    if seconds <= 0:
        return
    with _LOCK:
        data = load_usage(path)
        today = _today_str()
        data["total_voice_seconds"] = float(data.get("total_voice_seconds", 0.0)) + seconds
        if backend == "doubao":
            data["doubao_voice_seconds"] = float(data.get("doubao_voice_seconds", 0.0)) + seconds
        else:
            data["local_voice_seconds"] = float(data.get("local_voice_seconds", 0.0)) + seconds
        if seconds > float(data.get("longest_voice_seconds", 0.0)):
            data["longest_voice_seconds"] = seconds
        sessions = data.setdefault("voice_sessions", [])
        sessions.append({
            "seconds": round(seconds, 2),
            "app": app_name or "未知应用",
            "backend": backend,
            "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })
        if len(sessions) > 200:
            data["voice_sessions"] = sessions[-200:]
        daily = data.setdefault("daily", {})
        day_entry = daily.setdefault(today, {"voice_seconds": 0.0, "keys": 0})
        day_entry["voice_seconds"] = float(day_entry.get("voice_seconds", 0.0)) + seconds
        _save_usage(data, path)


def reset_usage(path: Path = USAGE_PATH) -> None:
    with _LOCK:
        _save_usage(_empty_data(), path)


def summarize_usage(path: Path = USAGE_PATH) -> dict[str, Any]:
    """汇总用于「连接」页额度条和「个人中心」4 卡片+排行榜的数据。"""
    data = load_usage(path)
    today = date.today()
    today_s = today.isoformat()
    week_dates = {(today - timedelta(days=i)).isoformat() for i in range(7)}

    daily = data.get("daily", {})
    today_voice = float(daily.get(today_s, {}).get("voice_seconds", 0.0))
    today_keys = int(daily.get(today_s, {}).get("keys", 0))
    week_keys = sum(int(daily.get(d, {}).get("keys", 0)) for d in week_dates)
    week_voice = sum(float(daily.get(d, {}).get("voice_seconds", 0.0)) for d in week_dates)

    doubao_s = float(data.get("doubao_voice_seconds", 0.0))
    total_s = float(data.get("total_voice_seconds", 0.0))
    remain_s = max(0.0, DOUBAO_FREE_QUOTA_SECONDS - doubao_s)
    quota_pct = min(100.0, (doubao_s / DOUBAO_FREE_QUOTA_SECONDS) * 100.0)

    top_keys = sorted(
        ((k, int(v)) for k, v in data.get("key_counts", {}).items() if v > 0),
        key=lambda kv: (-kv[1], kv[0]),
    )[:10]
    top_actions = sorted(
        ((k, int(v)) for k, v in data.get("action_counts", {}).items() if v > 0),
        key=lambda kv: (-kv[1], kv[0]),
    )[:10]
    top_sessions = sorted(
        data.get("voice_sessions", []),
        key=lambda x: float(x.get("seconds", 0.0)),
        reverse=True,
    )[:10]

    # 最近 14 天序列 (用于柱状图)
    last14 = []
    for i in range(13, -1, -1):
        d_s = (today - timedelta(days=i)).isoformat()
        entry = daily.get(d_s, {})
        last14.append({
            "date": d_s,
            "label": d_s[5:],
            "voice_seconds": float(entry.get("voice_seconds", 0.0)),
            "keys": int(entry.get("keys", 0)),
        })

    return {
        "total_voice_seconds": total_s,
        "doubao_voice_seconds": doubao_s,
        "local_voice_seconds": float(data.get("local_voice_seconds", 0.0)),
        "doubao_quota_seconds": DOUBAO_FREE_QUOTA_SECONDS,
        "doubao_remaining_seconds": remain_s,
        "doubao_quota_percent": quota_pct,
        "today_voice_seconds": today_voice,
        "week_voice_seconds": week_voice,
        "longest_voice_seconds": float(data.get("longest_voice_seconds", 0.0)),
        "total_key_presses": int(data.get("total_key_presses", 0)),
        "today_key_presses": today_keys,
        "week_key_presses": week_keys,
        "top_keys": top_keys,
        "top_actions": top_actions,
        "top_sessions": top_sessions,
        "last14": last14,
    }


def format_duration(seconds: float) -> str:
    """格式化为可读时长: '1小时23分' / '12分34秒' / '45秒'。"""
    sec = max(0, int(round(seconds)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}小时{m}分"
    if m > 0:
        return f"{m}分{s}秒"
    return f"{s}秒"


def format_hms(seconds: float) -> str:
    sec = max(0, int(round(seconds)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"
