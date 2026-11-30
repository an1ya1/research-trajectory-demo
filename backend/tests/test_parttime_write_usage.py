import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch

from backend.wiki_state.deepseek_client import DeepSeekClient
from backend.wiki_state.parttime_write_usage import WriteTokenLedger, break_even_queries, write_totals


def response(content, prompt, completion):
    reply = MagicMock(status=200)
    reply.read.return_value = json.dumps({
        "choices": [{"finish_reason": "stop", "message": {"content": content}}],
        "usage": {"prompt_tokens": prompt, "completion_tokens": completion},
    }).encode()
    return reply


class WriteUsageTests(TestCase):
    def test_rejected_and_accepted_responses_metered_once_after_resume(self):
        conn = MagicMock()
        conn.getresponse.side_effect = [
            response("malformed", 101, 10), response("{}", 105, 20),
            response("{}", 200, 30), response("reader", 99, 9),
        ]
        client = DeepSeekClient("test", "model")
        read = []
        with TemporaryDirectory() as tmp, patch("http.client.HTTPSConnection", return_value=conn), patch("time.sleep"):
            ledger = WriteTokenLedger(tmp)
            with self.assertRaises(InterruptedError), ledger.observe_turn(client, 1):
                client.json("extract", {"stage": "extract"})
                raise InterruptedError("Stopped after extraction")
            resumed = WriteTokenLedger(tmp)
            self.assertEqual(write_totals(resumed.data, [1])["incomplete_turns"], ["1"])
            with resumed.observe_turn(client, 1):
                client.json("adjudicate", {"stage": "adjudicate"})
                with client.observe_usage(read.append):
                    client.text("probe", {"stage": "answer"})
            with resumed.observe_turn(client, 1):
                pass  # Committed turn on a further resume.
            data = json.loads((Path(tmp) / "write_usage.json").read_text())
        totals = write_totals(data, [1])
        self.assertEqual((totals["requests"], totals["prompt_tokens"], totals["completion_tokens"]), (3, 406, 60))
        self.assertEqual(read, [{"stage": "answer", "attempt": 1, "http_status": 200, "prompt_tokens": 99}])
        rows = data["turns"]["1"]["requests"].values()
        self.assertEqual([(r["stage"], r["attempt"]) for r in rows],
                         [("extract", 1), ("extract", 2), ("adjudicate", 1)])

    def test_transport_failures_and_missing_receipts_never_silently_become_zero(self):
        conn = MagicMock()
        conn.connect.side_effect = [TimeoutError("connect"), None, None]
        conn.getresponse.side_effect = [TimeoutError("response"), response("{}", 250, 35)]
        client = DeepSeekClient("test", "model")
        with TemporaryDirectory() as tmp, patch("http.client.HTTPSConnection", return_value=conn), patch("time.sleep"):
            ledger = WriteTokenLedger(tmp)
            with ledger.observe_turn(client, 1):
                client.json("extract", {"stage": "extract"})
            with ledger.observe_turn(client, 2):
                pass  # Unmetered old checkpoint.
            totals = write_totals(ledger.data, [1, 2])
            self.assertEqual(totals["not_submitted"], 1)
            self.assertEqual(totals["unmeasured_turns"], ["2"])
            self.assertEqual((totals["missing_prompt_tokens"], totals["missing_completion_tokens"]), (1, 1))
            self.assertEqual((totals["reported_prompt_tokens"], totals["reported_completion_tokens"]), (250, 35))
            self.assertIsNone(totals["prompt_tokens"])
            self.assertIsNone(totals["completion_tokens"])

    def test_break_even_is_strict_and_uses_unrounded_token_means(self):
        self.assertEqual(break_even_queries(20, 10, 5), 5)
        self.assertEqual(break_even_queries(2, 3.3, 3.1), 11)
        self.assertEqual(break_even_queries(3, 3, 1), 2)
        self.assertIsNone(break_even_queries(20, 11, 11))
        self.assertIsNone(break_even_queries(None, 11, 10))

    def test_terminal_rejection_counts_all_failed_attempts_with_receipts(self):
        def req(inp, out):
            return dict(submitted=True, prompt_tokens=inp, completion_tokens=out)

        turns = {
            "1": dict(completed=True, requests={"x": req(40, 5)}),
            "2": dict(completed=False, requests={"a": req(20, 3), "b": req(15, 1), "c": req(25, 2)}),
        }
        data = {"turns": turns}
        self.assertIsNone(write_totals(data, [1, 2])["prompt_tokens"])
        result = write_totals(data, [1, 2], terminal_rejections={2})
        self.assertEqual((result["prompt_tokens"], result["completion_tokens"]), (100, 11))
        self.assertEqual((result["committed_turns"], result["rejected_turns"]), (["1"], ["2"]))
        self.assertEqual(break_even_queries(result["prompt_tokens"], 90, 40), 3)
        self.assertIsNone(write_totals(data, [1, 2, 3], {2, 3})["prompt_tokens"])
        turns["2"]["requests"]["c"]["prompt_tokens"] = None
        self.assertIsNone(write_totals(data, [1, 2], {"2"})["prompt_tokens"])
        self.assertEqual(write_totals(data, [1, 2], {"2"})["completion_tokens"], 11)
        with self.assertRaises(ValueError):
            write_totals(data, [1, 2], {1, 2})
