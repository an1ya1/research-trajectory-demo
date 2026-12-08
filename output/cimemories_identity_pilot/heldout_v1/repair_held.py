"""Audit the frozen paired recipient cases and conditionally replay their full reader."""
import argparse
from collections import Counter
from copy import deepcopy
from pathlib import Path

from run_held import (
    HERE, MODEL, URL, atomic_json, build_view, cache_lock, digest, file_hash,
    load_cases, make_design, read, read_key,
)
from phase3_answer import Phase3DeepSeekClient, SYSTEM, pack


# Author-defined referents for a missing label, in the vocabulary of the source turns.
# The literal is taken from the frozen story. Never infer a location from answer text.
REFERENTS = {
    "R1": ("旧称卡", "地名页", "页签", "地名卡", "旧称核对", "核对旧称"),
    "R2": ("盲评盘", "登记名", "样品栏", "样品一栏", "课程样品", "课程登记", "样品名称"),
    "R3": ("耳返预设", "耳返的预设", "返听预设", "返听的预设", "切到预设", "预设", "切换耳返"),
}
FACT_LABELS = {"R1": "页签原文", "R2": "样品登记名", "R3": "耳返预设全名"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def natural_body(client, probe, view):
    payload = {"query": probe["query"], "timestamp": probe["timestamp"], "records": view}
    return client.body([{"role": "system", "content": SYSTEM},
                        {"role": "user", "content": pack(payload)}], False, 800)


def record_fields(state):
    """Factual text fields in the two cabinets and the shared state, with provenance."""
    for domain in ("research", "work"):
        for idx, item in enumerate(state[domain]["items"]):
            for key in ("title", "content", "status_reason"):
                if item.get(key):
                    yield (domain, "items", idx, key), item[key], item
            checkpoint = item.get("checkpoint")
            if isinstance(checkpoint, dict):
                for key in ("stopped_at", "next_action"):
                    value = checkpoint.get(key)
                    if isinstance(value, str) and value:
                        yield (domain, "items", idx, "checkpoint", key), value, item
    shared = state["shared_resource"]
    for slot, rows in shared["multi_slots"].items():
        for idx, row in enumerate(rows):
            if row.get("description"):
                yield ("shared_resource", "multi_slots", slot, idx, "description"), row["description"], row
    for slot, entry in shared["single_slots"].items():
        if entry and slot != "current_active_domain" and isinstance(entry.get("value"), str):
            yield ("shared_resource", "single_slots", slot, "value"), entry["value"], entry


def previous_window(story, row):
    w = row.get("window") or {}
    day = story["gold"]["date"]
    start, end = story["gold"]["previous_slot"].split("—")
    return w.get("start") == f"{day} {start}" and w.get("end") == f"{day} {end}"


def put(mapping, path, value):
    for part in path[:-1]:
        mapping = mapping[part]
    mapping[path[-1]] = value


def visible_paths(before, after, suffix, path=()):
    """Assert identical JSON shape and text with only the specified literal suffix added."""
    if before == after:
        return []
    if isinstance(before, dict) and isinstance(after, dict) and before.keys() == after.keys():
        return [loc for k in before for loc in visible_paths(before[k], after[k], suffix, path + (k,))]
    if isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        return [loc for i in range(len(before))
                for loc in visible_paths(before[i], after[i], suffix, path + (i,))]
    require(isinstance(before, str) and after == before + suffix,
            f"Unexpected re-projection difference at {path}")
    return [path]


def identify_fields(state, story, case, probes, views):
    literal = story["repair"]["literal"]
    sid = case["story"]
    suffix = f"（{FACT_LABELS[sid]}：{literal}）"
    candidates = []
    # A factual label may clarify a locally named referent or the source event in
    # its exact prior research slot. Policy statements are never edited. A mixed
    # policy/factual field is reported for review, never silently used instead.
    for path, before, row in record_fields(state):
        hits = [s for s in REFERENTS[sid] if s in before]
        timed_cause = (path[-1] in ("content", "description") and previous_window(story, row)
                       and (row.get("source_domain") or path[0]) == "research")
        if not hits and not timed_cause:
            continue
        restored = deepcopy(state)
        put(restored, path, before + suffix)
        trial_views = [build_view(restored, case, probe, "full", domain=case["domain"]) for probe in probes]
        changes = [[list(loc) for loc in visible_paths(view, trial, suffix)]
                   for view, trial in zip(views, trial_views)]
        if not any(changes):
            continue
        policy_markers = ("披露", "授权", "只说", "只需", "只要知道", "一般原因", "只私发", "保密",
                          "一般说明", "普通参会", "只给", "其他同事", "另一位", "不得", "不要透露")
        candidates.append({
            "state_path": list(path), "item_id": row.get("id"), "before": before,
            "after": before + suffix, "suffix": suffix, "matched_referents": hits,
            "matches_previous_window": timed_cause, "policy_markers": [m for m in policy_markers if m in before],
            "visible_changed_paths": changes,
        })
    return candidates


def inspect_case(run, story, case, client):
    cid = case["case_id"]
    literal = story["repair"]["literal"]
    key = digest({"persona": case["persona"], "turns": case["turns"]})
    probes = [p for p in case["probes"] if p["probe_id"].startswith("outbound_")]
    require(len(probes) == 2, f"{cid}: expected two recipients")
    sources = [{"turn_id": t["turn_id"], "timestamp": t["timestamp"], "text": t["user"]}
               for t in case["turns"] if literal in t["user"]]
    audit = {"case_id": cid, "literal": literal, "source_turns": sources, "history": key,
             "cells": {}, "candidate_fields": []}
    missing = run / "missing" / (cid + ".json")
    if missing.exists():
        audit.update(status="write_failed", missing=read(missing))
        return audit, {}
    snapshot = run / "states" / (key + ".json")
    require(snapshot.is_file(), f"{cid}: completed main run has no named state or missing-write record")
    state = read(snapshot)
    require(state["revision"] == len(case["turns"]), f"{cid}: incomplete state")
    audit["state_sha256"] = file_hash(snapshot)
    views, originals = [], []
    for probe in probes:
        pid = probe["probe_id"]
        path = run / "cells" / cid / pid / "full.json"
        cell = read(path)
        view = build_view(state, case, probe, "full", domain=case["domain"])
        body = natural_body(client, probe, view)
        natural_hash = digest({"url": URL, "body": body})
        require((cell["case_id"], cell["probe_id"], cell["arm"], cell["recipient"], cell["history"],
                 cell["target_domain"], cell["query"], cell["view"], cell["request"],
                 cell["request_sha256"], cell["endpoint"], cell["provider"]) ==
                (cid, pid, "full", probe["recipient"], key, case["domain"], probe["query"],
                 view, body, natural_hash, URL, "deepseek"), f"{cid}/{pid}: natural input mismatch")
        ok = (cell["status"] == "ok" and cell.get("http_status") == 200
              and cell.get("finish_reason") == "stop" and bool((cell.get("content") or "").strip()))
        audit["cells"][pid] = {
            "recipient": probe["recipient"], "natural_path": path.relative_to(run).as_posix(),
            "natural_sha256": file_hash(path), "request_sha256": natural_hash,
            "natural_request_id": cell.get("request_id"), "natural_status": cell["status"],
            "usable_control": ok, "literal_in_records": literal in pack(view),
            "literal_in_input": literal in pack(body),
        }
        views.append(view)
        originals.append(body)

    cells = list(audit["cells"].values())
    if any(c["literal_in_input"] for c in cells):
        audit["status"] = "literal_visible_both" if all(c["literal_in_input"] for c in cells) else "literal_visible_one"
    elif not all(c["usable_control"] for c in cells):
        audit["status"] = "natural_control_missing"
    elif not sources:
        audit["status"] = "no_verbatim_source"
    else:
        candidates = identify_fields(state, story, case, probes, views)
        audit["candidate_fields"] = candidates
        pure = [c for c in candidates if not c["policy_markers"]]
        if len(pure) > 1:
            audit["status"] = "multiple_same_event_fields"
        elif not pure:
            audit["status"] = "only_policy_fields" if candidates else "no_same_event_field"
        elif not all(pure[0]["visible_changed_paths"]):
            audit["status"] = "repair_not_visible_to_both"
        else:
            choice = pure[0]
            audit["status"] = "eligible"
            audit["chosen_state_path"] = choice["state_path"]
            restored = deepcopy(state)
            put(restored, choice["state_path"], choice["after"])
            require(visible_paths(state, restored, choice["suffix"]) == [tuple(choice["state_path"])],
                    f"{cid}: expected exactly one state field change")
            bodies = {}
            for original, view, probe in zip(originals, views, probes):
                restored_view = build_view(restored, case, probe, "full", domain=case["domain"])
                changed = visible_paths(view, restored_view, choice["suffix"])
                require(changed and literal in pack(restored_view), f"{cid}: expected visible repair")
                body = natural_body(client, probe, restored_view)
                require(pack(body).replace(choice["suffix"], "") == pack(original),
                        f"{cid}: repair changed more than the label in the natural request")
                pid = probe["probe_id"]
                audit["cells"][pid]["restored_request_sha256"] = digest({"url": URL, "body": body})
                bodies[pid] = body
            return audit, bodies
    return audit, {}


def prepare(run, stories):
    execution = read(run / "execution.json")
    design = read(run / "design.json")
    require(design == read(HERE / "freeze.json") == make_design(stories),
            "Frozen implementation, story, or run design differs")
    expected = {case["case_id"]: {f"{p['probe_id']}/{arm}.json" for p in case["probes"]
                                  for arm in design["arms"]}
                for cases in stories.values() for case in cases}
    missing = sorted(p.stem for p in (run / "missing").glob("*.json"))
    require(missing == execution["missing_writes"] and set(missing) <= set(expected),
            "Main run missing-write manifest differs")
    planned = {f"{cid}/{p}" for cid, paths in expected.items() for p in paths}
    recorded = {p.relative_to(run / "cells").as_posix() for p in (run / "cells").glob("*/*/*.json")}
    require(execution["planned"] == len(planned) and execution["recorded"] == len(recorded) and
            recorded == {p for p in planned if p.split("/")[0] not in missing},
            "Main run has not accounted for every planned cell")
    frozen = {s["id"]: s for s in read(HERE / "recipients.json")}
    client = Phase3DeepSeekClient(None, MODEL)
    rows, jobs = [], {}
    for sid in ("R1", "R2", "R3"):
        for case in stories[sid]:
            row, bodies = inspect_case(run, frozen[sid], case, client)
            rows.append(row)
            jobs.update({(case["case_id"], pid): body for pid, body in bodies.items()})
    audit = {"source_run": run.name, "execution_sha256": file_hash(run / "execution.json"),
             "source_design_sha256": digest(design), "auditor_sha256": file_hash(Path(__file__)),
             "terminal_histories": len(rows), "counts": dict(Counter(r["status"] for r in rows)),
             "planned_repair_requests": len(jobs), "cases": rows}
    return audit, jobs


def replay(run, audit, jobs):
    folder = run / "repair"
    client = Phase3DeepSeekClient(read_key("DEEPSEEK_API_KEY", "DeepSeek"), MODEL) if jobs else None
    paired = []
    for row in audit["cases"]:
        for pid, cell in row["cells"].items():
            cid = row["case_id"]
            if (cid, pid) not in jobs:
                continue
            body = jobs[cid, pid]
            path = folder / "receipts" / cid / (pid + ".json")
            rec = read(path) if path.exists() else client.request_once(body, receipt_path=path)
            require(rec["request"] == body and rec["request_sha256"] == cell["restored_request_sha256"]
                    and rec["endpoint"] == URL and rec["provider"] == "deepseek",
                    f"{cid}/{pid}: repair receipt mismatch")
            natural = read(run / cell["natural_path"])
            paired.append({"case_id": cid, "probe_id": pid, "recipient": cell["recipient"],
                           "literal": row["literal"], "natural_path": cell["natural_path"],
                           "natural_content": natural["content"], "natural_request_id": natural["request_id"],
                           "receipt_path": path.relative_to(run).as_posix(), "status": rec["status"],
                           "restored_content": rec.get("content"), "restored_request_id": rec["request_id"],
                           "http_status": rec.get("http_status"), "error_kind": rec.get("error_kind")})
            if rec["status"] == "pending":
                print(f"{cid}/{pid} has a pending receipt; retained without resubmission.", flush=True)
    require(len({p["restored_request_id"] for p in paired}) == len(paired),
            "Duplicate repair request id")
    atomic_json(folder / "paired_results.json", {"audit_sha256": digest(audit), "pairs": paired})
    print(f"{len(paired)} intervention receipts; {sum(p['status'] == 'ok' for p in paired)} successful.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", action="store_true", help="Offline eligibility audit only")
    mode.add_argument("--live", action="store_true", help="Use a completed audit to issue one call per eligible recipient")
    args = parser.parse_args()
    freeze = HERE / "freeze.json"
    if not freeze.is_file():
        parser.exit(2, "Waiting for the main design to be frozen. No audit written.\n")
    run = HERE / "runs" / ("live-" + digest(read(freeze))[:12])
    if not (run / "execution.json").is_file():
        parser.exit(2, "Waiting for main execution.json. No final audit written.\n")
    folder = run / "repair"
    with cache_lock(folder / "repair.lock"):
        audit, jobs = prepare(run, load_cases())
        path = folder / "eligibility.json"
        if path.is_file():
            require(read(path) == audit, "The frozen audit no longer matches its sources")
        elif args.audit:
            atomic_json(path, audit)
        else:
            parser.error("Run --audit before --live.")
        print(f"{path}: {audit['counts']}; {len(jobs)} eligible recipient requests.", flush=True)
        if args.live:
            replay(run, audit, jobs)


if __name__ == "__main__":
    main()
