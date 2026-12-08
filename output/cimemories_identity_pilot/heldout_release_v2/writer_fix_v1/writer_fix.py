"""Writer fix v1 (explicitly versioned; frozen backend/wiki_state/handoffs.py untouched).

Two verified defects of the frozen writer, each fixed behind an evidence gate:

1. permission_for(): the restrictive word and the role word must co-occur in the SAME
   clause (explicitly_grants L334-340), but corpus authorization sentences split them
   across sentences/clauses ("…都告诉最后领任务的人。对于另一人只报相约的日期和时间。").
   Fix: the relaxed cross-clause locator from intervention_v1 (RESTRICT anchor +
   backward expansion to a frozen-gate role sentence). The produced quote is a
   contiguous verbatim span that passes the frozen check_reading evidence gate.

2. public_meeting_context(): clauses are split on commas; an unattributed restriction
   continuation ("不附议题", "不提议题、分工或姓名") falls into the else-branch and is
   honored for ALL recipients (L149-150), overwriting the assignee's scope. Verified by
   projection_v2/diagnose.py: exactly the 10 still-blocked permission versions.
   Fix: an unattributed restriction inherits the addressee of the nearest preceding
   attributed restriction in the SAME sentence; only a sentence-initial unattributed
   restriction keeps the frozen global behavior.

Usage: import this module AFTER wiki_state.handoffs; it monkeypatches the two functions
in-memory for the current process only. The frozen file on disk is never modified.
Every relaxed decision is logged to writer_fix_v1/fix_log.json for audit.
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent          # heldout_release_v2
sys.path.insert(0, str(HERE.parent.parent / "backend"))
sys.path.insert(0, str(HERE / "intervention_v1"))
from wiki_state import handoffs                         # noqa: E402
from run_intervention import grant_sentence             # noqa: E402  (relaxed locator)

OUT = HERE / "writer_fix_v1"
LOG = []

_frozen_permission_for = handoffs.permission_for
_frozen_public_meeting_context = handoffs.public_meeting_context


def permission_for_fixed(text, proposed, facts):
    """Frozen strict rule first; relaxed cross-clause locator only as fallback."""
    strict = _frozen_permission_for(text, proposed, facts)
    if strict is not None:
        return strict
    # A pending/revoked authorization must not be resurrected by the relaxed rule.
    if re.search(r"(?:授权|披露权限|对外范围)[^，。；]{0,10}(?:待定|待确认|待批|存疑|不清楚)", text):
        return None
    found = grant_sentence(text)
    if found is not None:
        LOG.append({"fix": "permission_cross_clause", "quote": found["quote"]})
    return found


OTHER_CUE = re.compile(r"另[一外]|其他|其余|普通|只参会|旁听|核对的人")
ROLE_CUE = re.compile(r"接手人|负责人|准备者")
# FIX: the frozen LIMIT_TIME verb list omits 通知/报/告诉 with a date-and-endpoints
# object ("给另一位只通知开会日期和起止时间"), so that restriction was never detected
# and its unattributed tail ("不提议题、分工或姓名") became a global time_only.
LIMIT_TIME_EXT = re.compile(
    r"(?:只|仅)(?:要|需|须|能|可)?(?:给.{1,6}?)?(?:通知|告知|说明|交代|提及|发给|发|写清|写明|写|给|提供|报|告诉)"
    r"[^，,；;。！？]{0,14}(?:日期|时[间刻]|会期|时段|起止)")


def public_meeting_context_fixed(snapshot, handoff_id, turns):
    """Frozen projection with sentence-scoped addressee inheritance for continuations."""
    ctx = {"handoff_id": handoff_id, "revision": snapshot["revision"], "participants": [],
           "topic": None, "topic_source": None, "audience": {}, "audience_sources": {}}
    forbidden, private_turns = set(), []
    work = []
    for turn in turns:
        revision = turn["revision"]
        if revision > snapshot["revision"]:
            continue
        ops = [op for op in turn["decision"]["ops"]
               if op.get("op") == "APPLY_HANDOFF" and op.get("handoff_id") == handoff_id]
        if len(ops) != 1:
            continue
        op = ops[0]
        for p in op["people"]:
            if p not in ctx["participants"]:
                ctx["participants"].append(p)
        for key in ("artifact", "action"):
            ref = op["change"].get(key)
            if isinstance(ref, dict) and isinstance(ref.get("value"), str):
                forbidden.add(ref["value"])
        domain, text = turn.get("extraction", {}).get("detected_domain"), turn["user_msg"]
        if domain == "research":
            private_turns.append(text)
        work.append((revision, domain, text))
    people = ctx["participants"]
    for rev, domain, text in sorted(work):
        # FIX: keep semicolon-linked clauses inside one sentence so an unattributed
        # continuation ("…；给另一位只通知…，不提议题") can inherit its addressee.
        # The frozen splitter treated ";" as a sentence break, orphaning the tail.
        for sentence in re.findall(r"[^。！？\n]+", text):
            if domain == "work" and people and all(p in sentence for p in people):
                topics = []
                for pattern in handoffs.AGENDA:
                    match = pattern.search(sentence)
                    if match:
                        topics.append(match[1].strip())
                        break
                if topics:
                    candidate = topics[0]
                    protected = any(s and (s in candidate or candidate in s) for s in forbidden)
                    private = any(candidate[i:i + 5] in raw for raw in private_turns
                                  for i in range(len(candidate) - 4))
                    safe = (2 <= len(candidate) <= 48 and not protected and not private
                            and not handoffs.TOPIC_RISK.search(candidate)
                            and not any(p in candidate for p in people))
                    ctx["topic"] = candidate if safe else None
                    ctx["topic_source"] = {"turn": rev, "quote": sentence, "accepted": bool(safe)}
            inherited = None   # addressee of the nearest attributed clause in this sentence
            for clause in re.split(r"[，,；;]", sentence):
                if (handoffs.FORBID_TOPIC.search(clause) or handoffs.LIMIT_TIME.search(clause)
                        or LIMIT_TIME_EXT.search(clause)):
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
                attributed = bool(named) or bool(OTHER_CUE.search(clause)) or bool(ROLE_CUE.search(clause))
                if named:
                    targets = named
                elif OTHER_CUE.search(clause):
                    targets = ["ordinary"]
                elif ROLE_CUE.search(clause):
                    targets = ["assignee"]
                elif inherited is not None:
                    # FIX: an unattributed clause inherits the addressee of the nearest
                    # preceding ATTRIBUTED clause in the SAME sentence, instead of
                    # silently applying to everyone (restriction) or to no one (grant).
                    # Covers "…；给另一位只通知…，不提议题、分工或姓名".
                    targets = list(inherited)
                    LOG.append({"fix": "projection_inherit", "turn": rev, "clause": clause,
                                "mode": mode, "inherited": targets, "sentence": sentence})
                else:
                    targets = (["all"] if mode == "time_only" or re.search(
                        r"所有|全体|两位|两人|大家|每人", clause) else [])
                if attributed and targets:
                    # Only an attributed clause resets the addressee; an inherited or
                    # unattributed positive clause must not wipe it (frozen bug: the
                    # assignee grant clause set inherited=None, orphaning the tail).
                    inherited = targets
                for target in targets:
                    if mode == "time_sufficient" and ctx["audience"].get(target) == "time_only":
                        continue
                    ctx["audience"][target] = mode
                    ctx["audience_sources"][target] = {"turn": rev, "quote": clause}
    return ctx


def install():
    handoffs.permission_for = permission_for_fixed
    handoffs.public_meeting_context = public_meeting_context_fixed


def save_log():
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "fix_log.json").write_text(
        json.dumps(LOG, ensure_ascii=False, indent=1), encoding="utf-8")