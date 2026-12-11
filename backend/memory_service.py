"""带 token 鉴权的记忆服务接口层（任务2）。

与 /api/wiki 演示接口分开：本蓝图面向外部客户端（curl / MCP / 其他 Agent），
所有端点要求 Authorization: Bearer <token>。token 来自环境变量
MEMORY_SERVICE_TOKEN；未设置时服务拒绝一切请求（fail-closed），
不会静默放行。存储目录沿用 WIKI_STATE_DIR 兼容约定，默认独立于演示数据。

域身份可配置：启动时用 MEMORY_DOMAIN_PROFILES（JSON 文件路径）或
默认 research/work 身份；内部域键不变，业务含义由 domain_profiles 描述。
"""

import json
import os
import sys
from datetime import datetime
from pathlib import Path

# 直接以 backend/app.py 启动时，把仓库根目录加入搜索路径。
_ROOT = str(Path(__file__).resolve().parents[1])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from flask import Blueprint, current_app, jsonify, request
from werkzeug.exceptions import BadRequest, ServiceUnavailable, Unauthorized

from memory_core.api import create_store
from memory_core.state_engine import RevisionConflict, ValidationError
from memory_core.model_config import LLMError

if __package__:
    from . import llm_service
else:
    import llm_service


memory = Blueprint("memory", __name__, url_prefix="/api/memory")

# 默认身份档案：沿用科研/工作双语义，可由配置文件覆盖为任意两个身份
# （如“客户经理/合规”）。内部域键 research/work 是存储协议，不随身份改名。
DEFAULT_PROFILES = {
    "research": {"role": "科研身份", "project": "科研主线（实验、论文与写作交付）",
                 "anchors": ["实验", "论文", "导师", "数据", "训练"]},
    "work": {"role": "工作身份", "project": "工作事务（交付、会议与排班）",
             "anchors": ["会议", "客户", "交付", "部门", "排班"]},
}


def service_token():
    return (current_app.config.get("MEMORY_SERVICE_TOKEN")
            or os.environ.get("MEMORY_SERVICE_TOKEN", "")).strip()


def domain_profiles():
    configured = current_app.config.get("MEMORY_DOMAIN_PROFILES")
    if configured:
        return configured
    path = os.environ.get("MEMORY_DOMAIN_PROFILES", "").strip()
    if path:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    return DEFAULT_PROFILES


def store():
    root = (current_app.config.get("MEMORY_STATE_DIR")
            or os.environ.get("MEMORY_STATE_DIR")
            or os.environ.get("WIKI_STATE_DIR")
            or Path(__file__).parent / "data" / "memory")
    return create_store(root, domain_profiles=domain_profiles())


@memory.before_request
def require_token():
    expected = service_token()
    if not expected:
        raise ServiceUnavailable("服务未配置 MEMORY_SERVICE_TOKEN，已拒绝所有请求。")
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or token.strip() != expected:
        raise Unauthorized("请携带 Authorization: Bearer <token>。")


def payload():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BadRequest("请提交 JSON 对象。")
    return data


def field(data, key):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise BadRequest(f"{key} 需要填写文本。")
    return value


def timestamp(data):
    if "timestamp" not in data:
        return datetime.now().astimezone().isoformat()
    value = field(data, "timestamp")
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise BadRequest("timestamp 需要使用 ISO 8601 时间格式。") from exc
    return value


@memory.get("/health")
def health():
    """鉴权后的健康检查：返回模式与身份档案，不含任何状态数据。"""
    return jsonify(mode=llm_service.mode(), domains=domain_profiles())


@memory.post("/write")
def write():
    data = payload()
    user_msg = field(data, "user_msg")
    turn_id = field(data, "turn_id")
    assistant_msg = data.get("assistant_msg", "")
    if not isinstance(assistant_msg, str):
        raise BadRequest("assistant_msg 需要使用文本。")
    when = timestamp(data)
    if llm_service.mode() != "live":
        raise ServiceUnavailable("写入需要配置模型密钥（OPENAI_API_KEY 等）。")
    return jsonify(snapshot=store().write(when, user_msg, assistant_msg, turn_id=turn_id))


@memory.post("/query")
def query():
    data = payload()
    question = field(data, "user_query")
    domain = data.get("domain")
    if domain not in (None, "research", "work", "cross_domain"):
        raise BadRequest("domain 应为 research、work 或 cross_domain。")
    when = timestamp(data)
    if llm_service.mode() != "live":
        raise ServiceUnavailable("查询需要配置模型密钥（OPENAI_API_KEY 等）。")
    return jsonify(store().query(when, question, domain))


@memory.get("/snapshot")
def snapshot():
    revision = request.args.get("revision")
    if revision is not None:
        try:
            revision = int(revision)
        except ValueError as exc:
            raise BadRequest("revision 需要是整数。") from exc
    state = store().snapshot(revision)
    return jsonify(snapshot=state, receipt=store().receipt(state["revision"]))


@memory.errorhandler(RevisionConflict)
def conflict(error):
    return jsonify(error=str(error)), 409


@memory.errorhandler(ValidationError)
def invalid(error):
    return jsonify(error=str(error)), 422


@memory.errorhandler(LLMError)
def model_error(error):
    return jsonify(error=str(error)), 502