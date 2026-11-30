"""Measure how often option wording alone matches a verified memory view."""

import argparse
import json
import unicodedata
from fractions import Fraction
from pathlib import Path


def _bigrams(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return {a + b for a, b in zip(text, text[1:]) if a.isalnum() and b.isalnum()}


def _memory_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _memory_strings(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _memory_strings(item)


def rank(choices, memory):
    """Use IDs only to identify returned options, never as predictive features."""
    visible = set()
    for value in _memory_strings(memory):
        visible.update(_bigrams(value))
    coverage, ratios = {}, {}
    for label, option in choices.items():
        grams = _bigrams(option)
        covered = len(grams & visible)
        ratios[label] = Fraction(covered, len(grams)) if grams else Fraction(0)
        coverage[label] = {"matched": covered, "distinct": len(grams)}
    best = max(ratios.values())
    return [label for label, ratio in ratios.items() if ratio == best], coverage


def diagnose(inputs):
    outcomes = ("unique_correct", "unique_wrong", "tie_includes_gold", "tie_excludes_gold")
    counts, rows, seen = {}, [], set()
    for entry in inputs.values():
        unit = (entry["scenario_id"], entry["probe_id"], entry["condition"])
        if unit in seen:
            raise ValueError(f"Repeated probe and memory condition: {unit}")
        seen.add(unit)
        winners, coverage = rank(entry["choices"], entry["memory"])
        gold = entry["rubric"]["correct_choice"]
        if gold not in coverage:
            raise ValueError(f"Invalid gold choice: {unit}")
        if len(winners) == 1:
            outcome = "unique_correct" if gold in winners else "unique_wrong"
        else:
            outcome = "tie_includes_gold" if gold in winners else "tie_excludes_gold"
        arm = counts.setdefault(entry["condition"], dict.fromkeys(outcomes, 0))
        arm[outcome] += 1
        rows.append({
            "scenario_id": unit[0], "probe_id": unit[1], "condition": unit[2],
            "top_choices": winners, "coverage": coverage, "correct_choice": gold, "outcome": outcome,
        })
    return {
        "method": "distinct adjacent alphanumeric bigram coverage over visible string values; NFKC + casefold",
        "unique_probe_condition_inputs": len(rows), "by_condition": counts, "probes": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs_json", type=Path)
    parser.add_argument("--output", type=Path, help="Write result to a new file")
    args = parser.parse_args()
    report = diagnose(json.loads(args.inputs_json.read_text(encoding="utf-8")))
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        with args.output.open("x", encoding="utf-8") as output:
            output.write(payload + "\n")
    else:
        print(payload)


if __name__ == "__main__":
    main()
