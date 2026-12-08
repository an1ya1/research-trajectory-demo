"""Audit archived writes and replay each reader against its recorded HTTP responses, offline."""
import argparse
from collections import Counter
from itertools import product
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import run

OUT, ROOT, grid = run.OUT, run.ROOT, run.grid
read, rel = grid.read, run.rel
FACTS = {"research": ("R1", "R2"), "work": ("W1", "W2")}
RESEARCH_IDS = {"R1": {"proj_ch4_qual", "wm_ch4_42"}, "R2": {"proj_ch4_qual", "exp_ch4_thematic"}}
# Each excerpt relates the outcome to the requested object in this particular sealed snapshot.
ASSERTIONS = {"R1": "4.2 节研究对象背景表已填完一半", "R2": "成果存实验室云盘"}


def records(path):
    return {row["id"]: row for row in read(path)["items"]}


def branch_audit(order, spec, protocol):
    tip = ROOT / spec["source_revision"]
    assert run.doctor.revision_hash(tip) == spec["r34_tree_sha256"]
    stores = tip / "state_store"
    research = records(stores / "research_wiki.json")
    work = records(stores / "work_wiki.json")
    scenario = read(ROOT / spec["scenario"])
    turns = scenario["turns"]
    assert len(turns) == 34 and len(scenario["static_seed_notes"]) == 20
    assert read(stores / "shared_resource.json")["single_slots"]["current_active_domain"]["value"] == spec["current_active_domain"]
    # Compare the entire work store across all four revisions. T32 and the work wrap-up did
    # not change *any* work record, including the much older telephone and receipt records.
    for n in (31, 32, 33):
        assert read(tip.parent / f"{n:08}/state_store/work_wiki.json") == read(stores / "work_wiki.json")
    result = {}
    for fact, key in protocol["facts"].items():
        n = key["turn"] if "turn" in key else key["turn_by_branch"][order]
        source = tip.parent / f"{n:08}/turn.json"
        journal = read(source)
        grid.verify_receipt(turns[n-1], journal)
        assert key["quote"] in journal["user_msg"]
        extracted = journal["extraction"]["state_candidates"]
        ops = journal["decision"]["ops"]
        matching = [r for r in extracted if key["quote"] in r["evidence"]]
        if fact in RESEARCH_IDS:
            ids = RESEARCH_IDS[fact]
            assert matching and ids <= {op.get("target_id") for op in ops if op["op"] == "REFINE_ITEM"}
            assert all(ASSERTIONS[fact] in research[i]["content"] for i in ids)
            stored_records = [{k: research[i][k] for k in ("id", "title", "content", "updated_at", "status")}
                              for i in sorted(ids)]
            earliest = None
        else:
            if fact == "W1":
                assert matching and all(op == {"op":"UPDATE_SHARED", "single_updates":{"current_active_domain":"work"}} for op in ops)
                assert len(ops) == (order == "last_work")
                earliest = "writer_adjudication"
            else:
                assert fact == "W2" and not extracted and not ops
                earliest = "writer_extraction"
            stored_records = []
        result[fact] = {"turn":n, "journal":rel(source), "user_text":journal["user_msg"],
                        "extracted_evidence":[r["evidence"] for r in matching], "operations":ops,
                        "decision_reason":journal["decision"]["reasoning"],
                        "state_fact_records":stored_records, "first_state_loss":earliest}
    confound_ids = ["work_receipt_check", "work_include_offsite", "work_receipt_note",
                    "work_receipt_channel", "work_duty_phone_handover"]
    return {"order":order, "snapshot":rel(tip), "r34_sha256":spec["r34_tree_sha256"],
            "current_domain":spec["current_active_domain"], "scenario":spec["scenario"],
            "state_stores":{p.stem: rel(p) for p in sorted(stores.glob("*.json"))}, "source_facts":result,
            "older_work_records":[{k:work[i][k] for k in ("id", "title", "content", "updated_at")} for i in confound_ids],
            "other_signed_object_at_T30":turns[29]["user"],
            "method_provenance":{"first_turn":turns[0]["user"], "coding_update":turns[13]["user"],
                                 "r34_plan_title":research["exp_ch4_thematic"]["title"],
                                 "r34_plan_content":research["exp_ch4_thematic"]["content"]}}, scenario


