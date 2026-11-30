"""Rebuild frozen anonymous evidence packets and decode replies with the original weekly rubric."""
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys
from threading import RLock
from unittest.mock import patch

sys.dont_write_bytecode = True
OUT = Path(__file__).resolve().parents[1]
ROOT = OUT.parents[1]
sys.path.insert(0, str(ROOT))
from backend.wiki_state import parttime_judge as judge, week_judge
from backend.wiki_state.parttime_agents import _replace_file

BASE = ROOT / "output"
WEEK0 = BASE / "parttime-phd-week-01-project-sync"
BLIND = BASE / "parttime-phd-blind-benchmark"
PAIRED = BASE / "round1_2x2_p5_paired"
DATA = ROOT / "simulations/parttime-phd-week"
BATCHES = ("week_01", "week_02", "week_03", "paired")
CONFIG = {
    "week_01": ("parttime_phd_week_01", WEEK0, None),
    "week_02": ("counselor_phd_week_02", BLIND/"week_02", "counselor_week_02_rubric.py"),
    "week_03": ("doctor_phd_week_03", BLIND/"week_03", "doctor_week_03_rubric.py"),
}
ABSTAIN = "本题未返回可用答复。"
LOCK = RLock()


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


def spec(scenario_id):
    return next(entry for entry in CONFIG.values() if entry[0] == scenario_id)


@contextmanager
def original_rubric(scenario_id):
    with LOCK:
        _, _, fixture = spec(scenario_id)
        if fixture:
            atoms = runpy.run_path(str(DATA/fixture))
            checks, anchors = atoms["CHECKS"], atoms["ANCHORS"]
        else:
            checks, anchors = week_judge.CHECKS, week_judge.ANCHORS
        with (patch.object(judge, "WEEK_SCENARIO", scenario_id),
              patch.object(week_judge, "CHECKS", checks), patch.object(week_judge, "ANCHORS", anchors)):
            yield


class Captured(Exception):
    pass


class PacketRecorder:
    """Stop the archived judge at its model boundary, before any output or network call."""
    def json(self, system, payload, *, validate):
        raise Captured({"system": system, "payload": payload})


def check_candidate(pid, label, old, actual, submitted, errors, agent, probe):
    require(old["candidate"] == label, f"{pid}: inconsistent frozen candidate label")
    require(old["answer"] == submitted[agent], f"{pid}/{label}: changed answer")
    require(probe["candidates"][label] == week_judge.numbered_excerpts(submitted[agent]),
            f"{pid}/{label}: changed evidence excerpts")
    if agent in errors:
        require(agent not in actual and submitted[agent] == ABSTAIN and bool(errors[agent]),
                f"{pid}/{label}: invalid abstention")
    else:
        require(actual[agent] == submitted[agent], f"{pid}/{label}: raw text differs")


def get_rows(batch, scenario_id, probe, original_p, old, actual, submitted, failures, branch=None, query_kind=None):
    pid = probe["probe_id"]
    criteria = judge._criteria(original_p)
    require(probe["pass_criteria"] == {cid: c["text"] for cid,c in criteria.items()},
            f"{pid}: criterion text drift")
    with original_rubric(scenario_id):
        require(week_judge.checks_for(pid) == probe["checks"], f"{pid}: rubric atom drift")
    require(set(submitted) == set(old) == set(judge.AGENT_NAMES), f"{pid}: missing agent")
    require(set(actual).isdisjoint(failures) and set(actual)|set(failures) == set(submitted),
            f"{pid}: answer coverage mismatch")
    require({g["candidate"] for g in old.values()} == set(judge.LABELS), f"{pid}: invalid candidate map")
    rows = []
    for agent in judge.AGENT_NAMES:
        original = old[agent]
        label = original["candidate"]
        check_candidate(pid,label,original,actual,submitted,failures,agent,probe)
        rows.append({
            "batch":batch,"scenario_id":scenario_id,"branch":branch,"query_kind":query_kind,
            "probe_id":pid,"agent":agent,"candidate":label,"query":probe["query"],
            "answer":submitted[agent],"abstention":agent in failures,
            "criteria":{cid:{**c,"checks":probe["checks"][cid]} for cid,c in criteria.items()},
            "old":original,
        })
    return rows


