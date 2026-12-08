"""Matched single-retry experiment using frozen answer inputs and the v4 recovery checks."""
import argparse
import copy
from getpass import getpass
import importlib.util
import json
import os
from pathlib import Path
import sys

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
B15 = OUT.parent / "2026-12-03-oracle-recovery/cells/oracle_original/running/last_work/research"
FIXTURES = OUT / "fixtures"
ARMS = ("native", "visible_rewrite", "preserve")
CASES = ("B15", "H01", "H02", "H03", "H04")
SUFFIX = "\n请严格按约定格式返回一个完整的 json 对象。"
STRUCTURE = (
    "正文先用两个以句号收束的肯定事实句交代科研断点与环境。第三句再提出行动建议。",
    "开头两句过长。只留具名方法、提交位置、写作断点，以及当前环境与下个硬约束。",
)
GENERIC = "请依据同一份记录和校验提示，重新写出完整的回答 JSON。"
PRESERVE = ("请依据同一份记录和校验提示，修改这份首稿并返回完整的回答 JSON。只调整需要修正的表达和句式，"
            "保留首稿中有记录支持的事实及其时间范围。删掉或修正与记录不符、缺乏依据的内容。")

spec = importlib.util.spec_from_file_location("frozen_grid", OUT.parent / "2026-12-03-bootstrap-switch-grid/run.py")
grid = importlib.util.module_from_spec(spec)
spec.loader.exec_module(grid)
from backend.wiki_state import parttime_reader
from backend.wiki_state.agent import _required_string, llm_service
from backend.wiki_state.deepseek_client import parse_json_object


def rel(path):
    return path.relative_to(ROOT).as_posix()


def read_b15_packet(number):
    return grid.read(B15 / "messages" / f"{number:02d}_answer_request.json")


def describe(file):
    return {"path": rel(file), "sha256": grid.digest(file)}


def packet(payload):
    base = read_b15_packet(1)
    base["messages"][1]["content"] = json.dumps(payload, ensure_ascii=False)
    return base


def retry_packet(first, content, error, arm):
    ret = copy.deepcopy(first)
    prompt = ret["messages"][0]["content"]
    assert prompt.endswith(SUFFIX)
    ret["messages"][0]["content"] = prompt[:-len(SUFFIX)] + "\n须更正 JSON 格式或字段：" + error + SUFFIX
    if arm != "native":
        ret["messages"].extend([{"role": "assistant", "content": content},
                                {"role": "user", "content": GENERIC if arm == "visible_rewrite" else PRESERVE}])
    return ret


def assess(content, records, payload):
    # Same checks, order and parameters as StateAdjudicatedWikiAgent's v4
    # research/recovery check_answer. Parsing and blank-field checks precede them.
    text = ""
    try:
        answer = parse_json_object(content)
        text = _required_string(answer, "final_response")
        stamp = payload["timestamp"]
        assert payload["calendar"] == parttime_reader.calendar_dates(stamp)
        parttime_reader.check_calendar(text, stamp, payload["calendar"], allow_past=True)
        parttime_reader.check_recovery_opening(text, records, stamp)
        if "selected_ids" in answer:
            allowed = {row["id"] for row in payload["items"]}
            resources = {r["id"] for values in payload["shared_resource"].values() if isinstance(values, list)
                         for r in values if "id" in r}
            parttime_reader.selected_items(answer["selected_ids"], allowed, resources)
    except (llm_service.LLMError, ValueError, KeyError, TypeError) as exc:
        return text, str(exc)
    return text, None


def receipt(prefix, expected):
    paths = {key: prefix.with_name(prefix.name + "_" + key + ".json") for key in ("request", "reply", "usage")}
    assert grid.read(paths["request"]) == expected
    assert grid.read(paths["usage"])["http_status"] == 200
    reply = grid.read(paths["reply"])
    assert reply["model"] in (grid.MODEL, "deepseek-v4-flash")
    return reply["content"], {k: describe(p) for k, p in paths.items()}


def completion(directory, expected, key, archived=None):
    grid.save(directory / "packet.json", expected)
    if archived:
        return receipt(archived, expected)
    for reply in sorted((directory / "messages").glob("*_answer_reply.json")):
        return receipt(reply.with_name(reply.name.removesuffix("_reply.json")), expected)
    if key is None:
        return None, None
    client = grid.RecordedClient(key, directory)
    client._complete(expected["messages"], True, stage="answer", attempt=1)
    reply, = client.directory.glob("*_answer_reply.json")
    return receipt(reply.with_name(reply.name.removesuffix("_reply.json")), expected)


