"""Moonshot transport. Credentials remain in memory and are sent only to a verified official HTTPS origin."""
from datetime import datetime, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import tempfile

OUT = Path(__file__).resolve().parents[1]
MODEL = "kimi-k3.1-pro"
HOSTS = ("api.moonshot.cn", "api.moonshot.ai")


def now():
    return datetime.now(timezone.utc).isoformat()


def load(path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save(path, obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as f:
        json.dump(obj,f,ensure_ascii=False,indent=2)
        f.write("\n")
        staging=Path(f.name)
    staging.replace(path)


def body_hash(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, separators=(",",":")).encode()).hexdigest()


def ledger():
    return load(OUT/"api_receipts.json",{"preflight":[],"attempts":[]})


def status(state,detail):
    save(OUT/"run_status.json",{"status":state, "detail":detail, "updated_at_utc":now()})


def call(host, key, method, path, data, on_submit=lambda:None):
    if host not in HOSTS or path not in ("/v1/models","/v1/chat/completions"):
        raise ValueError("Unexpected API endpoint")
    conn=http.client.HTTPSConnection("127.0.0.1",7897,timeout=25)
    conn.set_tunnel(host,443)
    try:
        conn.connect()
        conn.sock.settimeout(480)
        headers={"Authorization":"Bearer "+key,"Content-Type":"application/json","Accept":"application/json"}
        on_submit()
        conn.request(method,path,body=json.dumps(data,ensure_ascii=False).encode() if data is not None else None,headers=headers)
        resp=conn.getresponse()
        body=resp.read()
        try:
            obj=json.loads(body)
        except (ValueError,UnicodeDecodeError):
            obj={"error":{"message":"Provider response could not be parsed as JSON"}}
        return resp.status, {k.lower():v for k,v in resp.getheaders()}, obj
    finally:
        conn.close()


def safe_error(data,key):
    err=data.get("error",{}) if isinstance(data,dict) else {}
    message=str(err.get("message",err) if isinstance(err,dict) else err)
    return message.replace(key,"[redacted]")[:480]


def preflight(key):
    log=ledger()
    for host in HOSTS:
        code, headers, data=call(host,key,"GET","/v1/models",None)
        ids=[m.get("id") for m in data.get("data",[]) if isinstance(m,dict)]
        entry={"endpoint":"https://"+host+"/v1/models","http_status":code,"model_list_contains_target":MODEL in ids,"at_utc":now()}
        if code!=200:
            entry["error"]=safe_error(data,key)
        log["preflight"].append(entry)
        save(OUT/"api_receipts.json",log)
        print("models",host,code,"target listed",MODEL in ids,flush=True)
        if code==200:
            return host
        if code not in (401,403):
            raise RuntimeError(f"Model inventory HTTP {code}: {entry['error']}")
    raise RuntimeError("Official model endpoints rejected the credential: "+str(log["preflight"][-1]))