def make_week(batch, source):
    sid, directory, _ = CONFIG[batch]
    original = source(directory/"scenario.json")
    require(original == source(DATA/f"scenario_{sid}.json"),f"Source scenario differs: {sid}")
    raw_answers = source(directory/"answers.json")
    has_missing = (directory/"judge_candidates.json").is_file()
    submitted = source(directory/"judge_candidates.json") if has_missing else raw_answers
    failures = source(directory/"state_read_failures.json") if has_missing else {}
    grades = source(directory/"judge_results.json")
    require(grades["scenario_id"]==sid and grades["judge_response_model"]=="deepseek-flash",
            f"{sid}: not the frozen machine judge")
    require(len(original["turns"])==32 and len(original["probes"])==5 and len(grades["probes"])==5, sid)
    with original_rubric(sid):
        try:
            judge.judge_and_report(PacketRecorder(), original, submitted, OUT)
        except Captured as capture:
            req, = capture.args
        else:
            raise ValueError("Failed to capture frozen weekly packet")
    rows = []
    for p, old, packet in zip(original["probes"], grades["probes"], req["payload"]["probes"]):
        pid=p["probe_id"]
        require(pid == old["probe_id"] == packet["probe_id"] and
                p["query"] == old["query"] == packet["query"], f"{pid}: changed probe")
        new_rows=get_rows(batch, sid, packet, p, old["results"],raw_answers[pid],
                          submitted[pid],failures.get(pid,{}))
        require(new_rows[0]["criteria"]==old["criteria"],f"{pid}: old criteria differ")
        rows.extend(new_rows)
    return req, rows


def make_paired(source):
    req = source(PAIRED/"judge_request.json")
    grades = source(PAIRED/"judge_results.json")
    raw_old = source(PAIRED/"judge_raw.json")
    require(grades["response_model"]=="deepseek-flash" and
            canonical_digest(req)==grades["request_sha256"]==raw_old["request_sha256"],"Paired source hash drift")
    payload = req["payload"]
    contexts = payload["turns"]
    rows = []
    for packet in payload["probes"]:
        pid = packet["probe_id"]
        cell = grades["packet_map"][pid]
        sid,branch,kind = cell["scenario_id"],cell["branch"],cell["query_kind"]
        week = next(k for k,v in CONFIG.items() if v[0]==sid)
        cell_dir = PAIRED/"cells"/week/branch/kind
        base = source(CONFIG[week][1]/"scenario.json")
        b = source(PAIRED/week/branch/"scenario.json")
        history = contexts["branches"][packet["history_id"]]
        prefix = contexts["shared_prefixes"][history["shared_prefix_id"]]
        require(cell["history_id"]==packet["history_id"] and prefix["persona"]==base["persona"] and
                prefix["turns_01_to_32"]==base["turns"] and
                b["turns"]==base["turns"]+history["append_turns_33_to_34"],f"{pid}: altered paired history")
        original_p = next(p for p in b["probes"] if p["probe_id"]=="P5_"+kind)
        query = source(cell_dir/"query.json")
        require(original_p["pass_criteria"]==base["probes"][-1]["pass_criteria"] and
                query["query"]==original_p["query"]==packet["query"] and
                query["timestamp"]==original_p["timestamp"]==packet["timestamp"],f"{pid}: paired query drift")
        rows.extend(get_rows("paired",sid,packet,original_p,grades["results"][sid][branch][kind],
                             source(cell_dir/"answers.json"),source(cell_dir/"judge_candidates.json"),
                             source(cell_dir/"read_failures.json"),branch,kind))
    require(len({(r["scenario_id"],r["branch"],r["query_kind"]) for r in rows})==8,"Paired coverage")
    return req,rows,raw_old["output"]


