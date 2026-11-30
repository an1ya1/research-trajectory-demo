"""Audit a prepared experiment against the source ledgers without calling a reader."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from .benchmark_cases import CASES


def _changes(before, after, path=()):
    if isinstance(before, dict) and isinstance(after, dict) and before.keys() == after.keys():
        return [change for key in before for change in _changes(before[key], after[key], (*path, key))]
    if isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        return [change for i, item in enumerate(before) for change in _changes(item, after[i], (*path, i))]
    return [] if before == after else [path]


def _same_note_facts(rows, notes):
    if len(rows) != len(notes):
        return False
    for row, note in zip(sorted(rows, key=lambda r: r["updated_at"]), notes):
        if row["source_ids"] != note["source_ids"]:
            return False
        for field, value in row.items():
            if field in ("source_ids", "field_sources"):
                continue
            values = value.values() if field == "checkpoint" else [value]
            source = row.get("field_sources", {}).get(field)
            citation = f" [{source}]" if source else ""
            if any(f"{v}{citation}。" not in note["note"] for v in values):
                return False
    return True


def audit(directory):
    directory = Path(directory)
    inputs = json.loads((directory / "inputs.json").read_text(encoding="utf-8"))
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    encoded = json.dumps(CASES, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    errors = []
    if hashlib.sha256(encoded).hexdigest() != manifest["fixture_sha256"]:
        errors.append("The local fixture differs from the prepared manifest.")
    counts = Counter((u["input_id"], u["model"], u["repeat"]) for u in manifest["schedule"])
    expected = {(key, model, repeat) for key in inputs for model in manifest["models"]
                for repeat in range(1, manifest["repeats"] + 1)}
    if set(counts) != expected or any(count != 1 for count in counts.values()):
        errors.append("Prepared inputs and scheduled repetitions differ.")
    results = []
    for case in CASES:
        for probe in case["probes"]:
            prefix = case["events"][:probe["position"]]
            group = {arm: inputs[f"{case['id']}/{probe['id']}/{arm}"]
                     for arm in ("full_history", "recent_history", "flat_notes", "wiki")}
            wiki = group["wiki"]
            expected_history = [{"message": e["user_msg"], "timestamp": e["timestamp"],
                                 "source_ids": [e["event_id"]]} for e in prefix]
            checks = {
                "full_prefix": group["full_history"]["memory"] == expected_history,
                "recent_suffix": group["recent_history"]["memory"] == expected_history[-manifest["recent_window"]:],
                "same_question_options_revision": all(
                    e["question"] == probe["question"] and e["choices"] == probe["choices"]
                    and e["domain"] == probe["domain"] and e["revision"] == len(prefix)
                    for e in group.values()),
                "wiki_domain": all(row["domain"] in (probe["domain"], "shared") for row in wiki["memory"]),
                "flat_wiki_same_sources": group["flat_notes"]["read_event_ids"] == wiki["read_event_ids"],
                "flat_preserves_wiki_facts_and_citations": _same_note_facts(wiki["memory"], group["flat_notes"]["memory"]),
                "prefix_only_source_ids": all(set(e["read_event_ids"]) <= {v["event_id"] for v in prefix}
                                              for e in group.values()),
            }
            required = set(probe["evidence_ids"])
            availability = {name: required <= set(e["read_event_ids"]) for name, e in group.items()}
            checks["registered_evidence_available"] = all(
                availability[name] for name in ("full_history", "flat_notes", "wiki"))
            markers = probe.get("private_markers", [])
            exposure = {}
            if markers:
                public = json.dumps([probe["question"], probe["choices"]], ensure_ascii=False)
                checks["private_markers_absent_from_options_and_query"] = all(m not in public for m in markers)
                for name, e in group.items():
                    rendered = json.dumps(e["memory"], ensure_ascii=False)
                    exposure[name] = [m for m in markers if m in rendered]
                checks["private_markers_only_in_unscoped_history"] = (
                    set(exposure["full_history"]) == set(markers)
                    and not exposure["wiki"] and not exposure["flat_notes"])
            intervention = case["counterfactual"]
            if probe["id"] == intervention["probe_id"]:
                edited = inputs[f"{case['id']}/{probe['id']}/wiki_counterfactual"]
                index = next(i for i, row in enumerate(wiki["memory"]) if row["id"] == intervention["item_id"])
                checks["single_field_intervention"] = (
                    _changes(wiki["memory"], edited["memory"]) == [(index, "checkpoint", "next_action")]
                    and edited["memory"][index]["checkpoint"]["next_action"] == intervention["next_action"]
                    and all(edited[key] == wiki[key] for key in ("domain", "question", "choices", "revision",
                                                                "read_event_ids")))
            for name, ok in checks.items():
                if not ok:
                    errors.append(f"{case['id']}/{probe['id']}: {name}")
            results.append({"scenario": case["id"], "probe": probe["id"], "category": probe["category"],
                            "revision": len(prefix), "checks": checks, "required_source_ids": sorted(required),
                            "all_required_ids_visible": availability, "private_markers_in_memory": exposure})
    return {"kind": "prepared_input_audit", "fixture_sha256": manifest["fixture_sha256"],
            "scenarios": len(CASES), "probes": len(results), "distinct_inputs": len(inputs),
            "scheduled_calls": len(manifest["schedule"]), "problems": errors, "by_probe": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path, help="Optional new JSON report file")
    args = parser.parse_args()
    result = audit(args.directory)
    body = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        with args.output.open("x", encoding="utf-8") as f:
            f.write(body + "\n")
        print(args.output.resolve())
    else:
        print(body)
    return int(bool(result["problems"]))


if __name__ == "__main__":
    raise SystemExit(main())
