"""One eight-cell P5 batch built and decoded by the two frozen weekly graders."""

from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.wiki_state import parttime_judge as judge, week_judge
from backend.wiki_state.parttime_agents import _replace_file

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "simulations" / "parttime-phd-week"
FIXTURES = {
    "counselor_phd_week_02": "counselor_week_02_rubric.py",
    "doctor_phd_week_03": "doctor_week_03_rubric.py",
}
BRANCHES = ("last_work", "last_research")
WORDINGS = ("mentor_only", "explicit_thesis")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, data):
    _replace_file(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def digest(obj):
    serialized = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return sha256(serialized.encode("utf-8")).hexdigest()


@contextmanager
def rubric(scenario_id, fixture):
    with (patch.object(judge, "WEEK_SCENARIO", scenario_id),
          patch.object(week_judge, "CHECKS", fixture["CHECKS"]),
          patch.object(week_judge, "ANCHORS", fixture["ANCHORS"])):
        yield


class _Captured(Exception):
    def __init__(self, prompt, payload, validate):
        self.prompt = prompt
        self.payload = payload
        self.validate = validate


class _CapturePacket:
    def json(self, system, payload, *, validate):
        raise _Captured(system, payload, validate)


class _ReplayScores:
    def __init__(self, scores):
        self.scores = scores

    def json(self, system, payload, *, validate):
        validate(self.scores)
        return self.scores


def prepare(cells, scratch):
    # Identical input ordering and deterministic rotations on every invocation.
    by_key = {(c["scenario_id"], c["branch"], c["query_kind"]): c for c in cells}
    required = {(s, b, k) for s in FIXTURES for b in BRANCHES for k in WORDINGS}
    if len(cells) != len(required) or set(by_key) != required:
        raise ValueError("Expected exactly two scenarios × two orders × two wordings")
    histories = {"shared_prefixes": {}, "branches": {}}
    payload = {"stage": "judge", "turns": histories, "probes": [], "output_template": {"scores": {}}}
    groups = []
    for s, (scenario_id, filename) in enumerate(FIXTURES.items(), 1):
        original = load(DATA / f"scenario_{scenario_id}.json")
        fixture = runpy.run_path(str(DATA / filename))
        p5, = [p for p in original["probes"] if p["probe_id"].startswith("P5_")]
        prefix_id = f"S{s}"
        histories["shared_prefixes"][prefix_id] = {
            "persona": original["persona"], "turns_01_to_32": original["turns"],
        }
        probes, answers, bindings = [], {}, {}
        for b, branch in enumerate(BRANCHES, 1):
            history_id = f"H{s}{b}"
            suffix = None
            for k, wording in enumerate(WORDINGS, 1):
                cell = by_key[(scenario_id, branch, wording)]
                turns = cell["turns"]
                if len(turns) != 34 or turns[:32] != original["turns"]:
                    raise ValueError(f"{history_id} does not extend the frozen 32-turn history")
                if suffix is not None and turns[32:] != suffix:
                    raise ValueError(f"{history_id} has different histories for its two wordings")
                suffix = turns[32:]
                pid = f"P5_{s}{b}{k}"
                probes.append({**p5, "probe_id": pid, "timestamp": cell["timestamp"], "query": cell["query"]})
                answers[pid] = cell["answers"]
                bindings[pid] = (branch, wording, history_id)
            histories["branches"][history_id] = {"shared_prefix_id": prefix_id, "append_turns_33_to_34": suffix}
        # Only the packets/candidate rotation use this local virtual scenario.
        # The live judge receives one exact 34-turn history reference per packet.
        scenario = {**original, "probes": probes}
        with rubric(scenario_id, fixture):
            try:
                judge.judge_and_report(_CapturePacket(), scenario, answers, scratch)
            except _Captured as capture:
                if capture.prompt != week_judge.PROMPT:
                    raise RuntimeError("Expected the frozen weekly judge")
                group = dict(scenario=scenario, fixture=fixture, answers=answers,
                             bindings=bindings, validate=capture.validate)
                groups.append(group)
                for packet in capture.payload["probes"]:
                    history_id = bindings[packet["probe_id"]][2]
                    payload["probes"].append({**packet, "history_id": history_id})
                payload["output_template"]["scores"].update(capture.payload["output_template"]["scores"])
            else:
                raise RuntimeError("The weekly judge did not request its anonymous evidence packet")
    return payload, groups


def grade_batch(client, cells, output_dir):
    """Grade eight cells in one logical API call and preserve receipts, evidence and anonymous input."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out) as name:
        scratch = Path(name)
        payload, groups = prepare(cells, scratch)
        request = {"system": week_judge.PROMPT, "payload": payload}
        key = digest(request)
        request_path = out / "judge_request.json"
        if request_path.exists() and digest(load(request_path)) != key:
            raise ValueError("Cannot reuse judge files for different material")
        if not request_path.exists():
            save(request_path, request)

        def validate(obj):
            judge._exact_keys(obj, ["scores"], "裁判结果")
            judge._exact_keys(obj["scores"], payload["output_template"]["scores"], "裁判探针")
            for group in groups:
                part = {pid: obj["scores"][pid] for pid in group["bindings"]}
                with rubric(group["scenario"]["scenario_id"], group["fixture"]):
                    group["validate"]({"scores": part})

        raw_path = out / "judge_raw.json"
        if raw_path.exists():
            raw = load(raw_path)
            if raw["request_sha256"] != key:
                raise ValueError("Saved evidence belongs to different judge inputs")
            validate(raw["output"])
        else:
            receipt_path = out / "judge_receipts.json"
            receipts = load(receipt_path) if receipt_path.exists() else []
            def record(receipt):
                receipts.append({**receipt, "model": client.model, "request_sha256": key})
                save(receipt_path, receipts)
            with client.observe_usage(record):
                result = client.json(week_judge.PROMPT, payload, validate=validate)
            validate(result)
            raw = {"request_sha256": key, "model": client.model,
                   "requested_model": getattr(client, "requested_model", client.model),
                   "response_model": client.response_model,
                   "fallback_reason": getattr(client, "fallback_reason", None), "output": result}
            save(raw_path, raw)

        report = {k: v for k, v in raw.items() if k != "output"}
        report["results"] = {}
        report["packet_map"] = {}
        for group in groups:
            scenario = group["scenario"]
            label = scenario["scenario_id"]
            part = {pid: raw["output"]["scores"][pid] for pid in group["bindings"]}
            with rubric(label, group["fixture"]):
                decoded = judge.judge_and_report(_ReplayScores({"scores": part}), scenario,
                                                 group["answers"], scratch)
            branch_results = report["results"][label] = {}
            for p in decoded["probes"]:
                pid = p["probe_id"]
                branch, wording, history_id = group["bindings"][pid]
                report["packet_map"][pid] = {"scenario_id": label, "branch": branch,
                                             "query_kind": wording, "history_id": history_id}
                branch_results.setdefault(branch, {})[wording] = p["results"]
        save(out / "judge_results.json", report)
    return report
