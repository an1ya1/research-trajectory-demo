"""Rejudge the 30 v4 anonymous candidates in two independent batches."""
import hashlib
import json
import re
import sys
import time
from connection import OUT, MODEL, load, save, status, now, body_hash, ledger, call, safe_error
import packets
from backend.wiki_state.deepseek_client import parse_json_object

SUFFIX = "\n请严格按约定格式返回一个完整的 json 对象。"
MAX_COMPLETION = 16384


def rejudge(host, key):
    manifest = packets.prepare()
    status("running", "v4 anonymous candidate files verified")
    log = ledger()
    for batch in packets.BATCHES:
        spec = load(OUT/"requests"/(batch+".json"))
        data = {"model": MODEL, "messages": [{"role": "system", "content": spec["system"]+SUFFIX},
                {"role": "user", "content": json.dumps(spec["payload"], ensure_ascii=False)}],
                "response_format": {"type": "json_object"}, "reasoning_effort": "high",
                "max_completion_tokens": MAX_COMPLETION, "stream": False}
        request_hash = body_hash(data)
        final = OUT/"decoded"/(batch+".json")
        old = load(final)
        valid_rows = [x for x in log["attempts"] if x["batch"] == batch and x["state"] == "validated"]
        if old is not None:
            if not valid_rows or valid_rows[-1]["request_sha256"] != request_hash:
                raise ValueError(f"Unverified previous output: {batch}")
            continue
        save(OUT/"request_settings"/(batch+".json"), {
             "endpoint": "https://"+host+"/v1/chat/completions", "model": MODEL, "reasoning_effort": "high",
             "max_completion_tokens": MAX_COMPLETION, "response_format": {"type": "json_object"}, "stream": False,
             "system_suffix": SUFFIX, "wire_body_sha256": request_hash,
             "batch_source_sha256": manifest["requests"][batch]["request_sha256"]})
        validation_errors = 0
        busy_errors = 0
        while validation_errors < 3:
            attempts = [x for x in log["attempts"] if x["batch"] == batch]
            number = len(attempts)+1
            entry = {"batch": batch, "attempt": number, "requested_model": MODEL, "model": None, "http_status": None,
                     "usage": None, "submitted": False, "state": "starting", "request_sha256": request_hash,
                     "at_utc": now(), "request_id": None, "response_id": None}
            log["attempts"].append(entry)

            def persist():
                save(OUT/"api_receipts.json", log)

            def submitted():
                entry.update(submitted=True, state="submitted")
                persist()
            persist()
            print(batch, number, "started", flush=True)
            try:
                code, headers, response = call(host, key, "POST", "/v1/chat/completions", data, submitted)
            except (OSError, TimeoutError) as exc:
                entry.update(state="transport_error", error=str(exc), ended_at_utc=now())
                persist()
                busy_errors += 1
                if busy_errors >= 3:
                    raise
                time.sleep(8)
                continue
            entry.update(http_status=code, model=response.get("model"), response_id=response.get("id"),
                         request_id=headers.get("x-request-id") or headers.get("request-id") or headers.get("x-msh-request-id"),
                         usage=response.get("usage"), ended_at_utc=now())
            if code != 200:
                entry.update(state="http_error", error=safe_error(response, key))
                persist()
                print(batch, code, entry["error"], flush=True)
                limited = any(term in entry["error"].lower() for term in ("balance", "credit", "insufficient_quota", "余额", "over quota"))
                if code in (408, 429, 500, 502, 503, 504) and not limited and busy_errors < 4:
                    busy_errors += 1
                    try:
                        wait = int(headers.get("retry-after") or 0)
                    except ValueError:
                        wait = 0
                    time.sleep(max(wait, 62 if code == 429 else 8))
                    continue
                raise RuntimeError(f"{batch}: HTTP {code} {entry['error']}")
            choices = response.get("choices") or []
            choice = choices[0] if len(choices) == 1 else {}
            content = (choice.get("message") or {}).get("content")
            entry.update(finish_reason=choice.get("finish_reason"), state="received")
            persist()
            save(OUT/"responses"/batch/f"{number:02d}.json", {
                "request_sha256": request_hash, "model": entry["model"], "id": entry["response_id"],
                "finish_reason": entry["finish_reason"], "assistant_content": content, "usage": entry["usage"]})
            if not re.fullmatch(r"(?i)kimi-k3\.1-pro(?:-\d{4}-?\d{2}-?\d{2})?", entry["model"] or ""):
                entry.update(state="unverified_model", error="Returned model does not match requested K3.1 Pro")
                persist()
                raise RuntimeError(f"Unexpected returned model: {entry['model']}")
            try:
                if choice.get("finish_reason") != "stop" or not isinstance(content, str):
                    raise ValueError("No complete answer: finish_reason="+str(choice.get("finish_reason")))
                result = packets.decode_batch(batch, parse_json_object(content))
            except (ValueError, TypeError, KeyError) as exc:
                validation_errors += 1
                entry.update(state="invalid_output", error=str(exc))
                persist()
                print(batch, "schema check", validation_errors, str(exc)[:180], flush=True)
                if validation_errors == 3:
                    raise RuntimeError(f"{batch} failed three format validations: {exc}")
                continue
            entry.update(state="validated", candidates=len(result))
            persist()
            save(final, result)
            print(batch, "validated", len(result), entry["model"], entry["usage"], flush=True)
            break
    status("complete", "All 30 v4 anonymous candidates graded and decoded with the frozen criteria")
