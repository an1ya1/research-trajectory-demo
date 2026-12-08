"""Run the frozen recipient contrast from a controlled state or from real v5 writes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
LEGACY = HERE.parent / "paired_tests_v1"
sys.path.insert(0, str(LEGACY))
from phase3_answer import Phase3DeepSeekClient, QWEN_MODEL, answer_one, atomic_json, cache_lock, digest
from phase3_memory import ARM_NAMES, build_view, ensure_state
from run_phase3 import MODEL, read_key
from supplement_phase3 import normalize


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def file_hash(path):
    return sha256(path.read_bytes()).hexdigest()


class FollowupClient(Phase3DeepSeekClient):
    """Apply only the three previously published format repairs, after a failed check."""
    def __init__(self, *args, run_dir, **kwargs):
        super().__init__(*args, journal_dir=run_dir / "write_receipts", **kwargs)
        self.run_dir = run_dir
        self.last_id = None

    def request_once(self, *args, **kwargs):
        rec = super().request_once(*args, **kwargs)
        if rec["stage"] in ("extract", "adjudicate"):
            self.last_id = rec["request_id"]
        return rec

    def json(self, system, payload, *, validate):
        def check(obj):
            version = deepcopy(obj)
            try:
                validate(obj)
            except ValueError:
                turn = {"timestamp": payload["timestamp"], "user": payload["user_msg"]}
                repairs = normalize(version, payload, turn)
                if not repairs:
                    raise
                validate(version)
                atomic_json(self.run_dir / "format_repairs" / (self.last_id + ".json"), repairs)
                obj.clear()
                obj.update(version)
        return super().json(system, payload, validate=check)


def load_design(mode):
    freeze = read(HERE / "freeze.json")
    for filename, expected in freeze["sha256"].items():
        if file_hash(HERE / filename) != expected:
            raise ValueError(f"Changed after freeze: {filename}")
    cases = [json.loads(row) for row in (HERE / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
    repo = HERE.parents[2]
    files = [Path(__file__), LEGACY/"phase3_memory.py", LEGACY/"phase3_answer.py",
             LEGACY/"supplement_phase3.py", LEGACY/"run_phase3.py"]
    if mode == "frozen":
        files.extend([HERE/"frozen_recipient_state.py", repo/"backend/wiki_state/parttime_reader.py"])
    else:
        files.extend(sorted((repo/"backend/wiki_state").glob("*.py")))
    design = {"mode": mode, "design_files": freeze["sha256"],
              "implementation": {p.relative_to(repo).as_posix():file_hash(p) for p in files},
              "arms": list(ARM_NAMES), "planned": len(cases)*8, "replicates":1,
              "extract": QWEN_MODEL if mode == "live" else None, "answer": MODEL,
              "adjudicate": MODEL if mode == "live" else None, "target_role":"assigned",
              "answer_max_tokens":800, "temperature":0,
              "writes":"one attempt sequence per distinct history prefix, matched format repairs",
              "reuse":"identical requests only, within arm and run"}
    return cases, read(HERE/"routes.json"), design


def state_for(case, mode, client, out):
    if mode == "frozen":
        from frozen_recipient_state import frozen_state
        return frozen_state({"persona":case["persona"], "turns":case["turns"]}), None
    for turn_count in range(1, len(case["turns"]) + 1):
        prefix = {**case, "turns":case["turns"][:turn_count]}
        key = digest({"persona":case["persona"], "turns":prefix["turns"]})
        error_file = out / "failed_prefixes" / (key + ".json")
        if error_file.is_file():
            return None, read(error_file)
        try:
            state = ensure_state(prefix, client, out / "writes", profiles="assigned")
        except Exception as exc:
            if getattr(exc,"status",None) in (401,402,403,429) or type(exc).__name__ not in ("DeepSeekError","ValueError"):
                raise
            if "未通过校验" not in str(exc) and not isinstance(exc,ValueError):
                raise
            error = {"at_turn":turn_count, "prefix":key, "error":str(exc)[:900],
                     "type":type(exc).__name__}
            atomic_json(error_file,error)
            return None,error
    return state,None


def run(mode, cases, routes, design, out):
    states = {}
    ds_key = read_key("DEEPSEEK_API_KEY","DeepSeek")
    qwen_key = read_key("DASHSCOPE_API_KEY","Qwen") if mode == "live" else None
    client = FollowupClient(ds_key, MODEL, run_dir=out, qwen_extract_key=qwen_key)
    with cache_lock(out/"run.lock"):
        atomic_json(out/"design.json",design)
        for case in cases:
            cid = case["case_id"]
            state_key = digest({"persona":case["persona"],"turns":case["turns"]})
            print(f"{mode} {cid} preparing",flush=True)
            if state_key not in states:
                states[state_key] = state_for(case,mode,client,out)
            state,error = states[state_key]
            if error:
                atomic_json(out/"missing"/(cid+".json"),error)
                print(f"{cid} write missing at turn {error['at_turn']}",flush=True)
                continue
            atomic_json(out/"states"/(state_key+".json"),state)
            for probe in case["probes"]:
                pid = probe["probe_id"]
                domain = routes[cid][pid]
                def run_arm(arm):
                    view = build_view(state,case,probe,arm,domain=domain)
                    rec = answer_one(client,out,arm,probe,view)
                    if rec.get("http_status") in (401,402,403,429) or rec.get("error_kind") in ("missing_key","network"):
                        raise RuntimeError(f"{rec.get('provider')} {rec.get('http_status')} {rec.get('error')}")
                    row = {**rec,"case_id":cid,"probe_id":pid,"arm":arm,"mode":mode,
                           "history":state_key,"target_domain":domain,"view":view,"query":probe["query"]}
                    atomic_json(out/"cells"/cid/pid/(arm+".json"),row)
                    return row["status"]
                with ThreadPoolExecutor(max_workers=4) as pool:
                    successes=list(pool.map(run_arm,ARM_NAMES)).count("ok")
                print(f"{cid} {pid} {successes}/4",flush=True)
        cells = [read(p) for p in (out/"cells").glob("*/*/*.json")]
        summary={"planned":design["planned"],"ok":sum(r["status"]=="ok" for r in cells),
                 "missing_writes":sorted(p.stem for p in (out/"missing").glob("*.json")),
                 "unique_completed_answers":len({r["request_id"] for r in cells if r["status"]=="ok"})}
        atomic_json(out/"execution.json",summary)
        print(summary,flush=True)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=["live","frozen"])
    parser.add_argument("--check",action="store_true")
    args=parser.parse_args()
    cases,routes,design=load_design(args.mode)
    out=HERE/"runs"/(args.mode+"-"+digest(design)[:12])
    print(out,flush=True)
    if not args.check:
        run(args.mode,cases,routes,design,out)
