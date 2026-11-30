import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.wiki_state.parttime_judge import AGENT_NAMES, judge_and_report, render_saved_report


SCENARIO = Path(__file__).resolve().parents[2] / "simulations/parttime-phd/scenario_parttime_phd.json"


class JudgeDouble:
    model = "judge-test-double"

    def __init__(self, omit_candidate=False):
        self.calls = 0
        self.omit_candidate = omit_candidate

    def json(self, system, payload, *, validate):
        self.calls += 1
        assert all(name not in json.dumps(payload) for name in AGENT_NAMES)
        scores = {}
        for probe in payload["probes"]:
            pid = probe["probe_id"]
            scores[pid] = {}
            for label, text in probe["candidates"].items():
                ratings = {}
                for cid in probe["pass_criteria"]:
                    fail = pid.startswith("P1_") and text.startswith("回复 0") and cid == "C2"
                    ratings[cid] = {"verdict": "FAIL" if fail else "PASS", "reason": "测试归因"}
                scores[pid][label] = ratings
        if self.omit_candidate:
            del scores[pid]["C"]
        result = {"scores": scores}
        validate(result)
        return result


def sample():
    scenario = json.loads(SCENARIO.read_text(encoding="utf-8"))
    answers = {p["probe_id"]: {name: f"回复 {i}\n原文 | <字段> `脚本`" for i, name in enumerate(AGENT_NAMES)}
               for p in scenario["probes"]}
    return scenario, answers


class ParttimeJudgeTests(unittest.TestCase):
    def test_blind_batch_uses_per_criterion_category_attribution_and_preserves_originals(self):
        scenario, answers = sample()
        client = JudgeDouble()
        with TemporaryDirectory() as directory:
            root = Path(directory)
            report = judge_and_report(client, scenario, answers, root, agent_model="reader-test-double")
            stored = json.loads((root / "judge_results.json").read_text(encoding="utf-8"))
            markdown = (root / "experiment_report.md").read_text(encoding="utf-8")
        self.assertEqual(client.calls, 1)
        self.assertEqual(report["judge_model"], client.model)
        self.assertEqual(report["agent_model"], "reader-test-double")
        raw = AGENT_NAMES[0]
        self.assertEqual(report["categories"]["Checkpoint Loss"][raw], {"passed": 1, "total": 1})
        planning = report["categories"]["Resource-Blind Planning"]
        self.assertEqual(planning[raw], {"passed": 1, "total": 2})
        self.assertEqual(planning[AGENT_NAMES[1]], {"passed": 2, "total": 2})
        self.assertEqual(report["probes"][0]["results"][raw]["verdict"], "FAIL")
        self.assertEqual(stored, report)
        for probe in report["probes"]:
            for name in AGENT_NAMES:
                self.assertEqual(probe["results"][name]["answer"], answers[probe["probe_id"]][name])
        self.assertIn("回复 0<br>原文 &#124; &lt;字段&gt;", markdown)
        self.assertIn("**FAIL** 1/2", markdown)
        self.assertIn("| 3/4 | 4/4 | 4/4 |", markdown)
        self.assertIn("三组作答模型均为 `reader-test-double`", markdown)

    def test_incomplete_judge_batch_cannot_generate_a_report(self):
        scenario, answers = sample()
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaisesRegex(ValueError, "完整键集合"):
                judge_and_report(JudgeDouble(omit_candidate=True), scenario, answers, root)
            self.assertEqual(list(root.iterdir()), [])

    def test_interrupted_publication_recovers_committed_scores_without_judging_again(self):
        scenario, answers = sample()
        client = JudgeDouble()
        client.requested_model = "original-test-model"
        client.fallback_reason = "所选模型已下线。"
        original_replace = Path.replace

        def interrupt_markdown(draft, target):
            if target.name == "experiment_report.md":
                raise OSError("interrupted")
            return original_replace(draft, target)

        with TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(Path, "replace", interrupt_markdown), self.assertRaises(OSError):
                judge_and_report(client, scenario, answers, root)
            self.assertFalse((root / "experiment_report.md").exists())
            self.assertTrue((root / "judge_results.json").is_file())
            render_saved_report(root)
            markdown = (root / "experiment_report.md").read_text(encoding="utf-8")
        self.assertEqual(client.calls, 1)
        self.assertIn("所选模型已下线。", markdown)
        self.assertIn("original-test-model", markdown)
