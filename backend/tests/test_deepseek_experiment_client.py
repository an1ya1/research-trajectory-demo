import json
from unittest import TestCase
from unittest.mock import MagicMock, patch

from backend.wiki_state.deepseek_client import APIError, DeepSeekClient, DeepSeekError


class DeepSeekClientTests(TestCase):
    def test_extractor_retry_uses_only_eligible_evidence(self):
        client = DeepSeekClient("test", "test-model")
        payload = {"stage": "extract", "user_msg": "用户确认的现象", "assistant_msg": "助手建议的动作"}
        def validate(obj):
            if obj["evidence"] not in payload["user_msg"]:
                raise ValueError("以下引文不匹配：助手建议的动作")

        with patch.object(client, "_complete", side_effect=[
                '{"evidence":"助手建议的动作"}', '{"evidence":"用户确认的现象"}']) as complete, patch("time.sleep"):
            self.assertEqual(client.json("extract JSON", payload, validate=validate)["evidence"], payload["user_msg"])
        retry = str(complete.call_args_list[1].args[0])
        self.assertNotIn("助手建议的动作", retry)
        self.assertIn("用户确认的现象", retry)

    def test_schema_retry_keeps_json_mode_and_isolates_next_call(self):
        connection = MagicMock()
        completions = ['{"x":1,"x":2}', '{"x":1}', '{"ok":true}', 'a direct answer']
        responses = [MagicMock(status=200, read=lambda s=s: json.dumps({"choices": [
            {"finish_reason": "stop", "message": {"content": s}}]}).encode()) for s in completions]
        connection.getresponse.side_effect = responses
        client = DeepSeekClient("test", "test-model")

        def validate(obj):
            if "ok" not in obj:
                raise ValueError("missing required field ok")

        with patch("http.client.HTTPSConnection", return_value=connection), patch("time.sleep"):
            self.assertEqual(client.json("JSON", {"question": "one"}, validate=validate), {"ok": True})
            self.assertEqual(client.text("answer", {"question": "two"}), "a direct answer")
        bodies = [json.loads(call.args[2]) for call in connection.request.call_args_list]
        self.assertTrue(all(b["response_format"] == {"type": "json_object"} for b in bodies[:3]))
        self.assertTrue(all("json" in b["messages"][0]["content"] for b in bodies[:3]))
        self.assertEqual(len(bodies[3]["messages"]), 2)
        self.assertNotIn("one", str(bodies[3]))
        self.assertNotIn("response_format", bodies[3])

    def test_exhaustion_and_permanent_api_errors(self):
        client = DeepSeekClient("test", "test-model")
        for content in ('', ' ', 'null', '[]', '{"partial":', '{"invalid":NaN}'):
            with self.subTest(content=content), patch.object(client, "_complete", return_value=content) as call:
                with patch("time.sleep"), self.assertRaises(DeepSeekError):
                    client.json("JSON", {})
                self.assertEqual(call.call_count, 3)
        with patch.object(client, "_complete", side_effect=APIError(401, "invalid key")) as call:
            with self.assertRaises(APIError):
                client.json("JSON", {})
            self.assertEqual(call.call_count, 1)
        self.assertTrue(APIError(400, "Model Not Exist").unknown_model)
        self.assertFalse(APIError(402, "Insufficient Balance").unknown_model)
