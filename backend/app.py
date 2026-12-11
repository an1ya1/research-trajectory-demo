"""Local, single-process Flask server for the research trajectory demo."""

import json
import math
import os
import re
from contextlib import contextmanager
from pathlib import Path
from threading import RLock

from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
from werkzeug.exceptions import BadRequest, HTTPException, NotFound

if __package__:
    from . import llm_service
    from .constraint_schema import validate_constraints
    from .memory_service import memory
    from .migrate_v1_to_v2 import migrate_workspace, write_workspace_file
    from .seed_data import CONSTRAINT_PRESETS, make_seed
    from .wiki_api import wiki
else:
    import llm_service
    from constraint_schema import validate_constraints
    from memory_service import memory
    from migrate_v1_to_v2 import migrate_workspace, write_workspace_file
    from seed_data import CONSTRAINT_PRESETS, make_seed
    from wiki_api import wiki


WORKSPACE_PATH = Path(os.environ.get("WORKSPACE_PATH") or Path(__file__).parent / "data" / "workspace.json")
FACETS = ("problem_rq", "proposed_design", "evaluation_method", "contribution_impact")
NODE_TYPES = ("RQ", "I", "IN", "C", "L", "R")
STATUSES = ("active", "abandoned_epistemic", "blocked_by_constraint")
lock = RLock()
app = Flask(__name__)
app.register_blueprint(wiki)
app.register_blueprint(memory)
FRONTEND_DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"
app.json.ensure_ascii = False
CORS(app, resources={r"/api/.*": {"origins": [r"^https?://(?:localhost|127\.0\.0\.1)(?::\d+)?$"]}},
     expose_headers=["X-LLM-Mode"])


def write_workspace(data):
    write_workspace_file(WORKSPACE_PATH, data)


def load_workspace():
    with lock:
        if not WORKSPACE_PATH.exists():
            data = make_seed()
            write_workspace(data)
            return data
        return migrate_workspace(WORKSPACE_PATH)


@contextmanager
def transaction():
    # Serialize the full read/modify/write cycle, including generation, so a reset,
    # drag or second evolution cannot invalidate the inputs or allocate the same ID.
    with lock:
        data = load_workspace()
        yield data
        write_workspace(data)


@app.after_request
def mode_header(response):
    response.headers["X-LLM-Mode"] = llm_service.mode()
    return response


@app.errorhandler(HTTPException)
def api_error(error):
    return jsonify(error=error.description), error.code


@app.get("/")
def web_workspace():
    if not (FRONTEND_DIST / "index.html").is_file():
        raise NotFound("请先在 frontend 目录运行 npm run build，或通过 Vite 开发服务打开工作台。")
    return send_from_directory(FRONTEND_DIST, "index.html")


@app.get("/assets/<path:name>")
def web_asset(name):
    return send_from_directory(FRONTEND_DIST / "assets", name)


@app.errorhandler(llm_service.LLMError)
def model_error(error):
    return jsonify(error=str(error)), 502


@app.errorhandler(OSError)
@app.errorhandler(json.JSONDecodeError)
def storage_error(error):
    app.logger.exception("Workspace storage error")
    return jsonify(error="无法读写工作区，请检查数据文件和目录权限。"), 500


def body():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise BadRequest("请求体必须为 JSON 对象。")
    return payload


def text_field(value, name, allow_empty=False):
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise BadRequest(f"{name} 必须为{'有效' if allow_empty else '非空'}文本。")
    return value


def node_title(value, generated=False):
    error = llm_service.LLMError if generated else BadRequest
    if not isinstance(value, str) or not value.strip():
        raise error("节点标题必须为非空文本。")
    value = value.strip()
    chinese = re.search(r"[\u3400-\u9fff]", value)
    length = len(re.sub(r"\s+", "", value)) if chinese else len(value.split())
    if length >= 15:
        raise error("节点标题需少于 15 个中文字或 15 个英文单词。")
    return value


def bool_field(payload, key):
    value = payload.get(key, False)
    if not isinstance(value, bool):
        raise BadRequest(f"{key} 必须为布尔值。")
    return value


