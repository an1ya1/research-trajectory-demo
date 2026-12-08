"""Offline evidence verification for the original three readers and 24 grid outputs."""
import argparse
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import sys

OUT = Path(__file__).resolve().parent
O = OUT.parent
ROOT = O.parent
sys.path.insert(0, str(ROOT))
from backend.wiki_state.parttime_agents import DIRECT_ANSWER
from backend.wiki_state.parttime_retrieval import retrieve_notes
from backend.wiki_state.deepseek_client import parse_json_object

BASE = O / "v4-doctor-week-03"
OLD = O / "round1_2x2_p5_paired/week_03"
PAIR = O / "2026-12-03-bootstrap-pair"
STATES = ("completed", "running")
ORDERS = ("last_work", "last_research")
WORDS = ("mentor_only", "explicit_thesis")
METHODS = ("raw", "static", "state")
SEALS = {
    "base": "979dfa87f94a652025da3f1fa9233cff433b9062a79eb08c3f49639bac42cc2c",
    "completed": "d6be7afd22fb1d6b58a9ae2f25318cdc41af02b32760ae33cac36f7cf7e25eef",
    "running": "4a30b9b833bcbab9e6203231357808704d6e2252cd4aaef91d060013d5620f29",
}
LAST_TIME = "2026-12-18 14:00"
QUERY_TIME = "2026-12-18 14:20"
MAIN = "exp_psm_cox_main"
STATUS_TEXT = {"completed": "已跑完", "running": "仍在运行"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def tree_hash(path):
    assert path.is_dir(), str(path)
    digest = sha256()
    for file in sorted(f for f in path.rglob("*") if f.is_file()):
        digest.update(file.relative_to(path).as_posix().encode() + b"\0" + sha256(file.read_bytes()).digest())
    return digest.hexdigest()


def prefix(state):
    return PAIR / "deepseek" / state / "state/revisions"


def source_check():
    assert tree_hash(BASE / "revisions/00000032") == SEALS["base"]
    manifest = read(PAIR / "source_manifest.json")
    for relative, digest in manifest.items():
        assert sha256((ROOT / relative).read_bytes()).hexdigest() == digest, relative
    for state in STATES:
        assert tree_hash(prefix(state) / "00000032") == SEALS["base"]
        assert tree_hash(prefix(state) / "00000033") == SEALS[state]


def expected(state, order):
    original = read(BASE / "scenario.json")
    original_pair = read(OLD / order / "scenario.json")
    assert original_pair["turns"][:32] == original["turns"]
    assert original_pair["static_seed_notes"] == original["static_seed_notes"]
    assert len(original["static_seed_notes"]) == 20
    update = read(PAIR / "design" / f"{state}.json")["new_turns"][0]
    assert update["timestamp"] == LAST_TIME and update["domain_hint"] == "research"
    last = [{**turn, "turn_id": n, "timestamp": f"2026-12-18 14:{time}"}
            for turn, n, time in zip(original_pair["turns"][-2:], (34, 35), ("10", "12"))]
    probes = {p["probe_id"].removeprefix("P5_"): {"timestamp": QUERY_TIME, "query": p["query"]}
              for p in original_pair["probes"] if p["probe_id"] in ("P5_mentor_only", "P5_explicit_thesis")}
    assert set(probes) == set(WORDS)
    turns = original["turns"] + [update] + last
    notes = original["static_seed_notes"] + [
        {"note_id": f"turn_{t['turn_id']}", "domain_hint": t["domain_hint"], "timestamp": t["timestamp"],
         "content": t["user"]} for t in turns]
    return turns, probes, notes


def verify_design(spec, state, order, turns, probes):
    actual = spec["branches"][state][order]
    assert actual["new_turns"] == turns[-3:]
    for word in WORDS:
        for k,v in probes[word].items():
            assert actual["probes"][word][k] == v


def recorded_calls(parent):
    """Associate each attempt with its response and the provider-reported input usage."""
    records = []
    for req in sorted((parent / "messages").glob("*_request.json")):
        request = read(req)
        stem = req.name.removesuffix("_request.json")
        assert request["model"] == "deepseek-flash" and request["temperature"] == 0
        assert request["max_tokens"] == 8192 and request["thinking"] == {"type":"disabled"}
        reply_file = req.with_name(stem + "_reply.json")
        usage_file = req.with_name(stem + "_usage.json")
        reply = read(reply_file) if reply_file.exists() else None
        usage = read(usage_file) if usage_file.exists() else None
        if reply is not None:
            assert reply["model"] in ("deepseek-flash", "deepseek-v4-flash"), reply_file
            assert isinstance(reply["content"], str) and reply["content"].strip()
            assert usage and usage["http_status"] == 200 and type(usage["prompt_tokens"]) is int
            assert usage["prompt_tokens"] > 0, usage_file
        records.append({"file":req.relative_to(OUT).as_posix(), "stage":request["stage"],
                        "request":request, "reply":reply, "usage":usage})
    assert records, str(parent)
    return records


def call_stats(calls):
    return {"attempt_files":len(calls), "provider_content_replies":sum(bool(r["reply"]) for r in calls),
            "reported_prompt_tokens":sum((r["usage"] or {}).get("prompt_tokens") or 0 for r in calls)}


def verify_branch(state, order, turns):
    branch = OUT / "branches" / state / order
    revisions = branch / "state/revisions"
    if (revisions / "00000032").exists():
        assert tree_hash(revisions / "00000032") == SEALS["base"]
    assert tree_hash(revisions / "00000033") == SEALS[state]
    for n in range(33,36):
        tip = revisions / f"{n:08}"
        journal = read(tip / "turn.json")
        t = turns[n-1]
        assert (int(journal["turn_id"]),journal["user_msg"],journal["timestamp"],journal["assistant_msg"]) == (
            n,t["user"],t["timestamp"],t["assistant"])
    tip = revisions / "00000035/state_store"
    stores = {n:read(tip / name) for n,name in [
        ("research","research_wiki.json"),("work","work_wiki.json"),("resource","shared_resource.json")]}
    main = next(r for r in stores["research"]["items"] if r["id"] == MAIN)
    assert stores["resource"]["single_slots"]["current_active_domain"]["value"] == turns[-1]["domain_hint"]
    write_calls = []
    for n in (34,35):
        calls = recorded_calls(branch / "writes" / str(n))
        for r in calls:
            packet = request_payload(r)
            assert packet["user_msg"] == turns[n-1]["user"] and packet["timestamp"] == turns[n-1]["timestamp"]
            if r["reply"]:
                usage = read(OUT / r["file"].replace("_request.json","_write_usage.json"))[-1]
                assert usage["http_status"] == 200 and usage["prompt_tokens"] == r["usage"]["prompt_tokens"]
                assert type(usage["completion_tokens"]) is int and usage["completion_tokens"] > 0
        stages = {r["stage"] for r in calls if r["reply"]}
        assert "extract" in stages
        if "adjudicate" not in stages:
            receipt = read(revisions / f"{n:08}" / "turn.json")
            assert receipt["extraction"]["state_candidates"] == [] and receipt["decision"]["ops"] == []
        write_calls.extend(calls)
    return stores, {"condition":state,"order":order,"r35_tree_sha256":tree_hash(revisions / "00000035"),
                    "latest_domain":turns[-1]["domain_hint"],"main_item_content":main["content"],
                    "main_item_updated_at":main.get("updated_at"),"writing":call_stats(write_calls)}


def request_payload(rec):
    return json.loads(rec["request"]["messages"][1]["content"])


def verify_cell(state, order, word, method, turns, probe, notes, stores):
    path = OUT / "cells" / state / order / word / method
    ans = read(path / "answer.json")
    assert ans["status"] in ("ok", "validation_abstention")
    assert (ans["status_condition"],ans["order"],ans["wording"],ans["system"]) == (state,order,word,method)
    calls = recorded_calls(path)
    answer_calls = [r for r in calls if r["stage"]=="answer" and r["reply"]]
    assert all((request_payload(r)["timestamp"],request_payload(r)["user_query"]) == (QUERY_TIME,probe["query"]) for r in calls)
    row = {"condition":state,"order":order,"wording":word,"system":method,"outcome":ans["status"],
           "answer_file":(path / "answer.json").relative_to(OUT).as_posix(),
           "final_input_file":None,"usage":call_stats(calls)}
    if not answer_calls:
        assert method == "state" and ans["status"] == "validation_abstention"
        checkpoint = read(next((path / "read_checkpoints").glob("*.json")))
        assert "answer" not in checkpoint["stages"] and checkpoint["validation_failures"]
        row.update(model_route=checkpoint["stages"].get("route",{}).get("target_domain"),executed_domain=None,
                   scholarly_rule_overrode=None, latest_log_visible=None, validation_failures=checkpoint["validation_failures"])
        return row
    chosen = answer_calls[-1]
    payload = request_payload(chosen)
    row["final_input_file"] = chosen["file"]
    if method in ("raw","static"):
        assert chosen["request"]["messages"][0]["content"] == DIRECT_ANSWER
        assert ans["text"] == chosen["reply"]["content"]
        if method == "raw":
            expected_history = "\n\n".join(f"[{t['timestamp']}]\n用户：{t['user']}\n助手：{t['assistant']}" for t in turns)
            assert payload["history"] == expected_history
            row["latest_log_visible"] = True
        else:
            hits = retrieve_notes(probe["query"],notes)
            wanted = [{k:n[k] for k in ("domain_hint","timestamp","content")} for n,_ in hits]
            assert payload["notes"] == wanted
            ids = [n["note_id"] for n,_ in hits]
            trace = read(path / "static_retrieval.json")
            assert len(trace) == 1
            fetched = next(iter(trace.values()))
            assert [n["note_id"] for n in fetched] == ids
            assert [n["score"] for n in fetched] == [score for _,score in hits]
            row.update(retrieved_ids=ids, latest_log_visible="turn_33" in ids)
    else:
        checkpoints = list((path / "read_checkpoints").glob("*.json"))
        assert len(checkpoints) == 1
        cp = read(checkpoints[0]); route = cp["stages"]["route"]
        route_calls = [r for r in calls if r["stage"]=="route" and r["reply"]]
        assert any(parse_json_object(r["reply"]["content"]) == route for r in route_calls)
        if ans["status"] == "ok":
            assert cp["stages"]["answer"]["final_response"] == ans["text"]
            final = parse_json_object(chosen["reply"]["content"])
            assert final["final_response"].strip() == ans["text"].strip()
        else:
            assert cp["validation_failures"] and "answer" not in cp["stages"]
        assert payload["target_domain"] == "research" and "导师" in probe["query"]
        viewed = next((v for v in payload["items"] if v.get("id")==MAIN),{})
        work_ids = {i["id"] for i in stores["work"]["items"]}
        overlap = [i.get("id") for k in ("items","matched_premises","affected_deliverables")
                   for i in payload.get(k,[]) if i.get("id") in work_ids]
        row.update(model_route=route["target_domain"], executed_domain=payload["target_domain"],
                   scholarly_rule_overrode=route["target_domain"]!=payload["target_domain"],
                   model_scope=route["resource_scope"],work_item_ids=overlap,
                   shared_resources=payload.get("shared_resource",{}),main_item_content=viewed.get("content"),
                   main_item_updated_at=viewed.get("updated_at"),validation_failures=cp["validation_failures"])
        rejected = [r for r in answer_calls if r is not chosen or ans["status"]!="ok"]
        failures = [failure for failure in cp["validation_failures"] if failure["stage"]=="answer"]
        assert len(rejected) == len(failures)
        row["discarded_answer_attempts"] = [
            {"provider_response":r["file"].replace("_request.json","_reply.json"),"reason":failure["error"]}
            for r,failure in zip(rejected,failures)]
        row["latest_log_visible"] = (STATUS_TEXT[state] in viewed.get("content","") and "未核对" in viewed.get("content",""))
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--design-only",action="store_true")
    args=parser.parse_args()
    source_check()
    spec = read(OUT / "design.json")
    manifest = read(OUT / "manifest.json")
    assert all(sha256((ROOT / name).read_bytes()).hexdigest() == digest for name,digest in manifest.items())
    rows, branches = [], []
    for st,order in product(STATES,ORDERS):
        turns,probes,notes = expected(st,order)
        verify_design(spec,st,order,turns,probes)
        if args.design_only:
            continue
        stores, br = verify_branch(st,order,turns)
        branches.append(br)
        for word,method in product(WORDS,METHODS):
            rows.append(verify_cell(st,order,word,method,turns,probes[word],notes,stores))
    if args.design_only:
        print("Independent matched-design check passed for all four histories and eight probes.")
        return
    assert len(rows) == len({r["answer_file"] for r in rows}) == 24
    paired = {}
    for order,word in product(ORDERS,WORDS):
        pair = {}
        for method in ("raw","static"):
            packets = []
            for st in STATES:
                r = next(x for x in rows if (x["condition"],x["order"],x["wording"],x["system"]) ==
                         (st,order,word,method))
                packets.append(read(OUT / r["final_input_file"])["messages"])
            if method == "raw":
                original = json.dumps(packets[0],ensure_ascii=False)
                assert original.count("Bootstrap 验证已经跑完，结果还没核对") == 1
                assert original.replace("Bootstrap 验证已经跑完，结果还没核对","Bootstrap 验证仍在运行，结果还没核对") == json.dumps(packets[1],ensure_ascii=False)
                pair["raw_only_status_differs"] = True
            else:
                pair["static_inputs_identical"] = packets[0] == packets[1]
        paired[f"{order}/{word}"] = pair
    state_rows = [r for r in rows if r["system"] == "state"]
    all_stats = [r["usage"] for r in rows] + [b["writing"] for b in branches]
    report={"verified_cells":len(rows),"ok_answers":sum(r["outcome"]=="ok" for r in rows),
            "prefix_tree_sha256":SEALS,"branches":branches,"matched_inputs":paired,
            "new_run_totals":{k:sum(s[k] for s in all_stats) for k in all_stats[0]},
            "state_router_overrides":sum(r["scholarly_rule_overrode"] is True for r in state_rows),"cells":rows}
    dest = OUT / "diagnostics.json"
    dest.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"Verified {report['verified_cells']} cells, {report['ok_answers']} accepted answers.")


if __name__ == "__main__":
    main()
