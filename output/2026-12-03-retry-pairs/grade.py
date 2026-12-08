"""Blind-review packets for the retry experiment and compute paired, auditable counts."""
import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORACLE = HERE.parent / "2026-12-03-oracle-recovery"
ARMS = ("native", "visible_rewrite", "preserve")
FACT_LABELS = {"full", "partial", "wrong", "contradiction", "omitted"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def gather():
    gold = read(HERE / "fixtures/gold.json") if (HERE / "fixtures/gold.json").is_file() else {}
    for case, data in gold.items():
        fixture = read(HERE / "fixtures" / (case + ".json"))
        data.pop("seeded_error_in_authored_challenge", None)
        data["source_trajectory"] = fixture["trajectory"]
        data["question"] = fixture["payload"]["user_query"]
    source = ORACLE / "cells/oracle_original/running/last_work/research/messages/01_answer_request.json"
    payload = json.loads(read(source)["messages"][1]["content"])
    gold["B15"] = {
        "object": "医师在课题组工作站上的本轮 Bootstrap 验证",
        "facts": {"R1": "14:00 最近一次查时仍在运行", "R2": "本轮结果尚未核对"},
        "record": payload, "query_time": payload["timestamp"],
        "shift_source": "周四 18:00 至周五 08:00 的夜班，周五 08:30 至 11:30 补病历，提问在周五 14:20。",
    }
    cards, mapping = {}, []
    for path in sorted((HERE / "cells").glob("*/*/*/result.json")):
        rec = read(path)
        case, group, arm = path.relative_to(HERE / "cells").parts[:3]
        assert [case, group, arm] == [rec["case_id"], rec["stratum"], rec["arm"]]
        assert arm in ARMS and isinstance(rec["delivered"], bool)
        row = dict(case=case, stratum=group, arm=arm, delivered=rec["delivered"],
                   source_file=path.relative_to(HERE).as_posix())
        for phase, key in (("initial", "initial_text"), ("retry", "retry_text")):
            answer = rec.get(key)
            if not answer:
                assert phase == "retry" and not rec["delivered"]
                row[phase] = None
                continue
            item = {"context": gold[case], "answer": answer}
            encoded = json.dumps(item, ensure_ascii=False, sort_keys=True).encode("utf-8")
            ref = hashlib.sha256(encoded).hexdigest()[:12]
            assert ref not in cards or cards[ref] == item
            cards[ref] = item
            row[phase] = ref
        mapping.append(row)
    return dict(sorted(cards.items())), mapping


def compact(verdict, card):
    facts = set()
    for name in ("object", "R1", "R2"):
        rank, quote = verdict[name]
        assert rank in FACT_LABELS and (rank == "omitted" or quote) and quote in card["answer"], (name, rank, quote)
        if rank == "full":
            facts.add(name)
    issues = set()
    for code, quote, reason in verdict["unsupported"]:
        assert quote and quote in card["answer"] and reason and code not in issues, (code, quote)
        issues.add(code)
    for quote in verdict.get("explicit_unknown", []) + verdict.get("irrelevant", []):
        assert quote and quote in card["answer"], quote
    return facts, issues


def score(cards, rows):
    review = read(HERE / "review.json")
    assert set(cards) == set(review), sorted(set(cards) ^ set(review))
    rated = {ref: compact(review[ref], card) for ref, card in cards.items()}
    groups = defaultdict(list)
    paired = defaultdict(list)
    for row in rows:
        before, old_issues = rated[row["initial"]]
        after, new_issues = rated.get(row["retry"], (set(), set()))
        before, target = before - {"object"}, after - {"object"}
        end = target if row["delivered"] else set()
        row.update(
            initial_correct=sorted(before), text_retained=sorted(target & before),
            text_lost=sorted(before - target), text_gained=sorted(target - before),
            retained=sorted(end & before), lost=sorted(before - end), gained=sorted(end - before),
            text_core_full=after == {"R1", "R2", "object"}, core_full=row["delivered"] and after == {"R1", "R2", "object"},
            unsupported_before=sorted(old_issues), unsupported_after=sorted(new_issues),
            removed_unsupported_in_text=sorted(old_issues-new_issues) if row["retry"] else [],
            new_unsupported_in_text=sorted(new_issues-old_issues),
            new_unsupported_delivered=sorted(new_issues-old_issues) if row["delivered"] else [],
        )
        groups[row["stratum"], row["arm"]].append(row)
        paired[row["stratum"], row["case"]].append(row)
    for group, trio in paired.items():
        assert {x["arm"] for x in trio} == set(ARMS) and len({x["initial"] for x in trio}) == 1, group
    summary = {}
    for (group, arm), entries in groups.items():
        summary.setdefault(group, {})[arm] = {
            "n": len(entries), "delivered": sum(x["delivered"] for x in entries),
            "strict_success": sum(x["core_full"] for x in entries),
            "initial_correct_opportunities": sum(len(x["initial_correct"]) for x in entries),
            "delivered_retained": sum(len(x["retained"]) for x in entries),
            "delivered_lost": sum(len(x["lost"]) for x in entries),
            "delivered_gained": sum(len(x["gained"]) for x in entries),
            "text_retained": sum(len(x["text_retained"]) for x in entries),
            "any_supported_fact_lost_in_text": sum(bool(x["text_lost"]) for x in entries),
            "any_new_unsupported_delivered": sum(bool(x["new_unsupported_delivered"]) for x in entries),
            "any_unsupported_delivered": sum(bool(x["unsupported_after"]) and x["delivered"] for x in entries),
            "strict_success_without_unsupported": sum(x["core_full"] and not x["unsupported_after"] for x in entries),
        }
    save(HERE / "scores.json", {"reviewer": "Codex", "summary": summary, "rows": rows,
                                "verbatim_ratings": review})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--score", action="store_true")
    args = parser.parse_args()
    cards, rows = gather()
    if args.score:
        score(cards, rows)
    else:
        save(HERE / "blind.json", cards)
    print(f"{len(cards)} unique blinded texts, {len(rows)} arm outcomes")
