"""Offline two-by-two read intervention on the frozen physician experiment. No network."""
from collections import defaultdict
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
BASE = OUT.parent / "2026-12-03-bidirectional-recovery"
ABL = OUT.parent / "2026-12-03-state-route-memory-ablation"
sys.path.insert(0, str(ROOT))
from backend.wiki_state.deepseek_client import DeepSeekClient, parse_json_object
from backend.wiki_state.parttime_agents import StateAdjudicatedWikiAgent

spec = importlib.util.spec_from_file_location("frozen_ablation_audit", ABL / "verify.py")
frozen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(frozen)
read = frozen.read
settings = read(BASE / "design.json")["settings"]
short_codes = dict(zip(sum(frozen.baseline.FACTS.values(), ()), ("R1", "R2", "W1", "W2", "W3")))


def relative(path):
    return path.relative_to(ROOT).as_posix()


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def fingerprint(packet):
    # Normalize only the surrounding JSON object; retain both exact message content strings.
    return sha256(json.dumps(packet, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def archive_index():
    calls_by_key = defaultdict(list)
    historical = {}
    original = read(BASE / "scoring.json")["rows"]
    later = read(ABL / "scores.json")["rows"]
    for arm, sheet, location in (("original", [r for r in original if r["system"] == "state"], BASE),
                                 ("interventions", later, ABL)):
        for score in sheet:
            base = arm == "original"
            case = score["id" if base else "baseline_id"]
            answer = location / score["answer_path" if base else "answer"]
            assert frozen.digest(answer) == score["answer_sha256"]
            cp_path, = (answer.parent / "read_checkpoints").glob("*.json")
            cp = read(cp_path)
            assert not cp["validation_failures"] and not cp["retry_used"]
            coord = (score["condition"], score["order"], score["target"])
            if base:
                historical[coord] = (case, cp["stages"]["route"])
            for rec in frozen.archived_calls(answer.parent):
                stage = rec["stage"]
                if stage not in ("answer", "audit") or not rec["reply"]:
                    continue
                packet = {k:v for k,v in rec["request"].items() if k not in ("stage","attempt")}
                reply = parse_json_object(rec["reply"]["content"])
                if stage == "answer":
                    assert rec["usage"]["http_status"] == 200
                    assert reply["final_response"] == read(answer)["text"] == cp["stages"]["answer"]["final_response"]
                elif stage == "audit":
                    assert cp["stages"]["audit"] == reply
                calls_by_key[fingerprint(packet)].append({
                    "case":case, "variant":"original" if base else score["arm"], "request":rec["file"],
                    "reply":reply, "packet":packet, "answer_path":relative(answer),
                    "answer_sha256":score["answer_sha256"], "strict":score["core_full"],
                    "lenient":score["core_lenient"], "items":score["items"],
                })
    return calls_by_key, historical


class PacketReady(Exception):
    """Ends read before the answer model; validation and retry follow only an actual output."""


class OfflineClient(DeepSeekClient):
    def __init__(self, route, records):
        super().__init__("offline-no-transport", settings["model"])
        self.route = route
        self.records = records
        self.audits = []

    def json_once_validated(self, system, payload, *, validate):
        if payload["stage"] == "route":
            validate(self.route)
            return self.route
        return super().json_once_validated(system, payload, validate=validate)

    def _complete(self, messages, json_mode, *, stage, attempt):
        assert json_mode and attempt == 1 and stage in ("audit", "answer")
        packet = {**settings, "response_format":{"type":"json_object"}, "messages":messages}
        if stage == "answer":
            raise PacketReady(packet)
        matches = self.records.get(fingerprint(packet), [])
        if not matches:
            raise AssertionError("No exact archived audit request for the specified read")
        assert all(r["packet"] == packet and r["reply"] == matches[0]["reply"] for r in matches)
        self.audits.append({"matched_requests":[r["request"] for r in matches],
                            "validated_reply":matches[0]["reply"]})
        return json.dumps(matches[0]["reply"], ensure_ascii=False)


def trace(status, order, question, case, route, snapshot, policy, memory, records):
    client = OfflineClient(route, records)
    with TemporaryDirectory() as tmp:
        reader = StateAdjudicatedWikiAgent(client, tmp, deduplicate_plans=True, anchored=True, state_version=4)
        reader.engine = SimpleNamespace(snapshot=lambda: snapshot)
        try:
            reader.answer({"timestamp":frozen.old.QUERY_TIME, "query":frozen.baseline.QUESTIONS[question]})
        except PacketReady as ready:
            packet, = ready.args
        else:
            raise RuntimeError("Native reader failed to reach first answer generation")
    key = fingerprint(packet)
    destination = OUT / "requests" / (key + ".json")
    save(destination, packet)
    payload = json.loads(packet["messages"][1]["content"])
    assert payload["stage"] == "answer" and payload["target_domain"] == route["target_domain"]
    # Do not count clues in the probe, generic instructions, stale resource slots, or audit-only messages.
    items = payload["items"] + payload["affected_deliverables"] + payload["matched_premises"]
    visible = frozen.facts(items + [payload["shared_resource"]], status)
    stored = frozen.facts(snapshot["research"]["items"] + snapshot["work"]["items"] + [snapshot["shared_resource"]], status)
    revisions = frozen.baseline.GRID / "branches" / status / order / "state/revisions"
    facts = {}
    for name in frozen.baseline.FACTS[question]:
        code = short_codes[name]
        turn = 33 if code.startswith("R") else (35 if order == "last_work" else 34) if code == "W1" else 32
        source = revisions / f"{turn:08}" / "turn.json"
        gold = read(source)
        selected = visible[name]
        if selected:
            assert stored[name]
            target_item, = (i for i in items if i.get("id") == selected["item"])
            assert target_item["updated_at"] == gold["timestamp"]
        facts[code] = {"source":relative(source), "source_user_text":gold["user_msg"],
                       "stored":stored[name], "visible_in_answer_request":selected}
    matches = records.get(key, [])
    assert all(x["packet"] == packet for x in matches)
    trimmed = [{k:v for k,v in x.items() if k not in ("packet","reply")} for x in matches]
    return {"id":case, "status":status,"order":order, "question":question,
            "routing":policy, "memory":memory, "effective_route":route, "request_sha256":key,
            "request_file":relative(destination), "audit":client.audits, "facts":facts,
            "archived_exact_request_samples_same_cell":[m for m in trimmed if m["case"] == case],
            "archived_exact_request_samples_other_cells":[m for m in trimmed if m["case"] != case]}


def summarize(rows):
    observed = [r for r in rows if r["archived_exact_request_samples_same_cell"]]
    strict_pass = []
    strict_mixed = []
    for row in observed:
        values = {m["strict"] for m in row["archived_exact_request_samples_same_cell"]}
        if values == {True}:
            strict_pass.append(row["id"])
        elif len(values) > 1:
            strict_mixed.append(row["id"])
    return {"question_count":len(rows),"fact_opportunities":sum(len(r["facts"]) for r in rows),
            "facts_stored":sum(bool(f["stored"]) for r in rows for f in r["facts"].values()),
            "facts_visible":sum(bool(f["visible_in_answer_request"]) for r in rows for f in r["facts"].values()),
            "all_facts_visible":sum(all(f["visible_in_answer_request"] for f in r["facts"].values()) for r in rows),
            "correct_domain":sum(r["effective_route"]["target_domain"] == r["question"] for r in rows),
            "same_cell_archive_coverage":len(observed),
            "same_cell_archive_unanimous_strict_pass_ids":strict_pass,
            "same_cell_archive_mixed_strict_ids":strict_mixed,
            "no_archived_answer_for_same_cell":[r["id"] for r in rows if not r["archived_exact_request_samples_same_cell"]]}


def main():
    snapshots = frozen.verify()
    records, historical = archive_index()
    rows = []
    for coord, (case, archived_route) in historical.items():
        status, order, question = coord
        origin, patched, _ = snapshots[status, order]
        for policy in ("recorded", "designated"):
            route = dict(archived_route)
            if policy == "designated":
                route["target_domain"] = question
            for memory, snapshot in (("original",origin), ("repaired",patched)):
                rows.append(trace(status, order, question, case, route, snapshot, policy, memory, records))
    by_arm = {f"{route}_{memory}":summarize([r for r in rows if (r["routing"],r["memory"]) == (route,memory)])
              for route in ("recorded","designated") for memory in ("original","repaired")}
    by_domain = {
        arm:{question:summarize([r for r in rows if r["question"] == question and
                                 r["routing"] + "_" + r["memory"] == arm])
             for question in frozen.baseline.QUESTIONS} for arm in by_arm
    }
    unobserved = defaultdict(list)
    for row in rows:
        if not row["archived_exact_request_samples_same_cell"]:
            unobserved[row["request_sha256"]].append([row["id"],row["routing"],row["memory"]])
    assert len(rows) == 32 and len({(r["id"],r["routing"],r["memory"]) for r in rows}) == 32
    assert all(group["question_count"] == 8 and group["fact_opportunities"] == 20 for group in by_arm.values())
    for row in rows:
        if row["routing"] == "recorded":
            source = "memory_only" if row["memory"] == "repaired" else "original"
            assert any(m["variant"] == source for m in row["archived_exact_request_samples_same_cell"])
    result = {"unit":"One synthetic physician backbone, four related branch endpoints; two probes per endpoint. Each condition has eight probes and twenty probe–fact opportunities. Reused packet matches are historical samples, never additional observations.",
              "protocol":"Freeze timing, question, original validated resource scope and premise references; change only target domain and/or previously vetted work-memory additions. Replay only exact audited request and congruent reply at intermediate audit. Inspect first answer-generation packet. Scores refer only to archived graded responses to the same request, independently of whether the store or chooser happens to be the same.",
              "model_requests_new":0, "unique_initial_answer_requests":len({r["request_sha256"] for r in rows}),
              "missing_answer_requests":unobserved, "keys":short_codes, "by_arm":by_arm, "by_domain":by_domain,
              "rows":rows}
    save(OUT / "evidence.json", result)
    print(json.dumps(by_arm,ensure_ascii=False,indent=2))


if __name__ == "__main__":
    main()
