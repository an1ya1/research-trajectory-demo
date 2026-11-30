"""Full-context comparison on the same model and the same chronological turns."""

from . import prompts
from .agent import _ask, _required_string, live_model


class BaselineAgent:
    def __init__(self, model=live_model, history_limit=None):
        if history_limit is not None and (type(history_limit) is not int or history_limit < 1):
            raise ValueError("history_limit 必须是正整数。")
        self.model = model
        self.history_limit = history_limit
        self.history = []

    def write(self, timestamp, user_msg, assistant_msg="", turn_id=None):
        self.history.append(dict(timestamp=timestamp, user_msg=user_msg, assistant_msg=assistant_msg))

    def query(self, timestamp, user_query, domain=None):
        history = self.history if self.history_limit is None else self.history[-self.history_limit:]
        result = _ask(self.model, prompts.BASELINE, "baseline", timestamp=timestamp,
                      user_query=user_query, domain=domain, history=list(history))
        return {"final_response": _required_string(result, "final_response")}
