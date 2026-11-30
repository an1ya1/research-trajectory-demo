from backend.wiki_state.lexical_control import diagnose, rank


def test_rank_never_bridges_disjoint_values_or_punctuation_and_ignores_labels():
    winners, scores = rank({"abcd": "ab", "c": "ＣＤ"}, [{"ab": "a"}, {"other": ["b", "c D", "cd"]}])
    assert winners == ["c"]
    assert scores["abcd"] == {"matched": 0, "distinct": 1}
    assert scores["c"] == {"matched": 1, "distinct": 1}
    assert rank({"a": "甲乙甲乙", "b": "乙丙甲丁"}, ["甲乙甲"])[1]["a"] == {"matched": 2, "distinct": 2}


def test_diagnose_keeps_ties_and_uses_gold_only_after_ranking():
    entries = {}
    for i, (memory, gold, outcome) in enumerate([
        (["甲乙"], "b", "unique_wrong"), (["甲乙"], "a", "unique_correct"),
        ([], "b", "tie_includes_gold"), (["甲乙丙"], "c", "tie_excludes_gold"),
    ]):
        entries[str(i)] = {
            "scenario_id": "demo", "probe_id": str(i), "condition": "wiki",
            "choices": {"a": "甲乙", "b": "乙丙", "c": "丙丁"},
            "memory": memory, "rubric": {"correct_choice": gold}, "expected": outcome,
        }
    result = diagnose(entries)
    assert result["unique_probe_condition_inputs"] == 4
    assert list(result["by_condition"]["wiki"].values()) == [1, 1, 1, 1]
    assert [r["outcome"] for r in result["probes"]] == [r["expected"] for r in entries.values()]
