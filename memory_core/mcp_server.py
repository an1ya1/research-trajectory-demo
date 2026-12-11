"""记忆核心的 MCP server（stdio JSON-RPC 2.0，零第三方依赖）。

暴露三个工具：memory_write / memory_query / memory_snapshot。
存储目录：环境变量 MEMORY_STATE_DIR，缺省 backend/data/memory。
身份档案：MEMORY_DOMAIN_PROFILES 指向 JSON 文件，缺省科研/工作双身份。
在线模型：OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL（兼容 DeepSeek 等）。

运行（仓库根目录）：
    python -m memory_core.mcp_server
协议：initialize / notifications/initialized / tools/list / tools/call / ping。
"""

import json
import os
import sys
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parents[1])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from .api import create_store
from .model_config import LLMError
from .state_engine import RevisionConflict, ValidationError

PROTOCOL_VERSION = "2024-11-05"

DEFAULT_PROFILES = {
    "research": {"role": "科研身份", "project": "科研主线（实验、论文与写作交付）",
                 "anchors": ["实验", "论文", "导师", "数据", "训练"]},
    "work": {"role": "工作身份", "project": "工作事务（交付、会议与排班）",
             "anchors": ["会议", "客户", "交付", "部门", "排班"]},
}

TOOLS = [
    {
        "name": "memory_write",
        "description": "提交一轮用户对话到记忆存储。同 turn_id 同内容重试幂等；"
                       "时间不得早于最新已提交轮次。需要在线模型配置。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "timestamp": {"type": "string", "description": "ISO 8601 时间，含时区"},
                "user_msg": {"type": "string", "description": "用户原话"},
                "assistant_msg": {"type": "string", "description": "助手回复，可为空"},
                "turn_id": {"type": "string", "description": "本轮唯一 ID，重试须复用"},
            },
            "required": ["timestamp", "user_msg", "turn_id"],
        },
    },
    {
        "name": "memory_query",
        "description": "按身份域查询记忆。research/work 只见本域业务细节，"
                       "cross_domain 同时盘点两域；资源约束在各域均可见。需要在线模型配置。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "timestamp": {"type": "string", "description": "ISO 8601 时间"},
                "user_query": {"type": "string", "description": "查询问题"},
                "domain": {"type": "string", "enum": ["research", "work", "cross_domain"],
                           "description": "目标身份域；省略时由模型路由"},
            },
            "required": ["timestamp", "user_query"],
        },
    },
    {
        "name": "memory_snapshot",
        "description": "读取版本化状态快照与提交回执。只读，不推进版本，无需模型。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "revision": {"type": "integer", "description": "版本号；省略取最新"},
            },
        },
    },
]


def _profiles():
    path = os.environ.get("MEMORY_DOMAIN_PROFILES", "").strip()
    if path:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    return DEFAULT_PROFILES


def _store():
    root = os.environ.get("MEMORY_STATE_DIR") or str(Path(_ROOT) / "backend" / "data" / "memory")
    return create_store(root, domain_profiles=_profiles())


def _call_tool(name, arguments):
    store = _store()
    if name == "memory_write":
        snapshot = store.write(arguments["timestamp"], arguments["user_msg"],
                               arguments.get("assistant_msg", ""),
                               turn_id=arguments["turn_id"])
        return {"snapshot": snapshot}
    if name == "memory_query":
        return store.query(arguments["timestamp"], arguments["user_query"],
                           arguments.get("domain"))
    if name == "memory_snapshot":
        revision = arguments.get("revision")
        state = store.snapshot(revision)
        return {"snapshot": state, "receipt": store.receipt(state["revision"])}
    raise ValueError(f"未知工具：{name}")


def _result(request_id, result):
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def handle(message):
    """处理一条 JSON-RPC 消息；通知（无 id）返回 None。"""
    method = message.get("method")
    request_id = message.get("id")
    params = message.get("params") or {}
    if method == "initialize":
        return _result(request_id, {
            "protocolVersion": params.get("protocolVersion") or PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "memory-core", "version": "0.1.0"},
        })
    if method == "ping":
        return _result(request_id, {})
    if method == "tools/list":
        return _result(request_id, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        try:
            result = _call_tool(name, arguments)
        except (RevisionConflict, ValidationError, ValueError, KeyError) as exc:
            return _result(request_id, {"content": [{"type": "text", "text": str(exc)}],
                                        "isError": True})
        except LLMError as exc:
            return _result(request_id, {"content": [{"type": "text", "text": str(exc)}],
                                        "isError": True})
        return _result(request_id, {"content": [{"type": "text",
                                                 "text": json.dumps(result, ensure_ascii=False)}]})
    if request_id is None:
        return None  # 通知（如 notifications/initialized）不需要回复
    return _error(request_id, -32601, f"未知方法：{method}")


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            sys.stdout.write(json.dumps(_error(None, -32700, "解析错误")) + "\n")
            sys.stdout.flush()
            continue
        response = handle(message)
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()