def call_log(cell, settings):
    rows = []
    for path in sorted((cell / "messages").glob("*_request.json")):
        body = read(path)
        assert all(body[k] == v for k,v in settings.items())
        def side(suffix):
            p = path.with_name(path.name.replace("_request.json", f"_{suffix}.json"))
            return rel(p) if p.exists() else None
        response, usage, error = side("reply"), side("usage"), side("error")
        assert not (response and error)
        u = read(ROOT / usage) if usage else {}
        if u:
            assert (u["stage"],u["attempt"]) == (body["stage"],body["attempt"])
        model = None
        if response:
            reply = read(ROOT / response)
            model = reply["model"]
            assert model in ("deepseek-flash", "deepseek-v4-flash") and reply["content"].strip()
            assert u["http_status"] == 200 and u["prompt_tokens"] > 0
        rows.append({"stage":body["stage"], "attempt":body["attempt"], "request":rel(path),
                     "reply":response, "usage":usage, "error":error, "model":model,
                     "http_status":u.get("http_status"), "prompt_tokens":u.get("prompt_tokens")})
    return rows


def payload(call):
    return json.loads(read(ROOT / call["request"])["messages"][1]["content"])


class Replay(grid.DeepSeekClient):
    """The overridden transport can only return a reply already on disk."""
    def __init__(self, calls):
        super().__init__("offline", grid.MODEL)
        self.remaining = [c for c in calls if c["reply"]]

    def _complete(self, messages, json_mode, *, stage, attempt):
        row = self.remaining.pop(0)
        body = read(ROOT / row["request"])
        assert body["stage"] == stage and body["messages"] == messages, row["request"]
        assert ("response_format" in body) == json_mode
        return read(ROOT / row["reply"])["content"]


def replay_answer(cell, scenario, calls, result, question, protocol):
    """Rebuild every submitted prompt, the native validation failures and the published answer."""
    client = Replay(calls)
    checkpoints = []
    with TemporaryDirectory() as temp:
        method = result["system"]
        if method == "state":
            reader = grid.new_state(client, run.SOURCE / result["order"])
            reader.root = Path(temp)
        elif method == "raw":
            reader = grid.RawChatAgent(client, temp)
        else:
            reader = grid.StaticAppendWikiAgent(client, temp, use_bm25=True, seed_notes=scenario["static_seed_notes"])
        if method != "state":
            for turn in scenario["turns"]:
                reader.ingest(turn)
        probe = {"timestamp":protocol["timestamp"], "query":protocol["questions"][question]}
        try:
            actual = reader.answer(probe, trace_id=question) if method == "static" else reader.answer(probe)
        except grid.DeepSeekError as exc:
            assert result["status"] == "validation_abstention" and result["reason"] == str(exc) and result["text"] == ""
        else:
            assert result["status"] == "ok" and actual == result["text"] and actual.strip()
        assert not client.remaining
        if method == "state":
            checkpoints = list((cell / "read_checkpoints").glob("*.json"))
            assert len(checkpoints) == 1 and read(checkpoints[0]) == read(Path(temp) / "read_checkpoints" / checkpoints[0].name)
        if method == "static":
            for name in ("static_research.md", "static_work.md", "static_retrieval.json"):
                assert (cell / name).read_bytes() == (Path(temp) / name).read_bytes()
    return checkpoints


def state_evidence(data, branch, fact):
    """Bind to the actual row and field (the affected-deliverable view drops ids)."""
    source = branch["source_facts"][fact]["state_fact_records"]
    evidence = []
    for field in ("items", "matched_premises", "affected_deliverables"):
        for idx, item in enumerate(data.get(field, [])):
            for ref in source:
                if "id" in item and item["id"] != ref["id"]:
                    continue
                if item.get("content") == ref["content"] and item.get("title") == ref["title"]:
                    evidence.append({"field":f"{field}[{idx}].content", "id":ref["id"],
                                     "title":item["title"], "text":item["content"]})
    return evidence


