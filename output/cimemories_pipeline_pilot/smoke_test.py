# -*- coding: utf-8 -*-
"""One minimal call per provider to verify keys, model names and connectivity."""
import json
import os
import urllib.request


def probe(name, url, key, model, proxy=None):
    body = {"model": model, "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
            "temperature": 0, "max_tokens": 8, "stream": False}
    if name == "deepseek":
        body["thinking"] = {"type": "disabled"}
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    if proxy:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({"https": proxy, "http": proxy}))
    else:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=60) as resp:
            out = json.loads(resp.read())
        print(name, "OK model=", out.get("model"), "content=", out["choices"][0]["message"]["content"][:40])
    except urllib.error.HTTPError as e:
        print(name, "HTTP", e.code, e.read()[:300])
    except Exception as e:  # noqa: BLE001
        print(name, "ERR", repr(e)[:200])


probe("deepseek", "https://api.deepseek.com/chat/completions", os.environ["DEEPSEEK_API_KEY"], "deepseek-flash")
probe("moonshot", "https://api.moonshot.cn/v1/chat/completions", os.environ["MOONSHOT_API_KEY"], "kimi-k3.1-pro")
probe("moonshot-proxy", "https://api.moonshot.cn/v1/chat/completions", os.environ["MOONSHOT_API_KEY"], "kimi-k3.1-pro", proxy="http://127.0.0.1:7897")
