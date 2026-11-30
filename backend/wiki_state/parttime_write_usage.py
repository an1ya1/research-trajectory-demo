"""Provider-reported write usage, including repeated calls within the same turn."""

from contextlib import contextmanager
from fractions import Fraction
import json
from pathlib import Path

from .deepseek_client import DeepSeekError
from .parttime_agents import _replace_file


class WriteTokenLedger:
    def __init__(self, output):
        self.path = Path(output) / "write_usage.json"
        self.data = (json.loads(self.path.read_text(encoding="utf-8")) if self.path.is_file()
                     else {"version": 1, "turns": {}})

    def _save(self):
        try:
            _replace_file(self.path, json.dumps(self.data, ensure_ascii=False, indent=2) + "\n")
        except OSError as exc:
            # Accounting I/O failure should never trigger another paid API request.
            raise DeepSeekError(f"写入用量日志保存失败：{self.path}") from exc

    @contextmanager
    def observe_turn(self, client, turn_id):
        observe = getattr(client, "observe_write_usage", None)
        if observe is None:
            yield
            return
        turns = self.data["turns"]
        key = str(turn_id)

        def record(event):
            row = turns.setdefault(key, {"completed": False, "requests": {}})
            row["requests"][event["request_id"]] = dict(event)
            self._save()

        with observe(record):
            yield
        # Reopening a previously unmetered checkpoint cannot recover its usage.
        if key in turns and not turns[key]["completed"]:
            turns[key]["completed"] = True
            self._save()


def write_totals(ledger_dict, turn_ids, terminal_rejections=()):
    """Return exact totals if known, and separately expose reported subtotals."""
    turns = ledger_dict.get("turns", {})
    keys = list(dict.fromkeys(str(turn_id) for turn_id in turn_ids))
    rejected = {str(turn_id) for turn_id in terminal_rejections}
    committed = [k for k in keys if turns.get(k, {}).get("completed")]
    if rejected.intersection(committed):
        raise ValueError("同一轮不能同时记为已提交和终局拒绝")
    unmeasured = [k for k in keys if not turns.get(k, {}).get("requests")]
    incomplete = [k for k in keys if k in turns and not turns[k]["completed"] and k not in rejected]
    requests = [req for k in keys if k in turns for req in turns[k]["requests"].values()]
    billable = [req for req in requests if req["submitted"] is not False]
    totals = {"unmeasured_turns": unmeasured, "incomplete_turns": incomplete,
              "committed_turns": committed, "rejected_turns": [k for k in keys if k in rejected],
              "requests": len(requests), "not_submitted": len(requests) - len(billable)}
    for field in ("prompt_tokens", "completion_tokens"):
        observed = [req[field] for req in billable if req[field] is not None]
        missing = len(billable) - len(observed)
        totals["reported_" + field] = sum(observed)
        totals["missing_" + field] = missing
        totals[field] = None if unmeasured or incomplete or missing else sum(observed)
    return totals


def break_even_queries(write_input, raw_mean, state_mean):
    """First positive integer query count where total State input is strictly lower."""
    if any(value is None for value in (write_input, raw_mean, state_mean)):
        return None
    savings = Fraction(str(raw_mean)) - Fraction(str(state_mean))
    if savings <= 0:
        return None
    return Fraction(str(write_input)) // savings + 1