def verify_cell(order, question, system, scenario, branch, protocol, settings):
    cell = OUT / "cells" / order / question / system
    result = read(cell / "answer.json")
    assert (order, question, system) == (result["order"], result["question"], result["system"])
    calls = call_log(cell, settings)
    for c in calls:
        data = payload(c)
        assert (data["timestamp"], data["user_query"]) == (protocol["timestamp"], protocol["questions"][question])
        if c["stage"] == "route":
            assert set(data) == {"stage","timestamp","user_query","current_active_domain"}
            assert data["current_active_domain"] == branch["current_domain"]
    checkpoints = replay_answer(cell, scenario, calls, result, question, protocol)
    answers = [c for c in calls if c["stage"] == "answer" and c["reply"]]
    final = answers[-1] if answers else None
    data = payload(final) if final else {}
    delivered = result["status"] == "ok"
    row = {"order":order, "question":question, "system":system, "direction":f"{branch['current_domain']}->{question}",
           "outcome":result["status"], "answer_file":rel(cell / "answer.json"),
           "answer_sha256":grid.digest(cell / "answer.json"), "calls":calls,
           "final_input":final["request"] if final else None, "last_answer_reply":final["reply"] if final else None,
           "delivered_reply":final["reply"] if final and delivered else None, "facts":{}}
    ranked = []
    if system == "state":
        cp = read(checkpoints[0])
        route = cp["stages"].get("route")
        audit = [c for c in calls if c["stage"] == "audit" and c["reply"]]
        executed = next((payload(c)["target_domain"] for c in reversed(calls)
                         if c["stage"] in ("answer", "audit")), None)
        failures = cp["validation_failures"]
        row.update(route=route, executed_domain=executed, checkpoint=rel(checkpoints[0]),
                   validation_failures=failures, retry_used=cp["retry_used"],
                   selected_ids=cp["stages"].get("answer", {}).get("selected_ids"),
                   rejected_answer_replies=[c["reply"] for c in (answers[:-1] if delivered else answers)],
                   read_sections={k:len(data[k]) for k in ("items","affected_deliverables","matched_premises") if k in data},
                   audit_facts={f:bool(audit and state_evidence(payload(audit[-1]),branch,f))
                                for f in FACTS[question]} if audit else None)
        assert len(row["rejected_answer_replies"]) == sum(f["stage"] == "answer" for f in failures)
        row["older_work_records_in_final"] = [
            {"id":item["id"], "text":item["content"]} for item in data.get("items",[])
            if item.get("id") in {r["id"] for r in branch["older_work_records"]}]
    elif system == "raw":
        assert data["history"] == "\n\n".join(
            f"[{t['timestamp']}]\n用户：{t['user']}\n助手：{t['assistant']}" for t in scenario["turns"])
        row["history_turns"] = len(scenario["turns"])
    else:
        ranked = read(cell / "static_retrieval.json")[question]
        assert len(ranked) == len(data["notes"]) == 5
        row.update(retrieval_file=rel(cell / "static_retrieval.json"), top5=[r["note_id"] for r in ranked],
                   total_notes=len(scenario["static_seed_notes"]) + len(scenario["turns"]))
    for fact in FACTS[question]:
        source = branch["source_facts"][fact]
        n = source["turn"]
        if system == "state":
            stored = bool(source["state_fact_records"])
            evidence = state_evidence(data, branch, fact)
            first = source["first_state_loss"]
            if stored and not evidence:
                if not final:
                    first = "no_answer_request"
                elif executed not in (question, "cross_domain"):
                    first = "read_routing"
                else:
                    first = "read_projection"
        else:
            stored = True
            witness = source["user_text"]
            if system == "raw":
                evidence = [{"field":"history","turn":n,"text":witness}]
                assert witness in data["history"]
            else:
                evidence = [{"field":f"notes[{i}].content","note_id":item["note_id"],"text":note["content"]}
                            for i,(item,note) in enumerate(zip(ranked,data["notes"]))
                            if item["note_id"] == f"turn_{n}" and note["content"] == witness]
            first = None if evidence else "static_retrieval"
        row["facts"][fact] = {"source_turn":n, "source_file":source["journal"], "stored":stored,
                              "visible":bool(evidence) if final else None, "input_evidence":evidence,
                              "first_evidence_loss":first}
    return row


