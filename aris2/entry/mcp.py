"""MCP Server（stdio）：让别的 harness 直接调用 Aris。

**Aris 只当 Server，不当 Client**（doc/18 2）。理由：交互手感、上下文占用都是 AI 产品的
核心难题；而且 Aris 自带 AI 就意味着它没法真正修改自己，出问题还得找外置 agent。
编排留给 harness，Aris 只负责被编排。

## 形态

- 独立进程 ``Aris.exe --mcp``，走 **stdio**（harness 最通用的接法）。
- **不抢单实例锁、不带托盘、不跑调度** —— 它只是后端的瘦客户端。
  否则 AI 客户端连上来会把你的托盘实例顶掉。
- 第一版只给「查 / 触发 / 停止」7 个 tool，**不给改链 / 删链这类破坏性 tool**。

## 协议

JSON-RPC 2.0，newline-delimited。方法：

| 方法 | 说明 |
| --- | --- |
| ``initialize`` | 握手，回 protocolVersion + capabilities + serverInfo |
| ``notifications/initialized`` | 通知，不回响应 |
| ``tools/list`` | 列出 7 个 tool 及 inputSchema |
| ``tools/call`` | 调用 tool |
| ``ping`` | 保活 |

**stdout 只能写协议帧** —— 任何别的东西写进去都会把协议搞坏。日志一律走 stderr。
"""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, List, Optional, TextIO

from ..errors import BackendUnreachable, CommandError, HandshakeError, IpcError
from ..ipc.client import IpcClient
from ..version import APP_VERSION, IPC_CONNECT_TIMEOUT

#: 支持的 MCP 协议版本。客户端给的在列表里就回声，否则回 DEFAULT。
SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL = "2024-11-05"

#: 第一版暴露的 7 个 tool（doc/18 2.2）
TOOLS: List[Dict[str, Any]] = [
    {
        "name": "list_chains",
        "description": "列出 Aris 里的任务链（可按 normal / temp 过滤）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": ["normal", "temp"],
                    "description": "只列某一类；不给就全列。",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_chain",
        "description": "看一条任务链的结构：任务 → 节点 → 跳转连线。",
        "inputSchema": {
            "type": "object",
            "properties": {"chain": {"type": "string", "description": "链的 id 或名字。"}},
            "required": ["chain"],
            "additionalProperties": False,
        },
    },
    {
        "name": "run_chain",
        "description": (
            "触发一条链运行（受理即返回，不等跑完）。"
            "给 node 则从该节点开始跑 —— 要求该节点 expose=true。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "chain": {"type": "string", "description": "链的 id 或名字。"},
                "task": {"type": "string", "description": "从哪个任务开始（id 或名字），可选。"},
                "node": {"type": "string", "description": "从哪个节点开始（必须 expose），可选。"},
            },
            "required": ["chain"],
            "additionalProperties": False,
        },
    },
    {
        "name": "stop_chain",
        "description": "请求停止一条正在运行的链。",
        "inputSchema": {
            "type": "object",
            "properties": {"chain": {"type": "string", "description": "链的 id 或名字。"}},
            "required": ["chain"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_status",
        "description": "查运行状态。不给 chain 就是总览（正在跑哪些链、并发上限等）。",
        "inputSchema": {
            "type": "object",
            "properties": {"chain": {"type": "string", "description": "链的 id 或名字，可选。"}},
            "additionalProperties": False,
        },
    },
    {
        "name": "tail_log",
        "description": "取最近的运行日志，可按链 / 任务 / 节点 / 级别过滤。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "chain": {"type": "string"},
                "task": {"type": "string"},
                "node": {"type": "string"},
                "level": {"type": "string", "enum": ["debug", "info", "warn", "error"]},
                "n": {"type": "integer", "minimum": 1, "maximum": 5000, "description": "取多少条，默认 200。"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_history",
        "description": "查运行历史（最近的在前）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "chain": {"type": "string", "description": "链的 id 或名字，可选。"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "description": "默认 50。"},
            },
            "additionalProperties": False,
        },
    },
]

