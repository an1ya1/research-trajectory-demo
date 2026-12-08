"""Audit Pair 05 from an empty v5 store. No credentials, model calls or answer generation.

Run with Python from any directory. Each writer is imported in a fresh worker
process, using the source snapshot that belongs to its own provider run.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
PAIRED = HERE.parent / "paired_tests_v1"
RUNS = PAIRED / "runs"
HYBRID = "qwen-deepseek-assigned-152fe2ad9cd3"
SUPPLEMENT = HYBRID + "-supp-c76698d29285"
DEEPSEEK = "deepseek-assigned-176a23153b36"
FIRST_LIVE = "live-f939815293c9"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def source_receipts(run, case):
    """Follow archived parent links and restrict receipts to this prefix's own ledger."""
    nodes = [(path.parent, read(path)) for path in (run / "writes").glob("*/prefix.json")]
    parent = None
    history = []
    for turn in case["turns"]:
        matches = [(path, spec) for path, spec in nodes if spec["turn"] == turn and spec["parent"] == parent
                   and spec["config"]["profiles"]["work"]["project"] == case["persona"].split("兼")[0]]
        if not matches:
            break
        assert len(matches) == 1
        node, spec = matches[0]
        ledger = read(node / "write_usage.json")["turns"][str(turn["turn_id"])]
        receipts = [read(run / "write_receipts" / (rid + ".json")) for rid in ledger["requests"]]
        history.append((node, spec["config"], receipts))
        parent = node.name
    return history


