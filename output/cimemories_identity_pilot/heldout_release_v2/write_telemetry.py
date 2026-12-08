"""Observe the pinned writer's HTTP responses without changing their bytes or model requests."""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
from urllib.request import Request

import write_heldout as writer
import run_dev

HERE=Path(__file__).resolve().parent
LOCK=HERE/"wiki_telemetry.lock.json"


def stamp():
    return datetime.now(timezone.utc).isoformat()


class Response:
    def __init__(self,target,path,record):
        self.target=target
        self.path=path
        self.record=record

    def __enter__(self):
        self.target.__enter__()
        return self

    def __exit__(self,*args):
        return self.target.__exit__(*args)

    def __getattr__(self,key):
        return getattr(self.target,key)

    def read(self,*args,**kwargs):
        data=self.target.read(*args,**kwargs)
        try:
            payload=json.loads(data)
        except (ValueError,UnicodeError):
            payload={}
        if not isinstance(payload,dict):
            payload={}
        self.record.update(completed_utc=stamp(),http=self.target.status,
            header_request_id=self.target.headers.get("x-request-id") or self.target.headers.get("request-id"),
            api_response_id=payload.get("id"),provider_created=payload.get("created"),
            response_model=payload.get("model"),system_fingerprint=payload.get("system_fingerprint"),
            usage=payload.get("usage"),raw_response_sha256=sha256(data).hexdigest())
        writer.atomic(self.path,self.record)
        return data


class Opener:
    def __init__(self,target,folder):
        self.target=target
        self.folder=folder

    def open(self,req,*args,**kwargs):
        body=json.loads(req.data)
        report={"timestamp_utc":stamp(),"endpoint":req.full_url,"model_requested":body["model"],
               "request_sha256":writer.digest({"url":req.full_url,"body":body}),
               "sampling":{k:body[k] for k in ("temperature","top_p","thinking","enable_thinking") if k in body}}
        path=self.folder/(uuid4().hex+".json")
        try:
            target=self.target.open(req,*args,**kwargs)
        except OSError as error:
            writer.atomic(path,{**report,"completed_utc":stamp(),"error":type(error).__name__,
                                "http":getattr(error,"code",None)})
            raise
        return Response(target,path,report)


def transparent_test():
    original=b'{"id":"opaque","model":"unchanged"}'
    class Fake(io.BytesIO):
        status=200
        headers={}
    class Local:
        def open(self,req,timeout):
            assert req.data==b'{"model":"m"}' and timeout==60
            return Fake(original)
    with TemporaryDirectory() as tmp:
        req=Request("https://invalid.example",data=b'{"model":"m"}')
        with Opener(Local(),Path(tmp)).open(req,timeout=60) as r:
            assert r.status==200 and r.read()==original
        report=writer.read(next(Path(tmp).glob("*.json")))
        assert report["api_response_id"]=="opaque" and report["response_model"]=="unchanged"
        assert "authorization" not in json.dumps(report).lower()


def run(workers):
    make=writer.common.joint.make_client
    def observed(*args,**kwargs):
        client=make(*args,**kwargs)
        client.opener=Opener(client.opener,writer.HOME/"wire")
        return client
    with ExitStack() as scope:
        scope.enter_context(patch.object(writer.common.joint,"make_client",observed))
        scope.enter_context(patch.object(run_dev.transport,"call",run_dev.api_call))
        writer.run(workers)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--lock",action="store_true")
    parser.add_argument("--workers",type=int,default=16,choices=range(1,33))
    flags=parser.parse_args()
    writer.preflight()
    transparent_test()
    hashes={p.name:sha256(p.read_bytes()).hexdigest() for p in (Path(__file__),Path(run_dev.__file__),writer.CODE_LOCK)}
    if flags.lock:
        writer.common.drafts.write_once(LOCK,hashes)
    elif hashes==writer.read(LOCK):
        run(flags.workers)
    else:
        raise ValueError("Writer transport differs from its pre-Test lock")
