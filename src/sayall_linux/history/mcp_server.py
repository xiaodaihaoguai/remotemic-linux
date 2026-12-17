"""只读 stdio MCP Server — 回眸本地转写历史查询 (对标 GetSayAll/sayall-mcp v1)。

用法 (由 MCP Host 如 Codex / Claude Desktop / Cursor 启动):
  <venv>/bin/sayall-linux mcp [--token <token>]

协议: JSON-RPC 2.0, 按行分隔 (MCP stdio transport); stdout 只输出协议消息,
日志写 stderr。默认关闭: 需在设置 → 回眸 中开启「本地 Agent 访问」(mcp.enabled)。
可选令牌: config.yaml 的 mcp.token 非空时, 需通过 --token 或环境变量
SAYALL_MCP_TOKEN 传入相同令牌 (256-bit 随机字符串)。

工具 (只读, 无写/删/清空):
  - list_transcript_apps: 列出历史中的应用、记录数、时间范围 (不返回正文)
  - query_transcripts:    按时间/应用查询转写历史, 支持 asc/desc 和分页
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any

from ..config import load_config
from . import store as history_store

SERVER_NAME = "sayall-linux-mcp"
SERVER_VERSION = "1.0.0"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_transcript_apps",
        "description": "列出回眸历史中出现过的应用、记录数和时间范围（不返回正文）。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "query_transcripts",
        "description": "按时间和应用查询本机回眸转写历史（只读；支持 asc/desc 与稳定分页）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "app": {"type": "string", "description": "应用标识 WM_CLASS（如 zcode / google-chrome）"},
                "start": {"type": "string", "description": "开始时间 ISO8601（如 2026-12-17 或 2026-12-17T10:00:00）"},
                "end": {"type": "string", "description": "结束时间 ISO8601"},
                "order": {"type": "string", "enum": ["asc", "desc"], "default": "desc"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 50},
                "offset": {"type": "integer", "minimum": 0, "default": 0},
            },
            "additionalProperties": False,
        },
    },
]


def _mcp_config() -> tuple[bool, str]:
    try:
        cfg = load_config()
        mcp = cfg.raw.get("mcp", {}) or {}
        return bool(mcp.get("enabled", False)), str(mcp.get("token", "") or "")
    except Exception:  # noqa: BLE001
        return False, ""


def call_tool(name: str, arguments: dict, token: str = "",
              enabled: bool | None = None, required_token: str | None = None) -> dict:
    if enabled is None or required_token is None:
        en, tok = _mcp_config()
        enabled = en if enabled is None else enabled
        required_token = tok if required_token is None else required_token
    if not enabled:
        raise RuntimeError("MCP 未启用：请在 SayAll-Linux 设置 → 回眸 中开启「本地 Agent 访问」")
    if required_token and (token or os.environ.get("SAYALL_MCP_TOKEN", "")) != required_token:
        raise RuntimeError("MCP 令牌无效：请传入正确的 SAYALL_MCP_TOKEN / --token")
    args = arguments or {}
    if name == "list_transcript_apps":
        return {"apps": history_store.list_apps()}
    if name == "query_transcripts":
        try:
            limit = int(args.get("limit", 50))
            offset = int(args.get("offset", 0))
        except (TypeError, ValueError) as exc:
            raise RuntimeError("limit/offset 必须为整数") from exc
        return history_store.query_transcripts(
            start=args.get("start"), end=args.get("end"), app=args.get("app"),
            order=str(args.get("order", "desc")), limit=limit, offset=offset,
        )
    raise RuntimeError(f"未知工具: {name}")


def handle_request(req: dict, token: str = "") -> dict | None:
    method = req.get("method")
    rid = req.get("id")
    if method == "initialize":
        return {
            "jsonrpc": "2.0", "id": rid,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        }
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}} if rid is not None else None
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = req.get("params") or {}
        name = str(params.get("name", ""))
        arguments = params.get("arguments") or {}
        try:
            data = call_tool(name, arguments, token=token)
            return {
                "jsonrpc": "2.0", "id": rid,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                    "isError": False,
                },
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "jsonrpc": "2.0", "id": rid,
                "result": {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                },
            }
    if rid is None:
        return None
    return {"jsonrpc": "2.0", "id": rid,
            "error": {"code": -32601, "message": f"Method not found: {method}"}}


def serve(token: str = "") -> int:
    """stdio 主循环: 逐行读取 JSON-RPC 请求并响应。"""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            print(json.dumps({"jsonrpc": "2.0", "id": None,
                              "error": {"code": -32700, "message": "Parse error"}}),
                  flush=True)
            continue
        if not isinstance(req, dict):
            continue
        try:
            resp = handle_request(req, token=token)
        except Exception as exc:  # noqa: BLE001
            resp = {"jsonrpc": "2.0", "id": req.get("id"),
                    "error": {"code": -32603, "message": str(exc)}}
        if resp is not None:
            print(json.dumps(resp, ensure_ascii=False), flush=True)
    return 0


def main(token: str = "") -> int:
    try:
        return serve(token=token)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
