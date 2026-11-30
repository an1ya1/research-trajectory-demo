"""Build anonymous packets for the two v4 closure runs under the v4 verdict/reason protocol.

Sources: output/v4-doctor-week-03 and output/v4-counselor-week-02-final3.
These runs were graded by the generic per-criterion protocol (verdict+reason),
not the week_01 atom protocol; the rejudge therefore uses the same generic
protocol and the same frozen pass_criteria texts. The counselor run carries a
renamed scenario_id; probes/turns are verified identical to the frozen scenario.
Anonymisation labels are rebuilt from the archived grade map. No v1 archive is touched.
"""
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
OUT = Path(__file__).resolve().parents[1]
ROOT = OUT.parents[1]
sys.path.insert(0, str(ROOT))
from backend.wiki_state import parttime_judge as judge
from backend.wiki_state.parttime_agents import _replace_file

BASE = ROOT / "output"
DATA = ROOT / "simulations/parttime-phd-week"
BATCHES = ("week_02_v4", "week_03_v4")
CONFIG = {
    "week_02_v4": ("counselor_phd_week_02", BASE/"v4-counselor-week-02-final3"),
    "week_03_v4": ("doctor_phd_week_03", BASE/"v4-doctor-week-03"),
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest_file(path):
    return sha256(path.read_bytes()).hexdigest()


def canonical_digest(value):
    serialized = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256(serialized).hexdigest()


def require(value, message):
    if not value:
        raise ValueError(message)


def same_or_save(path, obj):
    if path.exists():
        require(read(path) == obj, f"Existing rejudge input differs: {path.name}")
    else:
        _replace_file(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


class Captured(Exception):
    pass


class PacketRecorder:
    """Stop the archived judge at its model boundary, before any output or network call."""
    def json(self, system, payload, *, validate):
        raise Captured({"system": system, "payload": payload})


def make_week(batch, source):
    sid, directory = CONFIG[batch]
    run_scenario = source(directory/"scenario.json")
    frozen_scenario = source(DATA/f"scenario_{sid}.json")
    require(run_scenario["turns"] == frozen_scenario["turns"], f"{sid}: turns differ from frozen script")
    require([(p["probe_id"], p["query"], p["pass_criteria"], p["timestamp"]) for p in run_scenario["probes"]] ==
            [(p["probe_id"], p["query"], p["pass_criteria"], p["timestamp"]) for p in frozen_scenario["probes"]],
            f"{sid}: probes differ from frozen script")
    scenario = {**run_scenario, "scenario_id": sid}
    answers = source(directory/"answers.json")
    grades = source(directory/"judge_results.json")
    require(grades["judge_response_model"] == "deepseek-flash", f"{sid}: not the frozen machine judge")
    require(len(scenario["turns"]) == 32 and len(scenario["probes"]) == 5 and len(grades["probes"]) == 5, sid)
    try:
        judge.judge_and_report(PacketRecorder(), scenario, answers, OUT)
    except Captured as capture:
        req, = capture.args
    else:
        raise ValueError("Failed to capture judge packet")
    rows = []
    for p, old, packet in zip(scenario["probes"], grades["probes"], req["payload"]["probes"]):
        pid = p["probe_id"]
        require(pid == old["probe_id"] == packet["probe_id"] and
                p["query"] == old["query"] == packet["query"], f"{pid}: changed probe")
        criteria = judge._criteria(p)
        require(packet["pass_criteria"] == {cid: c["text"] for cid, c in criteria.items()},
                f"{pid}: criterion text drift")
        require(set(answers[pid]) == set(old["results"]) == set(judge.AGENT_NAMES), f"{pid}: missing agent")
        require({g["candidate"] for g in old["results"].values()} == set(judge.LABELS), f"{pid}: invalid candidate map")
        # 匿名映射以归档判分为准重建：v4 运行的 scenario_id 曾改名，种子洗牌不可复现，
        # 但匿名协议本身（每题 A/B/C 各一份、裁判不见身份）保持不变。
        label_of = {agent: old["results"][agent]["candidate"] for agent in judge.AGENT_NAMES}
        packet["candidates"] = {label_of[agent]: answers[pid][agent] for agent in judge.AGENT_NAMES}
        for agent in judge.AGENT_NAMES:
            original = old["results"][agent]
            label = original["candidate"]
            require(original["answer"] == answers[pid][agent], f"{pid}/{label}: changed answer")
            rows.append({
                "batch": batch, "scenario_id": sid, "branch": None, "query_kind": None,
                "probe_id": pid, "agent": agent, "candidate": label, "query": p["query"],
                "answer": answers[pid][agent], "abstention": False,
                "criteria": criteria, "old": original,
            })
    return req, rows


def old_replay(rows):
    """Replay archived verdict/reason ratings to prove the decode path reproduces them."""
    scores = {}
    for r in rows:
        cells = scores.setdefault(r["probe_id"], {}).setdefault(r["candidate"], {})
        for cid, g in r["old"]["ratings"].items():
            cells[cid] = {"verdict": g["verdict"], "reason": g["reason"]}
    return {"scores": scores}


def decoded(request, rows, response):
    probes = request["payload"]["probes"]
    packets = {p["probe_id"]: p for p in probes}
    judge._exact_keys(response, ["scores"], "裁判返回")
    judge._exact_keys(response["scores"], list(packets), "裁判题包")
    judge._validate_scores(response, probes)
    output = []
    for r in rows:
        pid, label = r["probe_id"], r["candidate"]
        ratings = response["scores"][pid][label]
        verdict = "PASS" if all(g["verdict"] == "PASS" for g in ratings.values()) else "FAIL"
        output.append({**r, "new": {"candidate": label, "answer": r["answer"], "ratings": ratings, "verdict": verdict}})
    return output


def decode_batch(batch, response):
    require(batch in BATCHES, "Unknown batch")
    rows = [r for r in read(OUT/"candidate_index.json") if r["batch"] == batch]
    req = read(OUT/"requests"/f"{batch}.json")
    return decoded(req, rows, response)


def prepare():
    sources = {}

    def source(path):
        sources[str(path.relative_to(ROOT).as_posix())] = digest_file(path)
        return read(path)

    all_rows = []
    requests = {}
    for batch in BATCHES:
        request, rows = make_week(batch, source)
        replay = old_replay(rows)
        require(request["system"] == judge.JUDGE_PROMPT, f"{batch}: judge prompt mismatch")
        material = json.dumps(request, ensure_ascii=False)
        require(not any(name in material for name in (*judge.AGENT_NAMES, "StateWiki", "StaticWiki", "RawChat")),
                f"{batch}: agent identity in anonymous request")
        require(len(rows) == 15 and len({(r["probe_id"], r["candidate"]) for r in rows}) == 15, batch)
        output = decoded(request, rows, replay)
        require(all(r["new"] == r["old"] for r in output), f"{batch}: cannot reproduce archived scores/evidence")
        same_or_save(OUT/"requests"/f"{batch}.json", request)
        requests[batch] = {"questions": 5, "candidates": 15, "request_sha256": canonical_digest(request),
                           "frozen_prompt_sha256": sha256(request["system"].encode()).hexdigest(),
                           "old_machine_verdicts_and_evidence_replayed": 15}
        all_rows.extend(rows)
    require(len(all_rows) == 30 and sum(r["abstention"] for r in all_rows) == 0, "Source coverage mismatch")
    same_or_save(OUT/"candidate_index.json", all_rows)
    manifest = {"candidates": 30, "criteria": 60, "abstentions": 0, "original_judge_response_model": "deepseek-flash",
                "state_agent_version": 4, "requests": requests, "sources": dict(sorted(sources.items()))}
    same_or_save(OUT/"source_manifest.json", manifest)
    return manifest


if __name__ == "__main__":
    m = prepare()
    print("Verified", m["candidates"], "v4 candidates,", m["criteria"], "criteria,", len(m["sources"]), "source files")