def worker(run_name, writer):
    sys.dont_write_bytecode = True
    run = (HERE / "runs" if run_name == FIRST_LIVE else RUNS) / run_name
    code = run / "source" if writer == "frozen" else PROJECT
    sys.path[:0] = [str(code), str(PROJECT), str(PAIRED)]
    from backend.wiki_state import parttime_agents
    from backend.wiki_state.deepseek_client import DeepSeekError
    from backend.wiki_state.state_engine import StateEngine
    from phase3_answer import Phase3DeepSeekClient, digest
    agent_file = Path(parttime_agents.__file__).resolve()
    assert agent_file == (code / "backend" / "wiki_state" / "parttime_agents.py").resolve()
    cases = {case["case_id"]: case for case in map(json.loads, (PAIRED / "作答输入.jsonl").read_text("utf-8").splitlines())}
    assert cases["S63"]["turns"] == cases["F14"]["turns"]
    history = source_receipts(run, cases["S63"])
    consumed = set()
    events = []
    class NoMatchingReceipt(Exception):
        pass

    class OfflineClient(Phase3DeepSeekClient):
        def request_once(self, body, stage="answer", attempt=1, receipt_path=None):
            # Exact endpoint + complete request, including retry instruction,
            # message order/contents, model, and generation controls.
            for rec in self.turn_receipts:
                rid = rec["request_id"]
                url = rec["endpoint"]
                if rec["model"] != body["model"]:
                    continue
                expected_url = ("https://api.deepseek.com/chat/completions" if body["model"] == self.model else
                                "https://ws-ska4heu0n45r81kb.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
                assert url == expected_url
                assert rec["request_sha256"] == digest({"url": url, "body": rec["request"]})
                if (rid not in consumed and rec["stage"] == stage and rec["attempt"] == attempt
                        and rec["request"] == body):
                    consumed.add(rid)
                    events.append({"case": self.case, "turn": self.turn_id, "stage": stage, "attempt": attempt,
                                   "receipt": rid, "sha256": rec["request_sha256"], "result": "exact_request"})
                    return rec
            event = {"case": self.case, "turn": self.turn_id, "stage": stage, "attempt": attempt,
                     "result": "no_exact_request"}
            if stage == "adjudicate":
                payload = json.loads(body["messages"][1]["content"])
                event["validated_extraction_before_new_request"] = payload["extraction"]
            events.append(event)
            raise NoMatchingReceipt(f"no archived {stage} receipt matches the complete request at turn {self.turn_id}")

    config = history[0][1]
    opts = {"qwen_extract_key": ""} if run_name in (HYBRID, FIRST_LIVE) else {}
    client = OfflineClient("", config["model"], **opts)
    results = []
    with TemporaryDirectory() as temp, patch("time.sleep", return_value=None):
        work, research = cases["S63"]["persona"].split("兼")
        profiles = {domain: {"project": role, "anchors": [role]}
                    for domain, role in (("work", work), ("research", research))}
        assert profiles == config["profiles"]
        StateEngine(temp, domain_profiles=profiles)
        agent = parttime_agents.StateAdjudicatedWikiAgent(client, temp, anchored=True, deduplicate_plans=True, state_version=5)
        assert agent.engine.snapshot()["revision"] == 0
        # First live run attempted the common prefix only once for both forks.
        for cid in (("S63",) if run_name == FIRST_LIVE else ("S63", "F14")):
            client.case = cid
            error = None
            for i, turn in enumerate(cases[cid]["turns"]):
                client.turn_id = turn["turn_id"]
                client.turn_receipts = history[i][2] if i < len(history) else []
                try:
                    agent.ingest(turn)
                except (DeepSeekError, NoMatchingReceipt) as exc:
                    error = {"type": type(exc).__name__, "message": str(exc), "turn": turn["turn_id"]}
                    break
            state = agent.engine.snapshot()
            archived_error = (read(run / "missing" / (cid + ".json"))["error"] if run_name == FIRST_LIVE
                              else read(run / "write_errors" / (cid + ".json"))["message"])
            results.append({"case": cid, "last_committed_revision": state["revision"], "error": error,
                            "archived_error": archived_error})
            if writer == "frozen":
                assert error["message"] == results[-1]["archived_error"], (error, results[-1], events)
    return {"source_run": run_name, "writer": writer,
            "inspected_writer_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                        for p in (agent_file, agent_file.with_name("parttime_write.py"))},
            "session_initial_revision": 0,
            "turn_receipt_counts": {str(i): len(rows) for i, (_, _, rows) in enumerate(history, 1)},
            "attempts": events, "forks": results}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--worker", nargs=2, metavar=("RUN", "WRITER"))
    cli.add_argument("--live-round1", action="store_true", help="Replay the first real follow-up on the revised writer")
    args = cli.parse_args()
    if args.worker:
        print(json.dumps(worker(*args.worker), ensure_ascii=False))
        return
    if args.live_round1:
        report = worker(FIRST_LIVE, "current")
        assert [(e["stage"], e["result"]) for e in report["attempts"]] == [
            ("extract", "exact_request"), ("adjudicate", "no_exact_request")]
        path = HERE / "replay_original_round2_evidence.json"
        report.update(shared_case_ids=["S63", "F14"], fresh_provider_calls=0, new_answers=0)
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(path)
        return
    runs = []
    for writer in ("frozen", "current"):
        task = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--worker", HYBRID, writer],
                              capture_output=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        if task.returncode:
            raise RuntimeError(task.stderr)
        runs.append(json.loads(task.stdout))
    audit = {}
    for cid in ("S63", "F14"):
        logs = [read(p) for p in sorted((RUNS / SUPPLEMENT / "supplement_audit" / cid).rglob("*.json"))]
        for row in logs:
            rid = row["request_id"] + ".json"
            assert ((RUNS / SUPPLEMENT / "write_receipts" / rid).read_bytes()
                    == (RUNS / HYBRID / "write_receipts" / rid).read_bytes())
        audit[cid] = {"recorded_error": read(RUNS / SUPPLEMENT / "write_errors" / (cid + ".json"))["message"],
                      "archived_replay_audit": logs}
    case = next(case for case in map(json.loads, (PAIRED / "作答输入.jsonl").read_text("utf-8").splitlines())
                if case["case_id"] == "S63")
    pure = source_receipts(RUNS / DEEPSEEK, case)
    pure_trace = []
    for node, _, receipts in pure:
        committed = sorted((node / "revisions").glob("*/turn.json"))
        revision = read(committed[-1])["revision"] if committed else 0
        pure_trace.append({"prefix": node.name, "last_committed_revision": revision,
                           "requests": [{"stage": r["stage"], "id": r["request_id"]} for r in receipts]})
    output = {"scope": "Shared development history only. The two case IDs reuse one prefix store in archived order.",
              "fresh_provider_calls": 0, "new_answers": 0, "exact_replays": runs,
              "supplement_archive": audit, "pure_deepseek_archive": {
                  "note": "Pure-run backend source is absent. These are archived metadata, not a new provider replay.",
                  "prefixes": pure_trace, "terminal_errors": {cid: read(RUNS / DEEPSEEK / "write_errors" / (cid + ".json"))
                                                           for cid in ("S63", "F14")}}}
    path = HERE / "replay_original_results.json"
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(path)


if __name__ == "__main__":
    main()