def find_node(data, key, idea=False):
    for node in data["nodes"]:
        if node["id"] == key:
            if idea and node["type"] != "I":
                raise BadRequest("只有想法节点支持此操作。")
            return node
    raise NotFound(f"节点 {key} 不存在。")


def new_id(records, prefix):
    suffixes = (item["id"][len(prefix):] for item in records if item["id"].startswith(prefix))
    return prefix + str(1 + max((int(i) for i in suffixes if i.isdigit()), default=0))


def time_index(data):
    index = data["next_temporal_index"]
    data["next_temporal_index"] = index + 1
    return index


def free_position(data, x=12, y=0):
    occupied = [item["position"] for item in data["nodes"]]
    while any(abs(p["x"] - x) < 250 and abs(p["y"] - y) < 150 for p in occupied):
        x += 318
    return {"x": x, "y": y}


def apply_fields(node, fields):
    if "title" in fields:
        node["title"] = node_title(fields["title"])
    if "summary" in fields:
        node["summary"] = text_field(fields["summary"], "summary", allow_empty=True)
    if "position" in fields:
        p = fields["position"]
        if not isinstance(p, dict) or any(type(p.get(axis)) not in (int, float)
                                          or abs(p[axis]) > 1e12 or not math.isfinite(p[axis])
                                          for axis in ("x", "y")):
            raise BadRequest("position 需要有限数值 x 和 y。")
        node["position"] = {axis: p[axis] for axis in ("x", "y")}
    if "facets" in fields:
        updates = fields["facets"]
        if not isinstance(updates, dict) or any(key not in FACETS for key in updates):
            raise BadRequest("facets 包含无效切面。")
        if updates and node["type"] != "I":
            raise BadRequest("想法切面仅适用于 I 节点。")
        if any(node["facets"].get(key) != value for key, value in updates.items()):
            node.pop("resource_estimate", None)
        for key, value in updates.items():
            node["facets"][key] = text_field(value, key, allow_empty=True)
    status = fields.get("status", node["status"])
    if status not in STATUSES:
        raise BadRequest("无效的节点状态。")
    reason = None
    if status != "active":
        reason = text_field(fields.get("abandon_reason", node["abandon_reason"]), "abandon_reason")
    node.update(status=status, abandon_reason=reason)


def create_node(data, kind, title, origin, fields, position):
    node = {"id": new_id(data["nodes"], kind), "type": kind, "source_origin": origin,
            "temporal_index": time_index(data), "title": title, "summary": "",
            "facets": dict.fromkeys(FACETS, "") if kind == "I" else {},
            "status": "active", "abandon_reason": None, "position": position}
    apply_fields(node, fields)
    data["nodes"].append(node)
    return node


@app.get("/api/workspace")
def workspace():
    return jsonify(**load_workspace(), constraint_presets=CONSTRAINT_PRESETS)


@app.post("/api/workspace/reset")
def reset():
    with lock:
        if WORKSPACE_PATH.exists():
            load_workspace()  # Back up a legacy workspace even if reset is the first request.
        data = make_seed()
        write_workspace(data)
    return jsonify(**data, constraint_presets=CONSTRAINT_PRESETS)


@app.put("/api/constraints")
def update_constraints():
    payload = body()
    fields = payload.get("researcher_constraints", {k: v for k, v in payload.items() if k != "check_impact"})
    if not isinstance(fields, dict):
        raise BadRequest("researcher_constraints 必须为对象。")
    check = bool_field(payload, "check_impact")
    with transaction() as data:
        constraints = {**data["researcher_constraints"], **fields}
        try:
            validate_constraints(constraints)
        except ValueError as error:
            raise BadRequest(str(error)) from error
        data["researcher_constraints"] = constraints
        active_ideas = [n for n in data["nodes"] if n["status"] == "active" and n["type"] == "I"]
        impacts = llm_service.check_impact(active_ideas, constraints) if check else []
    return jsonify(researcher_constraints=constraints, impacts=impacts)


