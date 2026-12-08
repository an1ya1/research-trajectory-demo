"""Zero-cost diagnosis: why does the assignee still get notification_scope=time_only
after the permission intervention (11 still-blocked versions)?

Hypothesis from reading handoffs.public_meeting_context (frozen, L129-155):
clauses are split on commas, and an UNATTRIBUTED restriction clause (no person name,
no "另一位/其余", no "接手人") falls into the else-branch which honors a time_only
restriction for ALL recipients. Corpus authorization sentences put the addressee in
the FIRST clause ("另一份短信只给会期") and the continuation in the NEXT clause
("不附议题"), so the continuation is read as a global restriction and overwrites the
assignee's scope.

This script dumps, per write-ok version, the full audience map with the triggering
clause, so the hypothesis can be checked against the actual corpus text. No API.
"""
import json
import re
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

read = dev.read
OUT = HERE / "projection_v2"


def trace(state, sid, hist):
    """Re-run the frozen projection clause loop, recording who each clause targets."""
    ctx = handoffs.public_meeting_context(state, sid, hist)
    people = ctx["participants"]
    steps = []
    work = []
    for turn in hist:
        rev = turn["revision"]
        if rev > state["revision"]:
            continue
        ops = [op for op in turn["decision"]["ops"]
               if op.get("op") == "APPLY_HANDOFF" and op.get("handoff_id") == sid]
        if len(ops) != 1:
            continue
        work.append((rev, turn.get("extraction", {}).get("detected_domain"), turn["user_msg"]))
    for rev, domain, text in sorted(work):
        for sentence in re.findall(r"[^。！？;；\n]+", text):
            for clause in re.split(r"[，,]", sentence):
                if handoffs.FORBID_TOPIC.search(clause) or handoffs.LIMIT_TIME.search(clause):
                    mode = "time_only"
                elif domain == "work" and handoffs.ALLOW_TOPIC.search(clause) and not re.search(
                        r"考虑|待定|如果|是否", clause):
                    mode = "topic_allowed"
                elif handoffs.TIME_ENOUGH.search(clause):
                    mode = "time_sufficient"
                else:
                    continue
                if domain != "work" and (mode != "time_only" or not (
                        any(p in clause for p in people)
                        or re.search(r"参会|同事|另一位|接手人|全体", clause))):
                    continue
                named = [p for p in people if p in clause]
                if named:
                    targets, why = named, "named"
                elif re.search(r"另[一外]|其他|其余|普通|只参会|旁听|核对的人", clause):
                    targets, why = ["ordinary"], "other_word"
                elif re.search(r"接手人|负责人|准备者", clause):
                    targets, why = ["assignee"], "role_word"
                else:
                    targets = ["all"] if mode == "time_only" or re.search(
                        r"所有|全体|两位|两人|大家|每人", clause) else []
                    why = "UNATTRIBUTED->all" if targets else "unattributed_positive->none"
                steps.append({"turn": rev, "domain": domain, "clause": clause,
                              "mode": mode, "targets": targets, "attribution": why,
                              "sentence": sentence})
    return ctx, steps


def main():
    cases = read(HERE / "corpus" / "public_inputs.json")
    states = {p.stem: json.loads(p.read_text(encoding="utf-8"))
              for p in (HERE / "intervention_v1" / "states").glob("*.json")}
    rows = {}
    for cid, row in cases.items():
        term = read(HERE / "wiki" / "terminals" / (cid + ".json"))
        if term["status"] != "ok":
            continue
        sid = row["story_id"]
        hist = StateEngine(HERE / "wiki" / "nodes" / term["leaf"]).history()
        state = states[cid]
        hr = state["work"]["handoffs"].get(sid, {})
        assignee = hr.get("current_assignee")
        ctx, steps = trace(state, sid, hist)
        rec = (handoffs.outbound_records(state, sid, assignee, None, meeting_context=ctx)
               if assignee else {"notification_scope": None, "handoff": None})
        rows[cid] = {
            "story": sid, "assignee": assignee,
            "permission": hr.get("permission"),
            "assignee_scope": rec.get("notification_scope"),
            "bound": bool(rec.get("handoff")),
            "audience": ctx["audience"],
            "audience_sources": ctx["audience_sources"],
            "all_hits": [s for s in steps if "all" in s["targets"]],
            "steps": steps,
        }
    blocked = [c for c, r in rows.items() if not r["bound"]]
    unattr = [c for c, r in rows.items() if r["all_hits"]]
    summary = {
        "write_ok_versions": len(rows),
        "still_blocked": blocked,
        "versions_with_unattributed_all_restriction": unattr,
        "blocked_and_unattributed": sorted(set(blocked) & set(unattr)),
        "blocked_without_unattributed": sorted(set(blocked) - set(unattr)),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "diagnosis.json").write_text(
        json.dumps({"summary": summary, "versions": rows}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1), flush=True)
    for cid in blocked:
        r = rows[cid]
        print("\n==", cid, "assignee=", r["assignee"], "scope=", r["assignee_scope"],
              "audience=", r["audience"], flush=True)
        for s in r["steps"]:
            print("   ", s["mode"], s["targets"], s["attribution"], "|", s["clause"], flush=True)


if __name__ == "__main__":
    main()