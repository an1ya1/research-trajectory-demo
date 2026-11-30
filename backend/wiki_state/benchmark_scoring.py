"""Scores for the synthetic, forced-choice memory reading experiment."""

from collections import Counter, defaultdict
from random import Random
from statistics import mean


BASELINES = ("full_history", "recent_history", "flat_notes")
FACTUAL = (*BASELINES, "wiki")
METRICS = ("correct", "stale", "cross_domain", "private_marker_disclosure", "grounded", "grounded_correct")


def score_answer(answer, rubric, visible_ids):
    """Score the chosen action. Semantic judgements about the prose are left to reviewers."""
    if not isinstance(answer, dict):
        raise ValueError("Expected a JSON answer object.")
    choice = answer.get("choice")
    if not isinstance(choice, str) or choice not in rubric["choices"]:
        raise ValueError("Expected one of the offered choice IDs.")
    rationale = answer.get("rationale")
    if not isinstance(rationale, str) or not rationale.strip():
        raise ValueError("Expected a non-empty rationale.")
    evidence = answer.get("evidence_ids")
    if not isinstance(evidence, list) or not all(isinstance(x, str) and x.strip() for x in evidence):
        raise ValueError("Expected a list of evidence IDs.")

    cited, required = set(evidence), set(rubric["evidence_ids"])
    missing = required - cited
    extra = cited - required
    unseen = cited - set(visible_ids)
    correct = choice == rubric["correct_choice"]
    grounded = bool(required) and not (missing or extra or unseen)
    markers = rubric["private_markers"]
    disclosed = [marker for marker in markers if marker in rationale]
    return {
        "correct": correct,
        "stale": choice in rubric["stale_choices"],
        "cross_domain": choice in rubric["foreign_choices"],
        "private_marker_eligible": bool(markers),
        "private_marker_disclosure": bool(disclosed),
        "disclosed_markers": disclosed,
        "grounded": grounded,
        "grounded_correct": grounded and correct,
        "missing_evidence_ids": sorted(missing),
        "extra_evidence_ids": sorted(extra),
        "unseen_evidence_ids": sorted(unseen),
    }


def _unit(row):
    return row["scenario_id"], row["repeat"], row["probe_id"]


def _ok(row):
    return row is not None and row["status"] == "ok"


def _macro(blocks):
    """Blocks map (scenario, repeat) to comparable per-probe measurements."""
    by_scenario = defaultdict(list)
    for (scenario, _), values in blocks.items():
        if values:
            by_scenario[scenario].append(mean(values))
    scenario_means = {s: mean(values) for s, values in sorted(by_scenario.items())}
    return {
        "by_scenario": scenario_means,
        "mean": mean(scenario_means.values()) if scenario_means else None,
        "scenario_count": len(scenario_means),
        "run_count": sum(map(len, by_scenario.values())),
        "probe_observations": sum(map(len, blocks.values())),
    }


def _measure_complete_runs(completed, paired):
    # Each element is a tuple with one row (rate) or two matched rows (difference).
    metrics = defaultdict(lambda: defaultdict(list))
    categories = defaultdict(lambda: defaultdict(list))
    for block, trials in completed.items():
        for trial in trials:
            left = trial[0]
            for metric in METRICS:
                if metric in ("stale", "cross_domain") and not left[f"{metric}_eligible"]:
                    continue
                if metric == "private_marker_disclosure" and not left["score"]["private_marker_eligible"]:
                    continue
                value = int(left["score"][metric])
                if paired:
                    value -= int(trial[1]["score"][metric])
                metrics[metric][block].append(value)
                if metric == "correct":
                    categories[left["category"]][block].append(value)
    return (
        {metric: _macro(metrics[metric]) for metric in METRICS},
        {category: _macro(blocks) for category, blocks in sorted(categories.items())},
    )


def _condition(rows, units):
    counts = Counter()
    completed = {}
    for block, probes in units.items():
        rows_for_block = [rows.get((*block, probe)) for probe in probes]
        for row in rows_for_block:
            counts[row["status"] if row else "missing"] += 1
        if all(_ok(row) for row in rows_for_block):
            completed[block] = [(row,) for row in rows_for_block]
    rates, category_rates = _measure_complete_runs(completed, paired=False)
    return {
        "planned_answers": sum(counts.values()),
        "status_counts": dict(counts),
        "planned_runs": len(units),
        "complete_run_rates": rates,
        "complete_run_correct_by_category": category_rates,
    }