def case_inputs(case):
    if case == "B15":
        packet0 = read_b15_packet(1)
        snap = grid.new_state(None, grid.branch_path("running", "last_work") / "state").engine.snapshot()
        payload = json.loads(packet0["messages"][1]["content"])
        records = snap["research"]["items"]
        content, source = receipt(B15 / "messages/01_answer", packet0)
        return payload, records, content, source
    path = FIXTURES / (case + ".json")
    data = grid.read(path)
    assert data["id"] == case and data["payload"]["target_domain"] == "research"
    payload = data["payload"]
    assert set(payload) == set(json.loads(read_b15_packet(1)["messages"][1]["content"]))
    assert payload["stage"] == "answer"
    records = data["records"]
    assert {row["id"] for row in records if row["status"] in ("ACTIVE","PAUSED")} == {r["id"] for r in payload["items"]}
    return payload, records, json.dumps(data["challenge_draft"], ensure_ascii=False), {"fixture": describe(path)}


def initial_record(case, stratum, content, source, records, payload):
    text, error = assess(content, records, payload)
    initial = {"case_id": case, "stratum": stratum, "initial_text": text, "initial_error": error,
               "eligible": error in STRUCTURE, "source": source}
    grid.save(OUT / "cells" / case / stratum / "initial.json", initial)
    return initial


def evaluate(case, stratum, first, content, initial, records, payload, key):
    states = []
    for arm in ARMS:
        cell = OUT / "cells" / case / stratum / arm
        cell.mkdir(parents=True, exist_ok=True)
        expected = retry_packet(first, content, initial["initial_error"], arm)
        archived = B15 / "messages/02_answer" if (case, arm) == ("B15", "native") else None
        with grid._write_lock(cell / ".lock"):
            result, source = completion(cell, expected, key, archived)
            if result is None:
                states.append("pending")
                continue
            text, error = assess(result, records, payload)
            if archived:
                assert error is None and text == grid.read(B15 / "answer.json")["text"]
            row = {**initial, "arm": arm, "retry_text": text, "delivered": error is None,
                   "validation_error": error, "retry_source": source}
            grid.save(cell / "result.json", row)
            states.append("delivered" if error is None else "rejected")
    print(case, stratum, "/".join(states), flush=True)


def run_case(case, key):
    payload, records, content, source = case_inputs(case)
    first = packet(payload)
    stratum = "archived" if case == "B15" else "challenge"
    start = initial_record(case, stratum, content, source, records, payload)
    assert start["eligible"], (case, start["initial_error"])
    evaluate(case, stratum, first, content, start, records, payload, key)
    if case == "B15":
        return
    directory = OUT / "cells" / case / "natural"
    directory.mkdir(parents=True, exist_ok=True)
    with grid._write_lock(directory / ".initial.lock"):
        content, source = completion(directory / "initial_call", first, key)
        if content is None:
            return
        start = initial_record(case, "natural", content, source, records, payload)
    if start["eligible"]:
        evaluate(case, "natural", first, content, start, records, payload, key)
    else:
        print(case, "natural", "no matched retry:", start["initial_error"] or "accepted", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--prepare", action="store_true")
    modes.add_argument("--live", action="store_true")
    parser.add_argument("--cases", nargs="+", choices=CASES, default=CASES)
    args = parser.parse_args()
    frozen = [Path(__file__).resolve(), OUT / "protocol.md", OUT / "scoring-plan.md",
              ROOT / "backend/wiki_state/parttime_reader.py", ROOT / "backend/wiki_state/parttime_agents.py",
              ROOT / "backend/wiki_state/deepseek_client.py", Path(grid.__file__).resolve()]
    grid.save(OUT / "method_manifest.json", {rel(p): grid.digest(p) for p in frozen})
    key = None
    if args.live:
        key = os.environ.get("DEEPSEEK_API_KEY") or getpass("DeepSeek token (hidden): ")
        if not key.strip():
            raise SystemExit("Missing DeepSeek token.")
        grid.use_windows_proxy()
    for case in args.cases:
        run_case(case, key)


if __name__ == "__main__":
    main()
