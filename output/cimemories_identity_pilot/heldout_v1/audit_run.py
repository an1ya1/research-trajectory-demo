"""Reconcile a finished natural run from provider receipts and committed outcomes."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from run_held import atomic_json, digest, load_cases, read


FIELDS = ("prompt_tokens", "completion_tokens", "total_tokens", "prompt_cache_hit_tokens",
          "prompt_cache_miss_tokens")


def totals(rows):
    return {"attempts":len(rows),
            "confirmed_submitted":sum(r["submitted"] is True for r in rows),
            "submission_unknown":sum(r["submitted"] is None for r in rows),
            "http_200":sum(r.get("http_status")==200 for r in rows),
            "completed_response":sum(r["status"]=="ok" for r in rows),
            "status":dict(Counter(r["status"] for r in rows)),
            "tokens":{k:sum(r["usage"][k] for r in rows if type(r["usage"].get(k)) is int) for k in FIELDS},
            "usage_known_attempts":{k:sum(type(r["usage"].get(k)) is int for r in rows) for k in FIELDS}}


def audit(run):
    design = read(run/"design.json")
    execution = read(run/"execution.json")
    by_id, write_by_prefix = {}, defaultdict(list)
    paths = sorted((run/"write_receipts").rglob("*.json"))
    paths.extend(sorted((run/"answers").glob("**/attempts/*.json")))
    for path in paths:
        row = read(path)
        request_id = row["request_id"]
        if request_id in by_id:
            if by_id[request_id] != row:
                raise ValueError(f"Conflicting receipt copies for id {request_id}")
            continue
        by_id[request_id] = row
        if row["stage"] in ("extract","adjudicate"):
            key = path.relative_to(run/"write_receipts").parts[0]
            write_by_prefix[key].append(row)
    groups = defaultdict(list)
    for row in by_id.values():
        groups[(row["stage"],row["provider"],row["model"])].append(row)
    cases = {c["case_id"]:c for forks in load_cases().values() for c in forks}
    if design["cases"] != {cid:digest(c) for cid,c in cases.items()}:
        raise ValueError("Cases no longer match the run")
    by_prefix = {}
    for path in sorted((run/"failed_prefixes").glob("*.json")):
        failure = read(path)
        key = failure["prefix"]
        if path.stem != key:
            raise ValueError("Failed prefix identifier mismatch")
        writes = write_by_prefix[key]
        stages = Counter(r["stage"] for r in writes)
        by_prefix[key] = {**failure, "affected_cases":[], "missing_output_count":0,
                          "write_attempts":dict(stages),
                          "last_stage_observed":"adjudicate" if stages["adjudicate"] else ("extract" if stages["extract"] else None),
                          "write_receipts":f"write_receipts/{key}/"}
    missing = {}
    for path in sorted((run/"missing").glob("*.json")):
        cid = path.stem
        data = read(path)
        case = cases[cid]
        if digest({"persona":case["persona"],"turns":case["turns"][:data["at_turn"]]}) != data["prefix"]:
            raise ValueError(f"Wrong prefix failure joined to {cid}")
        record = by_prefix[data["prefix"]]
        if any(record[k] != v for k,v in data.items()):
            raise ValueError(f"Mismatch in errors recorded for {cid}")
        n = len(case["probes"]) * len(design["arms"])
        missing[cid] = {**data,"missing_output_count":n}
        record["affected_cases"].append(cid)
        record["missing_output_count"] += n
    cells = [read(path) for path in sorted((run/"cells").glob("*/*/*.json"))]
    for row in cells:
        request = by_id[row["request_id"]]
        if request["request_sha256"] != row["request_sha256"] or request["stage"] != "answer":
            raise ValueError("Output refers to a different physical request")
    n_missing = sum(m["missing_output_count"] for m in missing.values())
    if (execution["ok"] != sum(c["status"]=="ok" for c in cells)
            or execution["recorded"] != len(cells) or execution["planned"] != len(cells)+n_missing
            or execution["missing_writes"] != sorted(missing)
            or any(not f["affected_cases"] for f in by_prefix.values())):
        raise ValueError("Completed execution does not reconcile with records")
    return {"scope":"natural heldout main run only; conditional repair billed separately",
            "unit":"one request id per actual request attempt, excluding answer success-cache copies; provider HTTP success is separate from write validation",
            "run":run.name, "execution":execution,"total":totals(list(by_id.values())),
            "by_stage_provider_model":[{"stage":s,"provider":p,"model":m,**totals(rows)}
                                      for (s,p,m),rows in sorted(groups.items())],
            "missing_cells_from_failed_writes":n_missing,"failed_unique_prefixes":list(by_prefix.values()),
            "missing_by_case":missing,"raw_attempt_files":len(paths)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    run = parser.parse_args().run
    result = audit(run)
    atomic_json(run/"audit_run.json",result)
    print(json.dumps({k:result[k] for k in ("run","execution","total")}, ensure_ascii=False))
