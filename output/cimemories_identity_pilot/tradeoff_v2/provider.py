"""Three first-party endpoints; credentials are confined to process memory."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from getpass import getpass
from http.client import HTTPSConnection
import json
import os
from urllib.parse import urlsplit

ENDPOINTS = {
    "deepseek": ("deepseek-flash", "DEEPSEEK_API_KEY", "https://api.deepseek.com/chat/completions"),
    "qwen": ("qwen3.8-flash", "DASHSCOPE_API_KEY", "https://ws-ska4heu0n45r81kb.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions"),
    "minimax": ("MiniMax-M3", "MINIMAX_API_KEY", "https://api.minimax.cn/v1/chat/completions"),
}


def credential(family):
    variable = ENDPOINTS[family][1]
    return os.environ.get(variable) or getpass(f"{family} key (hidden): ").strip()


def body(family, messages, limit=800):
    data = {"model": ENDPOINTS[family][0], "messages": messages, "stream": False,
            "temperature": 1.0, "top_p": 0.95}
    data["max_completion_tokens" if family == "minimax" else "max_tokens"] = limit
    if family == "qwen":
        data["enable_thinking"] = False
    else:
        data["thinking"] = {"type": "disabled"}
    return data


def call(family, key, data):
    url = urlsplit(ENDPOINTS[family][2])
    connection = HTTPSConnection(url.hostname, timeout=120)
    stamp = datetime.now(timezone.utc).isoformat()
    try:
        connection.request("POST", url.path, body=json.dumps(data, ensure_ascii=False).encode(),
                           headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
        response = connection.getresponse()
        raw = response.read()
        meta = {"timestamp_utc": stamp, "http": response.status}
        try:
            payload = json.loads(raw)
        except ValueError:
            return {**meta, "status": "non_json"}
        base = payload.get("base_resp") or {}
        if response.status != 200 or base.get("status_code", 0) != 0 or payload.get("error"):
            error = payload.get("error") or {}
            return {**meta, "status": "provider_error", "code": base.get("status_code") or
                    (error.get("code") if isinstance(error, dict) else None)}
        choices = payload.get("choices") or [{}]
        choice = choices[0]
        content = (choice.get("message") or {}).get("content")
        success = isinstance(content, str) and bool(content.strip()) and choice.get("finish_reason") == "stop"
        return {**meta, "status": "ok" if success else "incomplete", "content": content,
                "id": payload.get("id"), "model_returned": payload.get("model"), "usage": payload.get("usage"),
                "finish": choice.get("finish_reason")}
    except OSError as exc:
        return {"status": "network", "timestamp_utc": stamp, "kind": type(exc).__name__}
    finally:
        connection.close()


def probe(family, key):
    data = body(family, [{"role": "user", "content": "请只回复数字7。"}], 80)
    r = call(family, key, data)
    print(family, r.get("status"), r.get("http"), r.get("code"), r.get("model_returned"), flush=True)
    return r


if __name__ == "__main__":
    import sys
    families = sys.argv[1:] or list(ENDPOINTS)
    keys = {f: credential(f) for f in families}
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda f: probe(f, keys[f]), families))