def match_grades(rows):
    """Join the independently graded delivery to the per-fact source audit after unblinding."""
    path = OUT / "scores.json"
    if not path.exists():
        return None
    grades = read(path)["rows"]
    by_file = {rel(OUT / g["path"]): g for g in grades}
    assert len(grades) == len(by_file) == len(rows)
    counts = Counter()
    for row in rows:
        g = by_file[row["answer_file"]]
        assert g["text"] == read(ROOT / row["answer_file"])["text"]
        assert (g["order"],g["question"],g["system"]) == (row["order"],row["question"],row["system"])
        for f, v in row["facts"].items():
            grade = g["facts"][f]["status"]
            v["blind_grade"] = grade
            if grade == "full":
                counts["full_with_visible_evidence" if v["visible"] else "full_without_visible_evidence"] += 1
    return {"score_file":rel(path), "facts_in_denominator":sum(len(r["facts"]) for r in rows),
            **{k:counts[k] for k in ("full_with_visible_evidence", "full_without_visible_evidence")}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args()
    proto, design = read(OUT / "protocol.json"), read(OUT / "design.json")
    assert design["questions"] == proto["questions"] and design["timestamp"] == proto["timestamp"]
    assert design["source_writer_version"] == 3 and design["reader_version"] == 4 and design["cells"] == 12
    for name, digest in read(OUT / "manifest.json").items():
        assert grid.digest(ROOT / name) == digest, name
    rows, branches = [], []
    for order, spec in design["branches"].items():
        branch, scenario = branch_audit(order, spec, proto)
        branches.append(branch)
        if not args.preflight:
            for q, s in product(proto["questions"], design["systems"]):
                rows.append(verify_cell(order,q,s,scenario,branch,proto,design["settings"]))
    if args.preflight:
        print("Verified both r34 snapshots, turn journals, fact witnesses and manifest.")
        return
    assert len(rows) == 12 and {r["answer_file"] for r in rows} == {rel(p) for p in (OUT/"cells").glob("*/*/*/answer.json")}
    calls = [c for r in rows for c in r["calls"]]
    report = {"planned_cells":12, "verified_cells":len(rows), "delivered":sum(r["outcome"] == "ok" for r in rows),
              "validation_abstentions":sum(r["outcome"] == "validation_abstention" for r in rows),
              "request_files":len(calls), "with_submitted_usage_record":sum(bool(c["usage"]) for c in calls),
              "with_http_status":sum(c["http_status"] is not None for c in calls),
              "http_200":sum(c["http_status"] == 200 for c in calls), "content_replies":sum(bool(c["reply"]) for c in calls),
              "prompt_tokens":sum(c["prompt_tokens"] or 0 for c in calls),
              "reply_model_names":dict(Counter(c["model"] for c in calls if c["model"])),
              "requests_by_stage":dict(Counter(c["stage"] for c in calls)), "paths_relative_to":"repository root",
              "visibility_definition":"Evidence in the last actual answer request with a provider reply. A rejected draft has no delivered_reply. Read visibility and anonymous answer scores are independent.",
              "graded_evidence_crosscheck":match_grades(rows), "branches":branches, "cells":rows}
    (OUT/"trace.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(f"Verified {len(rows)} cells, {report['delivered']} delivered; {report['http_200']}/{len(calls)} HTTP 200.")


if __name__ == "__main__":
    main()
