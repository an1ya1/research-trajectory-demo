"""Local HTTP entry points for the personal state store and the isolated example."""

import os
import sys
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

# 直接以 backend/app.py 启动时，把仓库根目录加入搜索路径，保证顶层核心包可导入。
_ROOT = str(Path(__file__).resolve().parents[1])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from flask import Blueprint, current_app, jsonify, request
from werkzeug.exceptions import BadRequest, ServiceUnavailable

from memory_core.api import create_store
from memory_core.state_engine import RevisionConflict, StateEngine, ValidationError

if __package__:
    from . import llm_service
    from .wiki_state.agent import WikiStateAgent
    from .wiki_state.eval_day_sim import run_day
else:
    import llm_service
    from wiki_state.agent import WikiStateAgent
    from wiki_state.eval_day_sim import run_day


wiki = Blueprint("wiki", __name__, url_prefix="/api/wiki")


def engine():
    root = current_app.config.get("WIKI_STATE_DIR") or os.environ.get("WIKI_STATE_DIR")
    return create_store(root or Path(__file__).parent / "data" / "wiki")


def live_agent(store):
    if llm_service.mode() != "live":
        raise ServiceUnavailable("自由输入需要在后端配置 OPENAI_API_KEY。离线可使用示例回放。")
    return store.agent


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


def state_response(store, state):
    return jsonify(snapshot=state, receipt=store.receipt(state["revision"]),
                   live_available=llm_service.mode() == "live")


@wiki.get("")
def current_state():
    store = engine()
    return state_response(store, store.snapshot())


@wiki.post("/turns")
def write_turn():
    data = payload()
    user_msg = field(data, "user_msg")
    turn_id = field(data, "turn_id")
    assistant_msg = data.get("assistant_msg", "")
    if not isinstance(assistant_msg, str):
        raise BadRequest("assistant_msg 需要使用文本。")
    field(data, "timestamp")
    when = timestamp(data)
    store = engine()
    snapshot = live_agent(store).ingest({"turn_id":turn_id,"timestamp":when,"user":user_msg,
                                         "assistant":assistant_msg,"domain_hint":None})
    return state_response(store, snapshot)


@wiki.post("/query")
def query_state():
    data = payload()
    question = field(data, "user_query")
    domain = data.get("domain")
    if domain not in (None, "research", "work", "cross_domain"):
        raise BadRequest("请选择科研、工作或跨域查询。")
    when = timestamp(data)
    return jsonify(live_agent(engine()).query(when, question, domain))


@lru_cache(maxsize=1)
def scripted_example():
    with TemporaryDirectory(prefix="wiki-demo-") as root:
        result = run_day(Path(root))
    return {key: result[key] for key in ("mode", "turns", "queries")}


@wiki.get("/demo")
def demo():
    return jsonify(scripted_example())


@wiki.errorhandler(RevisionConflict)
def conflict(error):
    return jsonify(error=str(error)), 409


@wiki.errorhandler(ValidationError)
def invalid_patch(error):
    return jsonify(error=str(error)), 422
