"""Run two private recovery probes against both frozen counselor r34 endpoints."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from getpass import getpass
import importlib.util
from itertools import product
import os
from pathlib import Path
import sys

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
DOCTOR = OUT.parent / "2026-12-03-bidirectional-recovery/run.py"
spec = importlib.util.spec_from_file_location("doctor_recovery", DOCTOR)
doctor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(doctor)
grid = doctor.grid
P5 = OUT.parent / "round1_2x2_p5_paired"
SOURCE = P5 / "week_02"
ORDERS = ("last_work", "last_research")


def rel(path):
    return path.relative_to(ROOT).as_posix()


def prepare():
    protocol = grid.read(OUT / "protocol.json")
    questions = protocol["questions"]
    assert set(questions) == {"work", "research"} and ROOT / protocol["source_branches"] == SOURCE
    assert all(not any(word in question for word in ("导师", "审稿人", "期刊")) for question in questions.values())
    base = grid.read(P5 / "base_manifest.json")["weeks"]["week_02"]
    original = ROOT / base["source_directory"]
    config = grid.read(original / "run.json")
    assert config["state_agent_version"] == 3 and config["agent_model"] == grid.MODEL
    old = grid.read(original / "scenario.json")
    files = [OUT / name for name in ("run.py", "protocol.json", "rubric.md")]
    files += [DOCTOR, Path(grid.__file__), original / "run.json", original / "scenario.json",
              P5 / "base_manifest.json", P5 / "gate_seal.json"]
    files += [P5 / "tools" / name for name in ("common.py", "reads.py", "writes.py")]
    files += sorted((ROOT / "backend/wiki_state").glob("*.py"))
    for name, expected in grid.read(P5 / "gate_seal.json")["sha256"].items():
        if name == "base_manifest.json" or name.startswith("week_02/"):
            assert grid.digest(P5 / name) == expected, name
            files.append(P5 / name)
    histories = {}
    branches = {}
    for order in ORDERS:
        branch = SOURCE / order
        scenario = grid.read(branch / "scenario.json")
        turns = scenario["turns"]
        assert turns[:32] == old["turns"] and turns[-2:] == base["branches"][order]["append_turns"]
        assert [turn["turn_id"] for turn in turns] == list(range(1, 35))
        assert scenario["static_seed_notes"] == old["static_seed_notes"] and len(old["static_seed_notes"]) == 20
        assert len({n["note_id"] for n in scenario["static_seed_notes"]}) == 20
        revisions = branch / "revisions"
        assert sorted(int(p.name) for p in revisions.iterdir() if p.is_dir() and p.name.isdecimal()) == list(range(35))
        for turn in turns:
            receipt = revisions / f'{turn["turn_id"]:08d}' / "turn.json"
            grid.verify_receipt(turn, grid.read(receipt))
            files.append(receipt)
        last = revisions / "00000034"
        active = grid.read(last / "state_store/shared_resource.json")["single_slots"]["current_active_domain"]["value"]
        assert active == order.removeprefix("last_") == turns[-1]["domain_hint"]
        assert turns[-1]["timestamp"] < protocol["timestamp"]
        for fact in protocol["facts"].values():
            turn_id = fact["turn"] if "turn" in fact else fact["turn_by_branch"][order]
            assert fact["quote"] in turns[turn_id - 1]["user"], (order, turn_id)
        histories[order] = turns
        branches[order] = {"source_revision": rel(last), "scenario": rel(branch / "scenario.json"),
                           "r34_tree_sha256": doctor.revision_hash(last), "current_active_domain": active,
                           "turns": len(turns), "seed_notes": len(scenario["static_seed_notes"]), "tail": turns[-2:]}
    def tail(order):
        return [(t["domain_hint"], t["user"], t["assistant"]) for t in histories[order][-2:]]
    assert tail("last_work") == list(reversed(tail("last_research")))
    assert [t["timestamp"] for t in histories["last_work"][-2:]] == [t["timestamp"] for t in histories["last_research"][-2:]]
    design = {"source":rel(SOURCE), "source_writer_version":3, "source_reader_version":3,
              "reader_version":4, "reader_factory":rel(Path(grid.__file__)) + "#new_state",
              "branches":branches, "questions":questions, "timestamp":protocol["timestamp"],
              "systems":grid.SYSTEMS, "settings":grid.SETTINGS, "cells":12}
    grid.save(OUT / "design.json", design)
    files.append(OUT / "design.json")
    grid.save(OUT / "manifest.json", {rel(p):grid.digest(p) for p in sorted(set(files))})
    return protocol, histories, old["static_seed_notes"]


class RecordedClient(grid.RecordedClient):
    """Resume a logged provider reply if execution stopped before validation or publication."""

    def _complete(self, messages, json_mode, *, stage, attempt):
        for reply_file in sorted(self.directory.glob(f"*_{stage}_reply.json"), reverse=True):
            request = grid.read(reply_file.with_name(reply_file.name.replace("_reply.json", "_request.json")))
            if request["messages"] == messages and request["attempt"] == attempt:
                reply = grid.read(reply_file)
                self.response_model = reply["model"]
                return reply["content"]
        return super()._complete(messages, json_mode, stage=stage, attempt=attempt)


def ask(key, protocol, turns, notes, order, question, system):
    cell = OUT / "cells" / order / question / system
    cell.mkdir(parents=True, exist_ok=True)
    with grid._write_lock(cell / ".query.lock"):
        if (cell / "answer.json").exists():
            return
        client = RecordedClient(key, cell)
        if system == "state":
            reader = grid.new_state(client, SOURCE / order)
            assert reader.engine.snapshot()["revision"] == 34
            reader.root = cell
        else:
            reader = (grid.RawChatAgent(client, cell) if system == "raw" else
                      grid.StaticAppendWikiAgent(client, cell, use_bm25=True, seed_notes=notes))
            for turn in turns:
                reader.ingest(turn)
        probe = {"timestamp":protocol["timestamp"], "query":protocol["questions"][question]}
        row = {"order":order, "question":question, "system":system, "agent":type(reader).__name__}
        try:
            answer = reader.answer(probe, trace_id=question) if system == "static" else reader.answer(probe)
        except grid.DeepSeekError as exc:
            if system != "state" or "本题已用尽一次格式校验重试" not in str(exc):
                raise
            row.update(status="validation_abstention", text="", reason=str(exc))
        else:
            assert isinstance(answer, str) and answer.strip()
            row.update(status="ok", text=answer)
        grid.save(cell / "answer.json", row)
        print(order, question, system, row["status"], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", action="store_true")
    mode.add_argument("--live", action="store_true")
    parser.add_argument("--direct", action="store_true", help="Connect without the local Windows proxy.")
    args = parser.parse_args()
    protocol, histories, notes = prepare()
    if args.prepare:
        print("Verified two sealed counselor r34 snapshots, 34 turns, 20 seeds and 12 planned queries.")
        return 0
    key = os.environ.get("DEEPSEEK_API_KEY") or getpass("DeepSeek token (hidden): ")
    if not args.direct:
        grid.use_windows_proxy()
    errors = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {pool.submit(ask, key, protocol, histories[o], notes, o, q, s):(o,q,s)
                for o, q, s in product(ORDERS, protocol["questions"], grid.SYSTEMS)}
        for job in as_completed(jobs):
            try:
                job.result()
            except Exception as exc:
                errors.append((*jobs[job], str(exc).replace(key, "[redacted]")))
    for row in errors:
        print(*row, file=sys.stderr, flush=True)
    if errors:
        return 1
    assert len(list((OUT / "cells").glob("*/*/*/answer.json"))) == 12
    prepare()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