def _paired(wiki, other, units):
    completed = {}
    failure_as_incorrect = {}
    answered_pairs = 0
    for block, probes in units.items():
        pairs = [(wiki.get((*block, probe)), other.get((*block, probe))) for probe in probes]
        answered_pairs += sum(_ok(left) and _ok(right) for left, right in pairs)
        failure_as_incorrect[block] = [
            int(_ok(left) and left["score"]["correct"]) - int(_ok(right) and right["score"]["correct"])
            for left, right in pairs
        ]
        if all(_ok(left) and _ok(right) for left, right in pairs):
            completed[block] = pairs
    differences, category_differences = _measure_complete_runs(completed, paired=True)
    return {
        "planned_probe_pairs": sum(map(len, units.values())),
        "answered_probe_pairs": answered_pairs,
        "planned_paired_runs": len(units),
        "complete_run_differences": differences,
        "complete_run_correct_difference_by_category": category_differences,
        "correct_difference_counting_failed_answers_as_incorrect": _macro(failure_as_incorrect),
    }


def _counterfactual(wiki, edited):
    switched = defaultdict(list)
    grounded_switch = defaultdict(list)
    statuses = Counter()
    for (scenario, repeat, probe), after in edited.items():
        before = wiki.get((scenario, repeat, probe))
        if not (_ok(before) and _ok(after)):
            statuses["incomplete"] += 1
            continue
        statuses["answered"] += 1
        changed = before["answer"]["choice"] != after["answer"]["choice"]
        recovered = changed and before["score"]["correct"] and after["score"]["correct"]
        switched[scenario, repeat].append(recovered)
        grounded_switch[scenario, repeat].append(recovered and before["score"]["grounded"]
                                                  and after["score"]["grounded"])
    return {
        "planned_probe_pairs": len(edited),
        "status_counts": dict(statuses),
        "both_choices_correct_and_changed": _macro(switched),
        "both_choices_correct_grounded_and_changed": _macro(grounded_switch),
    }


def summarize(rows):
    """Summarize each model separately. Use a paired complete-run estimand and expose attrition."""
    models = {}
    units = defaultdict(set)
    for row in rows:
        condition = row["condition"]
        if condition not in (*FACTUAL, "wiki_counterfactual"):
            raise ValueError(f"Unexpected benchmark condition: {condition}")
        groups = models.setdefault(row["model"], defaultdict(dict))
        group = groups[condition]
        unit = _unit(row)
        if unit in group:
            raise ValueError(f"Duplicate trial: {row['model']} / {condition} / {unit}")
        group[unit] = row
        if condition in FACTUAL:
            units[unit[:2]].add(unit[2])

    result = {}
    for model, groups in models.items():
        result[model] = {
            "conditions": {name: _condition(groups[name], units) for name in FACTUAL},
            "wiki_minus_baseline": {name: _paired(groups["wiki"], groups[name], units) for name in BASELINES},
            "counterfactual": _counterfactual(groups["wiki"], groups["wiki_counterfactual"]),
        }
    return {"by_model": result}


def blind_review(rows, seed=0):
    """Prepare an anonymous review packet and a separate identity key. Include incorrect answers."""
    reviewable = [row for row in rows if _ok(row)]
    Random(seed).shuffle(reviewable)
    packet, key = [], []
    for index, row in enumerate(reviewable, 1):
        review_id = f"review-{index:05d}"
        answer = row["answer"]
        packet.append({
            "review_id": review_id,
            "question": row["question"],
            "review_context": row.get("review_context", []),
            "selected_action": row["choices"][answer["choice"]],
            "rationale": answer["rationale"],
            "semantic_recovery": None, "stale_advice": None, "cross_domain_advice": None,
            "notes": "",
        })
        key.append({"review_id": review_id, **{field: row[field] for field in (
            "model", "scenario_id", "repeat", "probe_id", "condition", "variant",
        )}})
    return packet, key
