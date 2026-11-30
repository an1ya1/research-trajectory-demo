"""Shared I/O and official DeepSeek transport for this paired experiment."""
import hashlib
import http.client
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

OUT = Path(__file__).resolve().parents[1]
ROOT = OUT.parents[1]
sys.path.insert(0, str(ROOT))
from backend.wiki_state.deepseek_client import DeepSeekClient
from backend.wiki_state.parttime_experiment import save_json

WEEKS = ("week_02", "week_03")
BRANCHES = ("last_work", "last_research")
KINDS = ("mentor_only", "explicit_thesis")
NAMES = ("RawChatAgent", "StaticAppendWikiAgent", "StateAdjudicatedWikiAgent")
ABSTAIN = "本题未返回可用答复。"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def optional(path):
    return read(path) if path.exists() else {}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_freeze():
    manifest=read(ROOT/"output/parttime-phd-blind-benchmark/freeze.json")
    for filename, expected in manifest.items():
        if digest(ROOT/filename) != expected:
            raise ValueError(f"Frozen input changed: {filename}")
    return manifest


def use_windows_proxy():
    # CONNECT goes to the locally configured system proxy. HTTPS verifies the official origin.
    from backend.wiki_state import deepseek_client
    class OfficialTunnel(http.client.HTTPSConnection):
        def __init__(self, host, *args, **kwargs):
            if host != "api.deepseek.com":
                raise ValueError("Unexpected DeepSeek host")
            super().__init__("127.0.0.1", 7897, *args, **kwargs)
            self.set_tunnel(host, 443)
    deepseek_client.http=SimpleNamespace(client=SimpleNamespace(
        HTTPSConnection=OfficialTunnel, HTTPException=http.client.HTTPException))


def client(name="deepseek-flash"):
    return DeepSeekClient(os.environ["DEEPSEEK_API_KEY"], name)