#: tool 名 → (后端命令名, 参数名映射)
_TOOL_MAP = {
    "list_chains": ("list_chains", {"kind": "kind"}),
    "get_chain": ("get_chain", {"chain": "key"}),
    "run_chain": ("run_chain", {"chain": "key", "task": "task", "node": "node"}),
    "stop_chain": ("stop_chain", {"chain": "key"}),
    "get_status": ("get_status", {"chain": "key"}),
    "tail_log": ("tail_log", {"chain": "chain", "task": "task", "node": "node",
                              "level": "level", "n": "n"}),
    "get_history": ("get_history", {"chain": "key", "limit": "limit"}),
}


class McpServer:
    """stdio MCP 服务端。"""

    def __init__(
        self,
        stdin: Optional[TextIO] = None,
        stdout: Optional[TextIO] = None,
        stderr: Optional[TextIO] = None,
        connect_timeout: float = IPC_CONNECT_TIMEOUT,
        port: Optional[int] = None,
    ):
        self._in = stdin or sys.stdin
        self._out = stdout or sys.stdout
        self._err = stderr or sys.stderr
        self._timeout = connect_timeout
        self._port = port
        self._client: Optional[IpcClient] = None

    # ------------------------------------------------------------------ 主循环

    def serve_forever(self) -> int:
        for line in self._in:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError as exc:
                self._log("收到非 JSON 行，已忽略：%s" % exc)
                continue
            if not isinstance(msg, dict):
                continue
            response = self._handle(msg)
            if response is not None:
                self._write(response)
        self._close_client()
        return 0

    def _write(self, obj: dict) -> None:
        self._out.write(json.dumps(obj, ensure_ascii=False) + "\n")
        self._out.flush()

    def _log(self, text: str) -> None:
        self._err.write("[aris-mcp] %s\n" % text)
        self._err.flush()

    # ------------------------------------------------------------------ 分发

    def _handle(self, msg: dict) -> Optional[dict]:
        method = msg.get("method")
        msg_id = msg.get("id")
        params = msg.get("params") or {}

        # 通知（没有 id）不回响应
        if msg_id is None:
            return None

        if method == "initialize":
            return _ok(msg_id, self._initialize(params))
        if method == "ping":
            return _ok(msg_id, {})
        if method == "tools/list":
            return _ok(msg_id, {"tools": TOOLS})
        if method == "tools/call":
            return _ok(msg_id, self._tools_call(params))

        return _err(msg_id, -32601, "未知方法：%s" % method)

    def _initialize(self, params: dict) -> dict:
        wanted = params.get("protocolVersion")
        version = wanted if wanted in SUPPORTED_PROTOCOLS else DEFAULT_PROTOCOL
        return {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "aris", "version": APP_VERSION},
        }

    def _tools_call(self, params: dict) -> dict:
        name = params.get("name")
        arguments = params.get("arguments") or {}
        mapping = _TOOL_MAP.get(str(name))
        if mapping is None:
            return _tool_error("未知 tool：%s（可用：%s）" % (name, ", ".join(sorted(_TOOL_MAP))))

        backend_cmd, arg_map = mapping
        kwargs: Dict[str, Any] = {}
        for src, dst in arg_map.items():
            if src in arguments and arguments[src] is not None:
                kwargs[dst] = arguments[src]
        if backend_cmd == "run_chain":
            kwargs["trigger"] = "mcp"

        try:
            client = self._get_client()
        except (BackendUnreachable, HandshakeError) as exc:
            return _tool_error("连不上 Aris 后端：%s（后端没在跑？）" % exc)

        try:
            data = client.call(backend_cmd, **kwargs)
        except CommandError as exc:
            return _tool_error("%s（%s）" % (exc.message, exc.code))
        except IpcError as exc:
            self._close_client()
            return _tool_error("与后端通信出错：%s" % exc)

        return {
            "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}],
            "isError": False,
        }

    # ------------------------------------------------------------------ 后端连接

    def _get_client(self) -> IpcClient:
        if self._client is None:
            self._client = IpcClient.connect(timeout=self._timeout, port=self._port)
        return self._client

    def _close_client(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:  # noqa: BLE001
                pass
            self._client = None


# --------------------------------------------------------------------------- JSON-RPC

def _ok(msg_id: Any, result: Any) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _err(msg_id: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _tool_error(message: str) -> dict:
    """tool 失败不抛 JSON-RPC 错误，而是回一个 ``isError`` 的 content —— 这样 AI 能看到原因。"""
    return {
        "content": [{"type": "text", "text": message}],
        "isError": True,
    }


def main(port: Optional[int] = None) -> int:
    return McpServer(port=port).serve_forever()
