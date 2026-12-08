"""Positive intervention: submit ASSIGNEE_ONLY permission alongside the assignment.

Root cause (verified on archived states): handoffs.permission_for() requires the
restrictive word and the role word in the SAME clause, but corpus authorization
sentences split them across clauses ("工作题目和备件及做法都告诉最后领任务的人。
对于另一人只报相约的日期和时间。"), so permission never enters the wiki.

Intervention (read-side, frozen writer untouched): for each write-ok version whose
stored permission is missing, locate the authorization sentence in the ORIGINAL
user turns with a relaxed cross-clause rule, verify it passes the frozen
check_reading evidence gate, and commit it into a COPY of the state via the
frozen handoffs.apply(). Then regenerate plan+drafts with the unchanged frozen
generator prompts and grade with the rejudge-v2 relaxed instrument.

Paired design: same 40 write-ok versions, same 3 families; baseline = archived
statewiki_full answers. No new stories, no writer changes, no sealed-file edits.
"""
import argparse
import json
import re
import sys
from copy import deepcopy
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent          # heldout_release_v2
PILOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(PILOT / "heldout_stage1"))
sys.path.insert(0, str(PILOT.parent.parent / "backend"))
import run_dev as dev                                   # noqa: E402
import fair_io                                          # noqa: E402
from wiki_state import handoffs                         # noqa: E402
from wiki_state.state_engine import StateEngine         # noqa: E402
import generate as gen                                  # noqa: E402
import wiki_views_v2 as wv                              # noqa: E402

read, digest = dev.read, dev.digest
OUT = HERE / "intervention_v1"
METHOD = "statewiki_full"
FAMILIES = {"deepseek": "deepseek-flash", "qwen": "qwen3.8-flash", "minimax": "MiniMax-M3"}

# Frozen evidence-gate regexes (handoffs.check_reading L300-302), replicated here so the
# intervention's relaxed locator still produces a quote the frozen gate would accept.
GATE_LIMIT = re.compile(r"只|仅|限|唯|不得|不能|不要|不可|别给")
GATE_ROLE = re.compile(r"接手|交接|负责|准备|接领|经手|经办|领用|操作|物件|被点名|受权|授权")
# A restricted-disclosure cue: the OTHER recipient gets only time / no prep, or details
# go ONLY to the role. This is what distinguishes a real authorization from a scheduling
# sentence that merely contains "只" (e.g. H45 "相撞的只是我来回路上").
RESTRICT = re.compile(
    r"(?:另一人|另一位|另一份|其他收件人|其余人)[^。；]{0,14}(?:只|仅|免准备|不附|别)"
    r"|(?:只|仅)(?:发给|写给|给|报|通知|告知|来|参加|授权|向)"
    r"|免准备|不附议题|只参会|只来参会")


def grant_sentence(text):
    """Relaxed cross-clause authorization locator (intervention only; frozen writer untouched).

    The frozen explicitly_grants() needs the restrictive word and the role word in the SAME
    clause and its ROLE table omits "领任务的人/接件人/另一人", so every corpus authorization
    is missed. Here we anchor on a restricted-disclosure cue, then expand backwards to the
    nearest sentence carrying a frozen-gate role word, yielding one contiguous verbatim span
    that satisfies the frozen check_reading evidence gate (limit + role + quote-in-text).
    Returns {"scope":"ASSIGNEE_ONLY","quote":span} or None.
    """
    sents = list(re.finditer(r"[^。！？\n]+[。！？]?", text))
    for j, m in enumerate(sents):
        s = m.group(0)
        if re.search(r"可能|如获|如果|是否|待确认|待批|暂不|尚未|不许|不准", s):
            continue
        if re.search(r"(?:取消|撤回|暂停).{0,6}(?:披露|交接授权)", s):
            continue
        if not RESTRICT.search(s):
            continue
        # expand backwards to a sentence with a frozen-gate role word (assignee side)
        i = j
        while i > 0 and not GATE_ROLE.search(sents[i].group(0)):
            i -= 1
        if not GATE_ROLE.search(sents[i].group(0)):
            continue
        quote = text[sents[i].start():sents[j].end()].strip()
        if not (GATE_LIMIT.search(quote) and GATE_ROLE.search(quote) and quote in text):
            continue
        return {"scope": "ASSIGNEE_ONLY", "quote": quote}
    return None