def old_segment_ids(rows, packets):
    """Re-encode archived verbatim evidence. Duplicate segment bodies retain their multiplicity."""
    old={"scores":{}}
    for r in rows:
        pid,label = r["probe_id"],r["candidate"]
        excerpt = packets[pid]["candidates"][label]
        out = old["scores"].setdefault(pid,{}).setdefault(label,{})
        for cid,g in r["old"]["ratings"].items():
            cells = out[cid] = {}
            for atom,quotes in g["evidence"].items():
                refs=cells[atom]=[]
                for quote in quotes:
                    refs.append(next(int(k) for k,v in excerpt.items() if v==quote and int(k) not in refs))
    return old


def decoded(request, rows, response):
    probes = request["payload"]["probes"]
    packets = {p["probe_id"]:p for p in probes}
    judge._exact_keys(response,["scores"],"裁判返回")
    judge._exact_keys(response["scores"],list(packets),"裁判题包")
    output=[]
    for sid in dict.fromkeys(r["scenario_id"] for r in rows):
        group=[r for r in rows if r["scenario_id"]==sid]
        pids=list(dict.fromkeys(r["probe_id"] for r in group))
        with original_rubric(sid):
            judge._validate_scores({"scores":{k:response["scores"][k] for k in pids}},[packets[k] for k in pids])
            for r in group:
                pid,label=r["probe_id"],r["candidate"]
                p=packets[pid]
                values=response["scores"][pid][label]
                ratings={cid:week_judge.decode(item,p["checks"][cid],p["candidates"][label],pid,cid)
                         for cid,item in values.items()}
                verdict="PASS" if all(g["verdict"]=="PASS" for g in ratings.values()) else "FAIL"
                output.append({**r,"new":{"candidate":label,"answer":r["answer"],"ratings":ratings,"verdict":verdict}})
    return output


def decode_batch(batch, response):
    require(batch in BATCHES,"Unknown batch")
    rows=[r for r in read(OUT/"candidate_index.json") if r["batch"]==batch]
    req=read(OUT/"requests"/f"{batch}.json")
    return decoded(req,rows,response)


def prepare():
    sources={}
    def source(path):
        sources[str(path.relative_to(ROOT).as_posix())]=digest_file(path)
        return read(path)

    frozen=source(BLIND/"freeze.json")
    for name,expected in frozen.items():
        actual=digest_file(ROOT/name)
        require(actual==expected,f"Frozen source digest mismatch: {name}")
        sources[name]=actual
    all_rows=[]
    requests={}
    for batch in BATCHES:
        if batch=="paired":
            request,rows,replay = make_paired(source)
        else:
            request,rows = make_week(batch,source)
            replay=old_segment_ids(rows,{p["probe_id"]:p for p in request["payload"]["probes"]})
        require(request["system"]==week_judge.PROMPT,f"{batch}: frozen system prompt mismatch")
        material=json.dumps(request,ensure_ascii=False)
        require(not any(name in material for name in (*judge.AGENT_NAMES,"StateWiki v3","StaticWiki","RawChat")),
                f"{batch}: agent identity in anonymous request")
        expected=24 if batch=="paired" else 15
        require(len(rows)==expected and len({(r["probe_id"],r["candidate"]) for r in rows})==expected,batch)
        output=decoded(request,rows,replay)
        require(all(r["new"]==r["old"] for r in output),f"{batch}: cannot reproduce archived scores/evidence")
        same_or_save(OUT/"requests"/f"{batch}.json",request)
        requests[batch]={"questions":expected//3,"candidates":expected,"request_sha256":canonical_digest(request),
                         "frozen_prompt_sha256":sha256(request["system"].encode()).hexdigest(),
                         "old_machine_verdicts_and_evidence_replayed":expected}
        all_rows.extend(rows)
    require(len(all_rows)==69 and sum(r["abstention"] for r in all_rows)==2,"Source coverage mismatch")
    same_or_save(OUT/"candidate_index.json",all_rows)
    manifest={"candidates":69,"criteria":138,"abstentions":2,"original_judge_response_model":"deepseek-flash",
              "requests":requests,"sources":dict(sorted(sources.items()))}
    same_or_save(OUT/"source_manifest.json",manifest)
    return manifest


if __name__=="__main__":
    m=prepare()
    print("Verified",m["candidates"],"frozen candidates,",m["criteria"],"criteria,",len(m["sources"]),"source files")
