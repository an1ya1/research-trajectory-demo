"""Zero-cost offline mechanism check: does submitting ASSIGNEE_ONLY restore the assignee binding?

Compares the FROZEN archived state vs the intervention state COPY on the deterministic
read-side view (handoffs.outbound_records). No API calls. The binding is what gates whether
the assignee's draft receives the full item name + executable action (handoffs.py L180).
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent          # heldout_release_v2
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "heldout_stage1"))
sys.path.insert(0, str(HERE.parent.parent / "backend"))
sys.path.insert(0, str(HERE / "intervention_v1"))
import run_dev as dev                                   # noqa: E402
from wiki_state import handoffs                         # noqa: E402
from wiki_state.state_engine import StateEngine         # noqa: E402
import run_intervention as ri                           # noqa: E402

read = dev.read
OUT = HERE / "intervention_v1"


def binding(state, sid, assignee, hist):
    if not assignee:
        return {"bound": False, "reason": "no_assignee"}
    pub = handoffs.public_meeting_context(state, sid, hist)
    rec = handoffs.outbound_records(state, sid, assignee, None, meeting_context=pub)
    return {"bound": bool(rec.get("handoff")), "scope": rec.get("notification_scope"),
            "role": rec.get("recipient_role"), "has_prep": rec.get("has_prep_task")}


def main():
    cases = read(HERE / "corpus" / "public_inputs.json")
    wiki = ri.InterventionWiki()
    rows = {}
    for cid, row in cases.items():
        term = read(HERE / "wiki" / "terminals" / (cid + ".json"))
        if term["status"] != "ok":
            continue
        sid = row["story_id"]
        eng = StateEngine(HERE / "wiki" / "nodes" / term["leaf"])
        base = eng.snapshot()
        hist = eng.history()
        assignee = base["work"]["handoffs"][sid].get("current_assignee")
        b = binding(base, sid, assignee, hist)
        i = binding(wiki.states[cid], sid, assignee, hist)
        rows[cid] = {"story": row["story_id"], "assignee": assignee,
                     "baseline": b, "intervention": i,
                     "gained": bool(i["bound"] and not b["bound"])}
    base_n = sum(r["baseline"]["bound"] for r in rows.values())
    inter_n = sum(r["intervention"]["bound"] for r in rows.values())
    gained = [c for c, r in rows.items() if r["gained"]]
    blocked = [c for c, r in rows.items() if not r["intervention"]["bound"]]
    summary = {"write_ok_versions": len(rows),
               "baseline_assignee_binding": base_n,
               "intervention_assignee_binding": inter_n,
               "net_gained": len(gained), "gained_versions": gained,
               "still_blocked": blocked,
               "note": "Deterministic read-side view; no API. Binding gates the assignee "
                       "receiving full artifact+action (handoffs.outbound_records L180). "
                       "Non-assignee time_only scope is set by public_meeting_context from "
                       "history, independent of the permission field."}
    (OUT / "offline_binding.json").write_text(
        json.dumps({"summary": summary, "versions": rows}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1), flush=True)


if __name__ == "__main__":
    main()