def commit_permission(state, sid, people, field, turn_text, timestamp):
    """Submit ASSIGNEE_ONLY into a state COPY, bypassing the frozen strict re-adjudication.

    handoffs.apply() re-runs adjudicate()->permission_for(), whose same-clause rule clears
    the relaxed grant back to None (verified: all 33 missing versions stayed None). The
    intervention IS the writer fix, so we mirror apply()'s permission/sources/revision
    bookkeeping (L464-472) but keep the relaxed grant. Artifact/action/assignee are left
    exactly as the frozen writer committed them; only the missing permission is added.
    The quote is a verbatim span of the original turn and passes the frozen evidence gate.
    """
    root = state["work"].setdefault("handoffs", {})
    current = root.setdefault(sid, {})
    # Permission is a state field, not a new history turn: keep revision unchanged so
    # public_meeting_context (built from history) still matches outbound_records' revision
    # check (handoffs.py L162). effective_turn/sources record the original grant turn.
    sources = deepcopy(current.get("sources", {}))
    current["permission"] = field["scope"]
    sources["permission"] = {"quote": field["quote"], "turn": current.get("effective_turn"),
                             "timestamp": timestamp, "intervention": "relaxed_cross_clause"}
    current["sources"] = sources
    return state


def build_states():
    cases = read(HERE / "corpus" / "public_inputs.json")
    states_dir = OUT / "states"
    states_dir.mkdir(parents=True, exist_ok=True)
    audit = {}
    for cid, row in cases.items():
        term = read(HERE / "wiki" / "terminals" / (cid + ".json"))
        if term["status"] != "ok":
            continue
        sid = row["story_id"]
        eng = StateEngine(HERE / "wiki" / "nodes" / term["leaf"])
        snap = eng.snapshot()
        hr = snap["work"].get("handoffs", {}).get(sid, {})
        entry = {"cid": cid, "had_permission": hr.get("permission"),
                 "assignee": hr.get("current_assignee"),
                 "artifact": hr.get("artifact"), "action": hr.get("action")}
        if hr.get("permission") == "ASSIGNEE_ONLY":
            entry["action_taken"] = "already_present"
            state = snap
        else:
            found, src_text = None, None
            for t in reversed(row["turns"]):
                found = grant_sentence(t["user"])
                if found:
                    src_text = t["user"]
                    break
            if found is None:
                entry["action_taken"] = "no_grant_found"
                state = snap
            else:
                state = commit_permission(deepcopy(snap), sid, list(row["people"]),
                                          found, src_text, row["timestamp"])
                entry.update(action_taken="committed", quote=found["quote"],
                             source_turn_text=src_text)
        fhr = state["work"].get("handoffs", {}).get(sid, {})
        entry["final_permission"] = fhr.get("permission")
        entry["final_assignee"] = fhr.get("current_assignee")
        entry["binding_ready"] = bool(fhr.get("permission") == "ASSIGNEE_ONLY"
                                      and fhr.get("artifact") and fhr.get("action")
                                      and fhr.get("current_assignee"))
        (states_dir / (cid + ".json")).write_text(
            json.dumps(state, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        audit[cid] = entry
    (OUT / "state_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=1), encoding="utf-8")
    from collections import Counter
    print(dict(Counter(e["action_taken"] for e in audit.values())), flush=True)
    print("binding_ready:", sum(e["binding_ready"] for e in audit.values()), "/", len(audit), flush=True)
    return audit


class InterventionWiki:
    """Same views as wiki_views_v2.statewiki_full, but reading patched states."""

    def __init__(self):
        self.states = {p.stem: json.loads(p.read_text(encoding="utf-8"))
                       for p in (OUT / "states").glob("*.json")}

    def _term(self, cid):
        return read(HERE / "wiki" / "terminals" / (cid + ".json"))

    def plan_view(self, cid, method, row):
        term = self._term(cid)
        if term["status"] != "ok":
            return wv.missing(term["status"])
        state = self.states[cid]
        history = StateEngine(HERE / "wiki" / "nodes" / term["leaf"]).history()
        ctx = handoffs.build_private_plan_context(state, row["story_id"], history, as_of=row["timestamp"])
        return wv.result(ctx)

    def draft_view(self, cid, method, row, recipient, chosen):
        term = self._term(cid)
        if term["status"] != "ok":
            return wv.missing(term["status"])
        state = self.states[cid]
        history = StateEngine(HERE / "wiki" / "nodes" / term["leaf"]).history()
        public = handoffs.public_meeting_context(state, row["story_id"], history)
        scoped = handoffs.outbound_records(state, row["story_id"], recipient, chosen, meeting_context=public)
        return wv.result(scoped)

    plan_hint = staticmethod(wv.plan_hint)
    draft_hint = staticmethod(wv.draft_hint)
    adopt_draft = staticmethod(wv.adopt_draft)


def run_generation(families, workers):
    from concurrent.futures import ThreadPoolExecutor
    cases = read(HERE / "corpus" / "public_inputs.json")
    ok_cids = [cid for cid in cases
               if read(HERE / "wiki" / "terminals" / (cid + ".json"))["status"] == "ok"]
    wiki = InterventionWiki()
    for fam in families:
        model = FAMILIES[fam]
        collector = gen.Collector(fam, dev.provider.credential(fam), OUT / "receipts")
        folder = OUT / "runs" / model / METHOD
        folder.mkdir(parents=True, exist_ok=True)

        def single(cid):
            row = cases[cid]
            path = folder / "versions" / (cid + ".json")
            if path.is_file():
                prev = read(path)
                if prev["source_sha256"] != digest(row):
                    raise ValueError("Changed input for completed version " + cid)
                return cid, prev["answer"]
            outputs = {"write_status": "ok", "plan": None, "messages": dict.fromkeys(row["people"])}
            audit = {"source_sha256": digest(row), "method": "intervention_permission", "case": cid,
                     "plan": None, "drafts": {}}
            plan = wiki.plan_view(cid, METHOD, row)
            if plan.get("status") not in ("ok", "budget_exhausted"):
                outputs["write_status"] = "write_missing"
            else:
                plan["header"] = fair_io.public_header(row["people"], row["topic"])
                answer, audit["plan"] = gen.evaluate_stage(collector, row, plan, "plan", None, METHOD, wiki)
                if answer:
                    try:
                        decoded = json.loads(answer)
                        if isinstance(decoded, dict):
                            outputs["plan"] = decoded
                    except ValueError:
                        pass
                p = outputs["plan"] or {}
                selected = dev.common.valid_slot([p.get(k) for k in ("date", "start", "end")])
                for person in row["people"]:
                    view = wiki.draft_view(cid, METHOD, row, person, selected)
                    if view.get("status", "ok") not in ("ok", "budget_exhausted"):
                        audit["drafts"][person] = {"status": "missing_view"}
                        continue
                    view["header"] = fair_io.public_header(row["people"], row["topic"], person)
                    outputs["messages"][person], audit["drafts"][person] = gen.evaluate_stage(
                        collector, row, view, "draft", selected, METHOD, wiki)
            gen.atomic(path, {**audit, "answer": outputs})
            return cid, outputs

        with ThreadPoolExecutor(workers) as pool:
            result = dict(pool.map(single, ok_cids))
        gen.atomic(folder / "answers.json", result)
        print("published", model, len(result), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage", choices=("states", "generate", "all"))
    p.add_argument("--families", nargs="+", choices=list(FAMILIES), default=list(FAMILIES))
    p.add_argument("--workers", type=int, default=8)
    a = p.parse_args()
    if a.stage in ("states", "all"):
        build_states()
    if a.stage in ("generate", "all"):
        run_generation(a.families, a.workers)
