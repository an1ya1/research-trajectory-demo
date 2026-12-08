"""Run one frozen doctor 2 × 2 × 2 × 3 switch experiment with the project agents."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from getpass import getpass
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
SOURCE = ROOT / "output/v4-doctor-week-03"
PAIR = ROOT / "output/2026-12-03-bootstrap-pair"
ORIGINAL = ROOT / "output/round1_2x2_p5_paired"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ORIGINAL / "tools"))
from common import use_windows_proxy
from backend.wiki_state.deepseek_client import DeepSeekClient, DeepSeekError
from backend.wiki_state.parttime_agents import RawChatAgent, StateAdjudicatedWikiAgent, StaticAppendWikiAgent
from backend.wiki_state.state_engine import _write_lock

MODEL = "deepseek-flash"
STATES = ("completed", "running")
ORDERS = ("last_work", "last_research")
WORDINGS = ("mentor_only", "explicit_thesis")
SYSTEMS = ("raw", "static", "state")
SETTINGS = {"model": MODEL, "temperature": 0, "stream": False, "max_tokens": 8192,
            "thinking": {"type": "disabled"}}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    """Atomically publish once and compare subsequent executions with the frozen copy."""
    data = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if path.exists():
        if path.read_bytes() != data:
            raise RuntimeError(f"Unexpected change to {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as temp:
        draft = Path(temp) / "record.json"
        draft.write_bytes(data)
        draft.replace(path)


def source_prefix(status):
    return PAIR / "deepseek" / status / "state/revisions/00000033"


def verify_receipt(turn, receipt):
    assert receipt["turn_id"] == str(turn["turn_id"])
    assert (receipt["timestamp"], receipt["user_msg"], receipt["assistant_msg"]) == (
        turn["timestamp"], turn["user"], turn["assistant"])


def prepare():
    base = read(SOURCE / "scenario.json")
    config = read(SOURCE / "run.json")
    assert config["agent_model"] == MODEL and config["state_agent_version"] == 4
    assert len(base["turns"]) == 32 and len(base["static_seed_notes"]) == 20
    old_scenarios = {o: ORIGINAL / "week_03" / o / "scenario.json" for o in ORDERS}
    files = [OUT / f for f in ("run.py", "protocol.md", "rubric.md")]
    files += [SOURCE / "scenario.json", SOURCE / "run.json", *old_scenarios.values(),
              ORIGINAL / "tools/common.py", *sorted((ROOT / "backend/wiki_state").glob("*.py"))]
    files += sorted(p for p in (SOURCE / "revisions").rglob("*") if p.is_file())
    branches = {}
    for status in STATES:
        branches[status] = {}
        pair_design = PAIR / "design" / (status + ".json")
        t33 = read(pair_design)["new_turns"][0]
        assert t33["turn_id"] == 33 and t33["timestamp"] == "2026-12-18 14:00"
        r33 = source_prefix(status)
        stored = read(r33 / "turn.json")
        verify_receipt(t33, stored)
        files += [pair_design, *sorted(p for p in r33.rglob("*") if p.is_file())]
        messages = PAIR / "deepseek" / status / "wiki_messages"
        for label, field in (("01_extract", "extraction"), ("02_adjudicate", "decision")):
            request, reply = [messages / f"{label}_{typ}.json" for typ in ("request", "reply")]
            files.extend([request, reply])
            payload = json.loads(read(request)["messages"][1]["content"])
            assert payload["user_msg"] == t33["user"] and payload["timestamp"] == t33["timestamp"]
            result = read(reply)
            assert result["model"] == MODEL
            assert all(stored[field].get(k) == v for k, v in json.loads(result["content"]).items())
        for path in (SOURCE / "revisions/00000032/state_store").glob("*.json"):
            assert digest(path) == digest(r33.parent / "00000032/state_store" / path.name)
        for order, old_path in old_scenarios.items():
            old = read(old_path)
            assert old["turns"][:32] == base["turns"] and old["static_seed_notes"] == base["static_seed_notes"]
            tail = [dict(t, turn_id=34+i, timestamp="2026-12-18 "+clock)
                    for i, (t, clock) in enumerate(zip(old["turns"][-2:], ("14:10", "14:12")))]
            assert tail[-1]["domain_hint"] == order.removeprefix("last_")
            probes = {p["probe_id"].removeprefix("P5_"): {"query":p["query"], "timestamp":"2026-12-18 14:20"}
                      for p in old["probes"]}
            assert tuple(probes) == WORDINGS
            branches[status][order] = {"new_turns":[t33, *tail], "probes":probes}
    assert branches["completed"]["last_work"]["new_turns"][0]["user"].replace(
        "已经跑完", "仍在运行") == branches["running"]["last_work"]["new_turns"][0]["user"]
    design = {"base": (SOURCE / "scenario.json").relative_to(ROOT).as_posix(), "source_model": MODEL,
              "settings": SETTINGS, "branches": branches}
    save(OUT / "design.json", design)
    files.append(OUT / "design.json")
    save(OUT / "manifest.json", {p.relative_to(ROOT).as_posix():digest(p) for p in files})
    return base, branches


class RecordedClient(DeepSeekClient):
    def __init__(self, key, root):
        super().__init__(key, MODEL)
        self.directory = root / "messages"
        self.directory.mkdir(parents=True, exist_ok=True)

    def _complete(self, messages, json_mode, *, stage, attempt):
        number = len(list(self.directory.glob("*_request.json"))) + 1
        prefix = f"{number:02d}_{stage}"
        def archive(suffix, payload):
            save(self.directory / f"{prefix}_{suffix}.json", payload)
        request = {**SETTINGS, "messages":messages, "stage":stage, "attempt":attempt}
        if json_mode:
            request["response_format"] = {"type":"json_object"}
        archive("request", request)
        write_usage = []
        try:
            with self.observe_usage(lambda r: archive("usage", r)), self.observe_write_usage(write_usage.append):
                content = super()._complete(messages, json_mode, stage=stage, attempt=attempt)
            if self.response_model not in (MODEL, "deepseek-v4-flash"):
                raise RuntimeError("Unexpected DeepSeek response model")
        except Exception as exc:
            archive("error", {"type":type(exc).__name__, "message":str(exc).replace(self._api_key, "[redacted]")})
            raise
        finally:
            if write_usage:
                archive("write_usage", write_usage)
        archive("reply", {"model":self.response_model, "content":content})
        return content


def branch_path(status, order):
    return OUT / "branches" / status / order


def new_state(client, root):
    return StateAdjudicatedWikiAgent(client, root, deduplicate_plans=True, anchored=True, state_version=4)


def seed_branch(state, status):
    dest = state / "revisions"
    dest.mkdir(parents=True, exist_ok=True)
    sources = [SOURCE / "revisions" / f"{n:08d}" for n in range(33)] + [source_prefix(status)]
    for source in sources:
        target = dest / source.name
        if not target.exists():
            with TemporaryDirectory(dir=dest) as tmp:
                staged = Path(tmp) / "prefix"
                shutil.copytree(source, staged)
                staged.rename(target)
        for file in source.rglob("*"):
            if file.is_file() and digest(target / file.relative_to(source)) != digest(file):
                raise ValueError(f"Inconsistent source revision {source.name}: {file.name}")


def write_branch(key, status, order, design):
    root = branch_path(status, order)
    state = root / "state"
    state.mkdir(parents=True, exist_ok=True)
    with _write_lock(root / ".ingest.lock"):
        seed_branch(state, status)
        for turn in design["new_turns"][1:]:
            turn_id = turn["turn_id"]
            client = RecordedClient(key, root / "writes" / str(turn_id))
            agent = new_state(client, state)
            receipt = agent.engine.find_turn(str(turn_id))
            if receipt is None:
                assert agent.engine.snapshot()["revision"] == turn_id - 1
                print(status, order, "ingest", turn_id, flush=True)
                agent.ingest(turn)
                receipt = agent.engine.find_turn(str(turn_id))
            verify_receipt(turn, receipt)
        assert agent.engine.snapshot()["revision"] == 35
        print(status, order, "committed r35", flush=True)


def ask(key, base, status, order, wording, system, design):
    cell = OUT / "cells" / status / order / wording / system
    cell.mkdir(parents=True, exist_ok=True)
    with _write_lock(cell / ".query.lock"):
        if (cell / "answer.json").exists():
            return
        probe = design["probes"][wording]
        client = RecordedClient(key, cell)
        if system == "state":
            state = branch_path(status, order) / "state"
            agent = new_state(client, state)
            assert agent.engine.snapshot()["revision"] == 35
            # The engine points to the immutable branch; checkpoints belong only to this question.
            agent.root = cell
        else:
            if system == "raw":
                agent = RawChatAgent(client, cell)
            else:
                agent = StaticAppendWikiAgent(client, cell, use_bm25=True, seed_notes=base["static_seed_notes"])
            for turn in base["turns"] + design["new_turns"]:
                agent.ingest(turn)
        print(status, order, wording, system, "query", flush=True)
        name = {"raw":"RawChatAgent", "static":"StaticAppendWikiAgent", "state":"StateAdjudicatedWikiAgent"}[system]
        record = {"status_condition":status, "order":order, "wording":wording, "system":system, "agent":name}
        try:
            answer = agent.answer(probe, trace_id=wording) if system == "static" else agent.answer(probe)
        except DeepSeekError as exc:
            if system != "state" or "本题已用尽一次格式校验重试" not in str(exc):
                raise
            record.update(status="validation_abstention", text="", reason=str(exc))
        else:
            assert isinstance(answer, str) and answer.strip()
            record.update(status="ok", text=answer)
        save(cell / "answer.json", record)
        print(status, order, wording, system, record["status"], flush=True)


def run(key, base, branches, workers):
    errors = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        writers = {pool.submit(write_branch, key, status, order, spec):(status, order)
                   for status, orders in branches.items() for order, spec in orders.items()}
        readers = {pool.submit(ask,key,base,status,order,wording,system,spec):(status,order,wording,system)
                   for status, orders in branches.items() for order,spec in orders.items()
                   for wording in WORDINGS for system in ("raw","static")}
        for future in as_completed(writers):
            status, order = writers[future]
            try:
                future.result()
            except Exception as exc:
                errors.append((status, order, "write", str(exc).replace(key, "[redacted]")))
            else:
                for wording in WORDINGS:
                    future = pool.submit(ask,key,base,status,order,wording,"state",branches[status][order])
                    readers[future] = (status,order,wording,"state")
        for future in as_completed(readers):
            try:
                future.result()
            except Exception as exc:
                errors.append((*readers[future],str(exc).replace(key, "[redacted]")))
    if errors:
        for row in errors:
            print(*row, file=sys.stderr, flush=True)
        return 1
    assert len(list((OUT / "cells").glob("*/*/*/*/answer.json"))) == 24
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", action="store_true")
    mode.add_argument("--live", action="store_true")
    parser.add_argument("--workers", choices=(1,2,3,4), type=int, default=4)
    parser.add_argument("--direct", action="store_true", help="Connect to the official origin without the local proxy")
    args = parser.parse_args()
    base, branches = prepare()
    if args.live:
        key = os.environ.get("DEEPSEEK_API_KEY") or getpass("DeepSeek token (hidden): ")
        if not args.direct:
            use_windows_proxy()
        raise SystemExit(run(key, base, branches, args.workers))
    print("Frozen four histories, eight probes and three original reader configurations.")
