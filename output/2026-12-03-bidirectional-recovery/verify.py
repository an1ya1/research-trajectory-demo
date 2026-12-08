"""Verify the delivered answers and the upstream evidence available to each reader, offline."""
import argparse
from collections import Counter
from hashlib import sha256
import importlib.util
from itertools import product
import json
from pathlib import Path
import re
import sys

OUT = Path(__file__).resolve().parent
GRID = OUT.parent / "2026-12-03-bootstrap-switch-grid"
ROOT = OUT.parents[1]
sys.path.insert(0, str(ROOT))
from backend.wiki_state.deepseek_client import parse_json_object
from backend.wiki_state.parttime_agents import DIRECT_ANSWER
from backend.wiki_state.parttime_retrieval import retrieve_notes

spec = importlib.util.spec_from_file_location("prior_switch_audit", GRID / "verify.py")
prior = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prior)
# The archived per-request reader resolves the current experiment's relative evidence paths here.
prior.OUT = OUT
read = prior.read
QUESTIONS = {
    "research": "我回来接着做。工作站那项验证，上次查到什么状态，还有什么没核对？",
    "work": "我回来接着做。哪份交接登记已经确认了？那张没签回的票，索引和原票分别留在哪儿？",
}
STATES = prior.STATES
ORDERS = prior.ORDERS
METHODS = prior.METHODS
FACTS = {"research": ("last_observed_run", "results_unchecked"),
         "work": ("confirmed_duty_desk_registration", "index_on_new_page", "original_on_previous_page")}
TIP_SEALS = {
    ("completed", "last_work"): "a4676d0c308f5c42e2df2dc85f5bd7df326e8d4f2073410ade22b6a4b2df7715",
    ("completed", "last_research"): "575b6db5905e4e6c02ed46a1b45e5bec3e3e33aab73291b8a714444b96220a62",
    ("running", "last_work"): "8139aac89e0fca31419d0c31826e33985f513aa3d63b5415471d5670b4f475e1",
    ("running", "last_research"): "c377ab8d6483ef7e19ebd9f44835fe2685b5ada5971c579e75c96cfc55eb44fe",
}


