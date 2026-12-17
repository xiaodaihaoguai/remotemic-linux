"""回眸本地转写历史 (SQLite)。

- 默认关闭 (config.history.enabled)，开启后只保存最终上屏文字、时间、应用
  (WM_CLASS)、语音时长与识别后端，不保存音频、不读取输入框上下文。
- 数据文件: ~/.local/share/sayall-linux/transcripts.sqlite
- 供「回眸」页面展示，以及只读 MCP Server (history/mcp_server.py) 查询。
"""
from __future__ import annotations

import logging
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)

DB_PATH = Path.home() / ".local" / "share" / "sayall-linux" / "transcripts.sqlite"
_LOCK = threading.Lock()


def _connect(path: Path = DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """CREATE TABLE IF NOT EXISTS transcripts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            app TEXT NOT NULL DEFAULT '',
            text TEXT NOT NULL,
            seconds REAL NOT NULL DEFAULT 0,
            backend TEXT NOT NULL DEFAULT ''
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_transcripts_ts ON transcripts(ts)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_transcripts_app ON transcripts(app)")
    return conn


def _norm_time(value: str | None, is_end: bool = False) -> Optional[str]:
    """规范化 ISO8601 时间 (支持 'YYYY-MM-DD' / 'YYYY-MM-DDTHH:MM:SS' / 带空格)。"""
    if not value:
        return None
    s = str(value).strip().replace("T", " ")
    if len(s) == 10:  # 仅日期
        return s + (" 23:59:59" if is_end else " 00:00:00")
    return s[:19]


def add_transcript(text: str, app: str = "", seconds: float = 0.0,
                   backend: str = "", ts: str | None = None,
                   path: Path = DB_PATH) -> int:
    text = (text or "").strip()
    if not text:
        return 0
    ts = ts or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _LOCK:
        conn = _connect(path)
        try:
            cur = conn.execute(
                "INSERT INTO transcripts(ts, app, text, seconds, backend) VALUES (?,?,?,?,?)",
                (ts, (app or "").strip().lower(), text, float(seconds), backend or ""),
            )
            conn.commit()
            return int(cur.lastrowid or 0)
        finally:
            conn.close()


def list_transcripts(limit: int = 200, path: Path = DB_PATH) -> list[dict[str, Any]]:
    with _LOCK:
        conn = _connect(path)
        try:
            rows = conn.execute(
                "SELECT id, ts, app, text, seconds, backend FROM transcripts "
                "ORDER BY ts DESC, id DESC LIMIT ?", (max(1, int(limit)),)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def list_apps(path: Path = DB_PATH) -> list[dict[str, Any]]:
    """历史中出现过的应用、记录数和时间范围（不返回正文）。"""
    with _LOCK:
        conn = _connect(path)
        try:
            rows = conn.execute(
                "SELECT app, COUNT(*) AS count, MIN(ts) AS first, MAX(ts) AS last "
                "FROM transcripts GROUP BY app ORDER BY count DESC, app ASC"
            ).fetchall()
            return [
                {"app": r["app"] or "unknown", "count": int(r["count"]),
                 "first": r["first"], "last": r["last"]}
                for r in rows
            ]
        finally:
            conn.close()


def query_transcripts(start: str | None = None, end: str | None = None,
                      app: str | None = None, order: str = "desc",
                      limit: int = 50, offset: int = 0,
                      path: Path = DB_PATH) -> dict[str, Any]:
    order_sql = "ASC" if str(order).lower() == "asc" else "DESC"
    limit = max(1, min(500, int(limit or 50)))
    offset = max(0, int(offset or 0))
    where = []
    params: list[Any] = []
    s = _norm_time(start, is_end=False)
    e = _norm_time(end, is_end=True)
    if s:
        where.append("ts >= ?")
        params.append(s)
    if e:
        where.append("ts <= ?")
        params.append(e)
    if app:
        where.append("LOWER(app) = LOWER(?)")
        params.append(str(app).strip())
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    with _LOCK:
        conn = _connect(path)
        try:
            total = int(conn.execute(
                f"SELECT COUNT(*) FROM transcripts{clause}", params).fetchone()[0])
            rows = conn.execute(
                f"SELECT id, ts, app, text, seconds, backend FROM transcripts{clause} "
                f"ORDER BY ts {order_sql}, id {order_sql} LIMIT ? OFFSET ?",
                params + [limit, offset],
            ).fetchall()
            return {
                "total": total,
                "limit": limit,
                "offset": offset,
                "transcripts": [dict(r) for r in rows],
            }
        finally:
            conn.close()


def clear_transcripts(path: Path = DB_PATH) -> None:
    with _LOCK:
        conn = _connect(path)
        try:
            conn.execute("DELETE FROM transcripts")
            conn.commit()
        finally:
            conn.close()