@app.post("/api/papers/ingest")
def ingest():
    payload = body()
    paper = {key: text_field(payload.get(key), key) for key in ("title", "authors_year", "abstract")}
    paper["facets"] = llm_service.parse_paper(paper["title"], paper["authors_year"], paper["abstract"])
    with transaction() as data:
        short_title = paper["title"] if len(paper["title"]) < 15 else paper["title"][:13] + "…"
        node = create_node(data, "L", short_title, "literature", {"summary": paper["abstract"]},
                           free_position(data, y=210))
        paper["id"] = node["id"]
        data["papers"].append(paper)
    return jsonify(paper=paper, node=node), 201


@app.post("/api/nodes")
def add_node():
    fields = body()
    kind = fields.get("type")
    if kind not in NODE_TYPES:
        raise BadRequest("无效的节点类型。")
    title = node_title(fields.get("title"))
    with transaction() as data:
        node = create_node(data, kind, title, "user", fields, free_position(data))
    return jsonify(node=node), 201


@app.put("/api/nodes/<node_id>")
def update_node(node_id):
    fields = body()
    with transaction() as data:
        node = find_node(data, node_id)
        apply_fields(node, fields)
    return jsonify(node=node)


@app.post("/api/nodes/<node_id>/suggestions")
def suggestions(node_id):
    data = load_workspace()
    node = find_node(data, node_id, idea=True)
    abandoned = [n for n in data["nodes"] if n["status"] != "active"]
    result = llm_service.suggest(node, data["researcher_constraints"], data["papers"], abandoned)
    return jsonify(result)


@app.post("/api/nodes/<node_id>/evolve")
def evolve(node_id):
    payload = body()
    facet = payload.get("target_facet")
    if facet not in FACETS:
        raise BadRequest("请选择有效的目标切面。")
    suggestion = text_field(payload.get("suggestion_text", ""), "suggestion_text", allow_empty=True)
    instruction = text_field(payload.get("user_instruction", ""), "user_instruction", allow_empty=True)
    if not (suggestion.strip() or instruction.strip()):
        raise BadRequest("请填写演化建议或用户指令。")
    block = bool_field(payload, "mark_parent_blocked")
    with transaction() as data:
        parent = find_node(data, node_id, idea=True)
        result = llm_service.evolve(parent, facet, suggestion, instruction, data["researcher_constraints"], data["papers"])
        generated = result["new_node"]
        change = result["transition"]
        # Copy directly from the persisted parent. Only one model-written facet can enter the graph.
        value = generated["facets"][facet]
        if value == parent["facets"][facet]:
            raise llm_service.LLMError("目标切面没有发生变化，请调整建议后重试。")
        facets = {**parent["facets"], facet: value}
        mentions = re.findall(r"@ref\[(L\d+)\]", "\n".join((value, change["reasoning"], suggestion, instruction)))
        cited = list(dict.fromkeys([*change["referenced_paper_ids"], *mentions]))
        if set(cited) - {p["id"] for p in data["papers"]}:
            raise llm_service.LLMError("演化结果引用了文献托盘外的论文。")
        position = free_position(data, parent["position"]["x"], parent["position"]["y"] + 230)
        title = node_title(generated.get("title"), generated=True)
        child = create_node(data, "I", title, "ai_suggestion", {"facets": facets}, position)
        child["resource_estimate"] = generated["resource_estimate"]
        edge = {
            "id": new_id(data["edges"], "E"), "source_ids": [node_id, *cited],
            "target_id": child["id"], "temporal_index": child["temporal_index"],
            "trigger_type": change["trigger_type"], "changed_facet": facet, "reasoning": change["reasoning"],
        }
        data["edges"].append(edge)
        if block:
            parent.update(status="blocked_by_constraint", abandon_reason=change["reasoning"])
    return jsonify(node=child, edge=edge), 201


@app.post("/api/brief/generate")
def generate_brief():
    keys = body().get("node_ids")
    if not isinstance(keys, list) or not keys or not all(isinstance(k, str) for k in keys):
        raise BadRequest("请在 node_ids 中提供至少一个节点编号。")
    data = load_workspace()
    nodes = [find_node(data, key) for key in dict.fromkeys(keys)]
    edges = [edge for edge in data["edges"] if edge["target_id"] in keys]
    markdown = llm_service.generate_brief(nodes, edges, data["researcher_constraints"], data["papers"])
    return jsonify(markdown=markdown)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, threaded=True)
