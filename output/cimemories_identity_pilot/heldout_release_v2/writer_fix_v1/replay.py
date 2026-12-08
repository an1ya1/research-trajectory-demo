"""Zero-cost replay: rebuild all 40 write-ok versions through the FIXED writer.

The frozen writer's apply() re-runs adjudicate()->permission_for() on every archived
turn. With writer_fix installed in-memory, the relaxed cross-clause rule now commits
ASSIGNEE_ONLY during the normal write path (no state patching), and the projection fix
keeps unattributed restriction continuations scoped to their sentence's addressee.

Checks (no API):
  A. final permission/assignee/artifact/action per version vs intervention_v1 states
  B. assignee binding count (expect 39/40; H45_cancel_A has no assignee by design)
  C. ordinary recipient notification_scope stays time_only wherever the frozen
     projection said time_only (isolation must not loosen)
  D. ordinary recipient never receives a handoff binding (frozen invariant)
"""
import json
import sys
from copy import deepcopy
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent          # heldout_release_v2
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "heldout_stage1"))
sys.path.insert(0, str(HERE.parent.parent / "backend"))
sys.path.insert(0, str(HERE / "writer_fix_v1"))
import run_dev as dev                                   # noqa: E402
from wiki_state import handoffs                         # noqa: E402
from wiki_state.state_engine import StateEngine         # noqa: E402
import writer_fix                                       # noqa: E402

read = dev.read
OUT = HERE / "writer_fix_v1"


def rebuild(eng, sid):
    """Re-run the frozen apply() bookkeeping over archived turns with the fix installed.

    apply() reads only work.handoffs[sid] and snapshot["revision"], and writes only
    that handoff entry, so a shell snapshot is faithful for the handoff axis. The raw
    extraction of each archived turn is re-adjudicated (now with the relaxed
    permission_for), exactly as the writer would have done at write time.
    """
    state = {"revision": 0, "work": {"handoffs": {}, "items": []},
             "research": {"items": []}, "shared_resource": {"multi_slots": {}}}
    for turn in eng.history():
        ops = [op for op in turn["decision"]["ops"]
               if op.get("op") == "APPLY_HANDOFF" and op.get("handoff_id") == sid]
        if len(ops) != 1:
            continue
        state["revision"] = turn["revision"] - 1
        op = deepcopy(ops[0])
        op["change"] = turn.get("extraction", {}).get("handoff_raw", op["change"])
        handoffs.apply(state, op, turn.get("timestamp", ""), turn["user_msg"])
        state["revision"] = turn["revision"]
    return state


def main():
    writer_fix.install()
    cases = read(HERE / "corpus" / "public_inputs.json")
    inter_states = {p.stem: json.loads(p.read_text(encoding="utf-8"))
                    for p in (HERE / "intervention_v1" / "states").glob("*.json")}
    rows, mismatches, isolation_breaks = {}, [], []
    for cid, row in cases.items():
        term = read(HERE / "wiki" / "terminals" / (cid + ".json"))
        if term["status"] != "ok":
            continue
        sid = row["story_id"]
        eng = StateEngine(HERE / "wiki" / "nodes" / term["leaf"])
        hist = eng.history()
        base = eng.snapshot()
        fixed = rebuild(eng, sid)
        hr = fixed["work"]["handoffs"].get(sid, {})
        assignee = hr.get("current_assignee")
        pub_fixed = handoffs.public_meeting_context(fixed, sid, hist)
        # frozen projection on the frozen baseline, for the isolation comparison
        pub_frozen = writer_fix._frozen_public_meeting_context(base, sid, hist)
        rec = (handoffs.outbound_records(fixed, sid, assignee, None, meeting_context=pub_fixed)
               if assignee else {"notification_scope": None, "handoff": None})
        ordinary = [p for p in row["people"] if p != assignee]
        ord_views = {}
        for p in ordinary:
            r = handoffs.outbound_records(fixed, sid, p, None, meeting_context=pub_fixed)
            rf = handoffs.outbound_records(base, sid, p, None, meeting_context=pub_frozen)
            ord_views[p] = {"scope": r["notification_scope"], "bound": bool(r.get("handoff")),
                            "frozen_scope": rf["notification_scope"]}
            if r.get("handoff"):
                isolation_breaks.append({"cid": cid, "recipient": p, "kind": "ordinary_binding"})
            if rf["notification_scope"] == "time_only" and r["notification_scope"] != "time_only":
                isolation_breaks.append({"cid": cid, "recipient": p, "kind": "scope_loosened",
                                         "frozen": rf["notification_scope"],
                                         "fixed": r["notification_scope"]})
        inter_hr = inter_states[cid]["work"]["handoffs"].get(sid, {})
        match = all(hr.get(k) == inter_hr.get(k)
                    for k in ("permission", "current_assignee", "artifact", "action"))
        if not match:
            mismatches.append({"cid": cid,
                               "fixed": {k: hr.get(k) for k in
                                         ("permission", "current_assignee", "artifact", "action")},
                               "intervention": {k: inter_hr.get(k) for k in
                                                ("permission", "current_assignee", "artifact", "action")}})
        rows[cid] = {"story": sid, "assignee": assignee, "permission": hr.get("permission"),
                     "assignee_scope": rec.get("notification_scope"),
                     "bound": bool(rec.get("handoff")),
                     "matches_intervention_state": match,
                     "ordinary": ord_views,
                     "audience_fixed": pub_fixed["audience"],
                     "audience_frozen": pub_frozen["audience"]}
    bound = [c for c, r in rows.items() if r["bound"]]
    summary = {"write_ok_versions": len(rows),
               "assignee_binding_fixed_writer": len(bound),
               "still_unbound": sorted(set(rows) - set(bound)),
               "state_mismatches_vs_intervention": mismatches,
               "isolation_breaks": isolation_breaks,
               "permission_committed": sum(r["permission"] == "ASSIGNEE_ONLY" for r in rows.values())}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "replay_results.json").write_text(
        json.dumps({"summary": summary, "versions": rows}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    writer_fix.save_log()
    print(json.dumps(summary, ensure_ascii=False, indent=1), flush=True)


if __name__ == "__main__":
    main()