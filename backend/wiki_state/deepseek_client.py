"""Stateless DeepSeek chat completions for the three-arm experiment."""

import http.client
import json
import sys
import time
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid4


class DeepSeekError(RuntimeError):
    pass


class APIError(DeepSeekError):
    def __init__(self, status, message):
        self.status = status
        self.message = message
        super().__init__(f"DeepSeek HTTP {status}: {message}")

    @property
    def unknown_model(self):
        detail = self.message.lower()
        return self.status in (400, 404, 422) and "model" in detail and any(
            word in detail for word in ("not exist", "doesn't exist", "not found", "unavailable",
                                         "unsupported", "not supported", "invalid", "unknown",
                                         "retired", "deprecated", "discontinued", "no longer available")
        )


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key: {key}")
        obj[key] = value
    return obj


def _invalid_number(token):
    raise ValueError(f"invalid JSON number: {token}")


def parse_json_object(content):
    """Reject ambiguous objects, scalars, truncated JSON and blank completions."""
    obj = json.loads(content, object_pairs_hook=_unique_object, parse_constant=_invalid_number)
    if not isinstance(obj, dict):
        raise ValueError("顶层 JSON 必须是对象")
    return obj


class DeepSeekClient:
    def __init__(self, api_key, model):
        if not api_key.strip() or not model.strip():
            raise ValueError("需要 API 密钥和模型名称")
        self._api_key = api_key.strip()
        self.model = model
        self.response_model = None
        self._usage_observer = ContextVar("deepseek_usage_observer", default=None)
        self._write_usage_observer = ContextVar("deepseek_write_usage_observer", default=None)
        self._read_receipt_observer = ContextVar("deepseek_read_receipt_observer", default=None)

    @contextmanager
    def observe_read_receipts(self, record):
        """Expose request and raw completion for the scoped reader, without auth headers."""
        token = self._read_receipt_observer.set(record)
        try:
            yield
        finally:
            self._read_receipt_observer.reset(token)

    @contextmanager
    def observe_write_usage(self, record):
        """Journal extraction and adjudication requests separately from probe usage."""
        token = self._write_usage_observer.set(record)
        try:
            yield
        finally:
            self._write_usage_observer.reset(token)

    @contextmanager
    def observe_usage(self, record):
        """Report HTTP attempts in this query, including responses rejected by validation."""
        token = self._usage_observer.set(record)
        try:
            yield
        finally:
            self._usage_observer.reset(token)

    def _complete(self, messages, json_mode, *, stage, attempt):
        body = {"model": self.model, "messages": messages, "temperature": 0,
                "max_tokens": 8192, "stream": False}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if self.model in ("deepseek-flash", "deepseek-v4-flash", "deepseek-v4-pro"):
            body["thinking"] = {"type": "disabled"}
        connection = http.client.HTTPSConnection("api.deepseek.com", timeout=20)
        submitted = False
        status = None
        completion = None
        record = self._write_usage_observer.get() if stage in ("extract", "adjudicate") else None
        if record is not None:
            entry = {"request_id": uuid4().hex, "stage": stage, "attempt": attempt,
                     "submitted": None, "http_status": None, "outcome": "pending",
                     "prompt_tokens": None, "completion_tokens": None}
            record(entry.copy())
        try:
            connection.connect()
            connection.sock.settimeout(120)
            submitted = True
            connection.request("POST", "/chat/completions",
                               json.dumps(body, ensure_ascii=False).encode("utf-8"),
                               {"Authorization": f"Bearer {self._api_key}",
                                "Content-Type": "application/json"})
            response = connection.getresponse()
            status = response.status
            try:
                completion = json.loads(response.read())
            except ValueError:
                if status == 200:
                    raise ValueError("DeepSeek 响应体不是有效 JSON") from None
        finally:
            connection.close()
            reader = self._read_receipt_observer.get() if stage == "answer" else None
            if reader is not None:
                reader({"request":body, "http_status":status, "submitted":submitted, "completion":completion})
            if record is not None:
                usage = completion.get("usage") if isinstance(completion, dict) else None
                entry.update(submitted=submitted, http_status=status,
                             outcome="response" if status is not None else
                             ("transport_error" if submitted else "not_submitted"))
                for key in ("prompt_tokens", "completion_tokens"):
                    count = usage.get(key) if isinstance(usage, dict) else None
                    entry[key] = count if type(count) is int and count >= 0 else None
                record(entry)
            observer = self._usage_observer.get()
            if submitted and observer is not None:
                usage = completion.get("usage") if isinstance(completion, dict) else None
                count = usage.get("prompt_tokens") if isinstance(usage, dict) else None
                observer({"stage": stage, "attempt": attempt, "http_status": status,
                          "prompt_tokens": count if type(count) is int and count >= 0 else None})
        if status != 200:
            try:
                detail = completion["error"]["message"]
            except (KeyError, TypeError):
                detail = response.reason
            raise APIError(status, str(detail).replace(self._api_key, "[redacted]")[:400])
        try:
            choice = completion["choices"][0]
            content = choice["message"]["content"]
            self.response_model = completion.get("model")
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ValueError("响应缺少有效的 choices[0].message.content") from exc
        if choice.get("finish_reason") != "stop":
            raise ValueError(f"模型输出不完整 (finish_reason={choice.get('finish_reason')})")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("模型返回了空回复")
        return content

    def _ask(self, system, payload, json_mode, validate=None, *, retry_validation=True):
        """Each attempt belongs to this call alone. At most two retries in total."""
        if json_mode:
            system += "\n请严格按约定格式返回一个完整的 json 对象。"
        messages = [{"role": "system", "content": system},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
        for attempt in range(3):
            content = None
            try:
                content = self._complete(messages, json_mode, stage=payload.get("stage", "answer"),
                                         attempt=attempt + 1)
                result = parse_json_object(content) if json_mode else content
                if validate is not None:
                    validate(result)
                return result
            except APIError as exc:
                if exc.status not in (408, 429, 500, 502, 503, 504) or attempt == 2:
                    raise
                error = str(exc)
            except (OSError, http.client.HTTPException) as exc:
                if attempt == 2:
                    raise DeepSeekError(f"DeepSeek 连接失败（已尝试 3 次）：{exc}") from exc
                error = str(exc)
            except ValueError as exc:
                if not retry_validation:
                    raise
                if attempt == 2:
                    raise DeepSeekError(f"模型输出连续 3 次未通过校验：{exc}") from exc
                error = str(exc)
                if payload.get("stage") == "extract" and "assistant_msg" in payload:
                    # An assistant suggestion is ineligible evidence. Don't re-present it
                    # (or an invalid previous completion quoting it) in an extraction retry.
                    source = {k: v for k, v in payload.items() if k != "assistant_msg"}
                    messages = [messages[0], {"role": "user", "content": json.dumps(source, ensure_ascii=False)}]
                    hint = "证据只取当前 user_msg 的原文字句；删除没有用户原话依据的候选。"
                    if "以下引文不匹配" not in error:
                        hint += f" 校验信息：{error}"
                    messages.append({"role": "user", "content": f"请从当前用户原话重新抽取完整 JSON。{hint}"})
                else:
                    messages = messages[:2]
                    if content:
                        messages.append({"role": "assistant", "content": content})
                    messages.append({"role": "user", "content":
                        f"上一次输出未通过校验。请重新返回满足原要求的完整结果。校验信息：{error}"})
            print(f"[{self.model}] 重试 {attempt + 1}/2 · {error}", file=sys.stderr, flush=True)
            time.sleep(2 ** attempt)

    def json(self, system, payload, *, validate=None):
        return self._ask(system, payload, True, validate)

    def json_once_validated(self, system, payload, *, validate):
        """Let the state reader allocate its one schema retry across the whole query."""
        return self._ask(system, payload, True, validate, retry_validation=False)

    def text(self, system, payload):
        return self._ask(system, payload, False)

    def text_messages_once(self, messages):
        """One reader correction with the exact original messages and model reply."""
        return self._complete(messages, False, stage="answer", attempt=2)