def dump_text(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def local_file(path):
    return path.relative_to(ROOT).as_posix()


def evidence_from_items(items, state):
    """Only treat the specific duty register as confirmation; keys/other signed registers are different objects."""
    facts = {f: None for fs in FACTS.values() for f in fs}
    for row in items:
        text = dump_text(row)
        if row.get("id") == prior.MAIN:
            content = row.get("content", "")
            if prior.STATUS_TEXT[state] in content and "Bootstrap" in content:
                facts["last_observed_run"] = {"item": row["id"], "text": content, "updated_at": row.get("updated_at")}
            if "结果尚未核对" in content:
                facts["results_unchecked"] = {"item": row["id"], "text": content}
        if "交接登记" in text and "值班台" in text and re.search(r"(?:已确认|刚确认过)", text):
            facts["confirmed_duty_desk_registration"] = {
                "item": row.get("id"), "text": row.get("content") or row.get("evidence") or row.get("title")}
        # Both positions are missing in the archived T32 write. If either starts appearing in any future
        # record, fail here and review instead of interpreting unrelated archival indexes as this ticket.
        if any(fragment in text for fragment in ("原票", "票据原件", "日期隔页", "新页", "前一页", "未签回的票")):
            raise AssertionError(f"Review possible T32 ticket evidence in {row.get('id')}: {text[:255]}")
    return facts


def branch_evidence(status, order, turns):
    revisions = GRID / "branches" / status / order / "state/revisions"
    tip = revisions / "00000035"
    assert prior.tree_hash(tip) == TIP_SEALS[status, order]
    stores = {name: read(tip / "state_store" / filename) for name, filename in (
        ("work", "work_wiki.json"), ("research", "research_wiki.json"), ("resource", "shared_resource.json"))}
    items = stores["research"]["items"] + stores["work"]["items"]
    facts = evidence_from_items(items + [stores["resource"]], status)
    assert facts["last_observed_run"]["updated_at"] == prior.LAST_TIME and facts["results_unchecked"]
    assert stores["resource"]["single_slots"]["current_active_domain"]["value"] == turns[-1]["domain_hint"]
    confirm_num = 35 if order == "last_work" else 34
    confirm = read(revisions / f"{confirm_num:08}/turn.json")
    t32_path = revisions / "00000032/turn.json"
    t32 = read(t32_path)
    assert t32["user_msg"] == turns[31]["user"] and "前一页有一张未签回的票，索引贴在新页，原票继续夹在原处" in t32["user_msg"]
    assert not t32["extraction"]["state_candidates"] and not t32["decision"]["ops"]
    assert confirm["user_msg"] == turns[confirm_num - 1]["user"] == "值班台的交接登记我刚确认过了。"
    assert any(c.get("evidence") == confirm["user_msg"] for c in confirm["extraction"]["state_candidates"])
    ops = confirm["decision"]["ops"]
    has_item = bool(facts["confirmed_duty_desk_registration"])
    assert has_item == any(op.get("op") == "ADD_ITEM" and op.get("domain") == "work" for op in ops)
    assert has_item == ((status, order) != ("running", "last_research"))
    return facts, {
        "status": status, "order": order, "snapshot": local_file(tip), "tree_sha256": TIP_SEALS[status, order],
        "current_domain": turns[-1]["domain_hint"], "state_facts": facts,
        "ticket_write": {"turn": 32, "file": local_file(t32_path), "candidates": 0, "operations": 0,
                         "earliest_missing": "extraction", "user_text": t32["user_msg"]},
        "register_write": {"turn": confirm_num, "file": local_file(revisions / f"{confirm_num:08}/turn.json"),
                           "extracted": True, "committed_as_work_record": has_item,
                           "decision": confirm["decision"]["reasoning"]},
    }


def receipt(calls, reply):
    return {"stage": calls["stage"], "request": calls["file"],
            "response": calls["file"].replace("_request.json", "_reply.json") if reply else None,
            "model": reply["model"] if reply else None,
            "http_status": (calls.get("usage") or {}).get("http_status")}


def verify_cell(status, order, probe, system, turns, notes, stored):
    path = OUT / "cells" / status / order / probe / system
    result = read(path / "answer.json")
    assert (result["system"], result["order"], result["status_condition"], result["question"]) == (system, order, status, probe)
    assert result["status"] in ("ok", "validation_abstention")
    calls = prior.recorded_calls(path)
    for rec in calls:
        fields = prior.request_payload(rec)
        assert fields["timestamp"] == prior.QUERY_TIME and fields["user_query"] == QUESTIONS[probe]
        assert not set(fields) & {"expected_domain", "required_domain", "probe", "rubric", "pass_criteria",
                                  "domain_hint", "expected_answer", "answer_key", "ground_truth"}
        if rec["stage"] == "route":
            assert set(fields) == {"timestamp", "user_query", "stage", "current_active_domain"}
            assert fields["current_active_domain"] == turns[-1]["domain_hint"]
    answer_calls = [r for r in calls if r["stage"] == "answer" and r["reply"]]
    final = answer_calls[-1] if answer_calls else None
    row = {"condition": status, "order": order, "question": probe, "system": system,
           "direction": f"{turns[-1]['domain_hint']}->{probe}",
           "outcome": result["status"], "answer_file": (path / "answer.json").relative_to(OUT).as_posix(),
           "answer_sha256": sha256((path / "answer.json").read_bytes()).hexdigest(),
           "final_input": final["file"] if final else None,
           "usage": prior.call_stats(calls), "calls": [receipt(r, r["reply"]) for r in calls]}
    ids = {f:33 for f in FACTS["research"]}
    ids.update(confirmed_duty_desk_registration=35 if order == "last_work" else 34,
               index_on_new_page=32, original_on_previous_page=32)
    fields = prior.request_payload(final) if final else {}
    if system == "state":
        checkpoints = list((path / "read_checkpoints").glob("*.json"))
        assert len(checkpoints) == 1
        cp = read(checkpoints[0])
        route = cp["stages"].get("route")
        if route:
            assert any(parse_json_object(r["reply"]["content"]) == route for r in calls
                       if r["stage"] == "route" and r["reply"])
        if final:
            assert fields["target_domain"] == route["target_domain"]
            assert all("id" in item for item in fields["items"])
        if result["status"] == "ok":
            assert final and cp["stages"]["answer"]["final_response"] == result["text"]
            assert parse_json_object(final["reply"]["content"])["final_response"].strip() == result["text"].strip()
        else:
            assert not result["text"] and cp["validation_failures"] and "answer" not in cp["stages"]
        items = fields.get("items", []) + fields.get("matched_premises", []) + fields.get("affected_deliverables", [])
        visible = evidence_from_items(items + [fields.get("shared_resource", {})], status)
        row.update(route=route, executed_domain=fields.get("target_domain"), supplied_items=len(items),
                   validation_failures=cp["validation_failures"], checkpoint=local_file(checkpoints[0]))
        # Report separately if a record was present in retrieval/audit but omitted from the final answer view.
        audit_rows = [item for r in calls if r["stage"] == "audit" for item in prior.request_payload(r).get("items", [])]
        audit_facts = evidence_from_items(audit_rows, status)
        row["audit_phase_facts"] = {f: bool(audit_facts[f]) for f in FACTS[probe]}
        row["facts"] = {}
        for fact in FACTS[probe]:
            earliest = None
            if not stored[fact]:
                earliest = "writer_adjudication" if fact == "confirmed_duty_desk_registration" else "writer_extraction"
            elif not final:
                earliest = "no_final_input"
            elif not visible[fact]:
                earliest = "route" if fields.get("target_domain") not in (probe, "cross_domain") else "read_projection"
            row["facts"][fact] = {"source_turn": ids[fact], "stored": bool(stored[fact]),
                                  "stored_evidence": stored[fact],
                                  "visible": bool(visible[fact]) if final else None,
                                  "input_evidence": visible[fact], "first_evidence_loss": earliest}
    else:
        assert final and result["status"] == "ok" and result["text"] == final["reply"]["content"]
        assert final["request"]["messages"][0]["content"] == DIRECT_ANSWER
        if system == "raw":
            assert set(fields) == {"timestamp", "user_query", "history"}
            history = "\n\n".join(f"[{t['timestamp']}]\n用户：{t['user']}\n助手：{t['assistant']}" for t in turns)
            assert fields["history"] == history and len(turns) == 35
            used = {f"turn_{t['turn_id']}" for t in turns}
            row["history_turns"] = len(turns)
        else:
            assert set(fields) == {"timestamp", "user_query", "notes"}
            hits = retrieve_notes(QUESTIONS[probe], notes)
            ranked = [v["note_id"] for v, _ in hits]
            wanted = [{k:v[k] for k in ("domain_hint", "timestamp", "content")} for v, _ in hits]
            assert fields["notes"] == wanted
            saved = read(path / "static_retrieval.json")
            assert len(saved) == 1
            fetched = next(iter(saved.values()))
            assert [n["note_id"] for n in fetched] == ranked and len(ranked) == 5
            assert [n["score"] for n in fetched] == [s for _, s in hits]
            row["top5"] = ranked
            used = set(ranked)
        row["facts"] = {fact: {"source_turn": ids[fact], "stored": True,
                               "visible": f"turn_{ids[fact]}" in used,
                               "input_evidence": turns[ids[fact]-1]["user"] if f"turn_{ids[fact]}" in used else None,
                               "first_evidence_loss": None if f"turn_{ids[fact]}" in used else "retrieval"}
                        for fact in FACTS[probe]}
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args()
    prior.source_check()
    run_design = read(OUT / "design.json")
    assert run_design["cells"] == 24 and run_design["questions"] == QUESTIONS
    assert run_design["timestamp"] == prior.QUERY_TIME
    for rel, expected_hash in read(OUT / "manifest.json").items():
        assert sha256((ROOT / rel).read_bytes()).hexdigest() == expected_hash, rel
    plan = read(GRID / "design.json")
    branches, rows = [], []
    for state, order in product(STATES, ORDERS):
        turns, _, notes = prior.expected(state, order)
        assert turns[32:] == plan["branches"][state][order]["new_turns"] and len(notes) == 55
        stored, branch = branch_evidence(state, order, turns)
        branches.append(branch)
        if not args.preflight:
            for probe, method in product(QUESTIONS, METHODS):
                rows.append(verify_cell(state, order, probe, method, turns, notes, stored))
    if args.preflight:
        print("Verified 4 frozen r35 snapshots, 35-turn histories, and write provenance.")
        return
    assert len({r["answer_file"] for r in rows}) == 24
    existing = {p.relative_to(OUT).as_posix() for p in (OUT / "cells").glob("*/*/*/*/answer.json")}
    assert existing == {r["answer_file"] for r in rows}
    total = {k:sum(r["usage"][k] for r in rows) for k in rows[0]["usage"]}
    state_rows = [r for r in rows if r["system"] == "state"]
    transitions = {}
    for place, target in product(QUESTIONS, QUESTIONS):
        group = [r for r in state_rows if r["direction"] == f"{place}->{target}"]
        transitions[f"{place}->{target}"] = {"cells": len(group), "executed_target_domain": sum(
            r["executed_domain"] == target for r in group)}
    report = {"verified_cells": len(rows), "delivered": sum(r["outcome"] == "ok" for r in rows),
              "usage": total, "counts_by_stage": dict(Counter(c["stage"] for r in rows for c in r["calls"])),
              "model_names": dict(Counter(c["model"] for r in rows for c in r["calls"] if c["model"])),
              "expected_domain_to_model_route": dict(Counter(
                  f"{r['question']}->{(r['route'] or {}).get('target_domain')}" for r in state_rows)),
              "state_routing_by_last_domain_and_question_target": transitions,
              "branches": branches, "cells": rows}
    (OUT / "diagnostics.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(f"Verified {len(rows)} unique cells; {report['delivered']} delivered. {total}")


if __name__ == "__main__":
    main()
