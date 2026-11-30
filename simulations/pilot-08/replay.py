"""Run a turn against a disposable copy of the demo Wiki and archive its receipt."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory, gettempdir

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from backend import app as wiki
from backend.migrate_v1_to_v2 import write_workspace_file


def action_input(args):
    if args.file:
        raw = args.file.read_text(encoding="utf-8-sig")
    elif args.action == "-":
        raw = sys.stdin.buffer.read().decode("utf-8-sig")
    elif args.action:
        raw = args.action
    else:
        raise ValueError("Specify action JSON, '-' for stdin, or --file PATH.")
    return json.loads(raw)


@contextmanager
def session_lock(path):
    key = hashlib.sha256(str(path.resolve()).encode()).hexdigest()
    with (Path(gettempdir()) / f"wiki-pilot-{key}.lock").open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def call(client, method, path, payload=None):
    response = client.open(path, method=method, json=payload)
    if not 200 <= response.status_code < 300:
        raise ValueError(f"{method} {path} returned {response.status_code}: {response.json}")
    return response.status_code, response.get_json()


def prepare(client, initial):
    ids = {}
    for title, summary in initial.items():
        _, created = call(client, "POST", "/api/nodes", {
            "type": "R", "title": title, "summary": summary,
        })
        ids[title] = created["node"]["id"]
    return ids


def snapshot(client, ids):
    _, workspace = call(client, "GET", "/api/workspace")
    nodes = {node["id"]: node for node in workspace["nodes"]}
    return {role: nodes[node_id]["summary"] for role, node_id in ids.items()}


def visible_roles(ids, arm, channel):
    if channel is not None and channel not in ids:
        raise ValueError(f"Unknown channel in script: {channel!r}")
    return list(ids) if arm == "mixed" or channel is None else [channel]


def prompt(case, arm, history, state):
    index = len(history)
    if index == len(case["turns"]):
        return {"complete": True, "turns": index}
    turn = case["turns"][index]
    channel = turn["channel"] if arm == "split" else None
    visible = visible_roles(state, arm, turn["channel"])
    dialogue = [
        {"user": event["message"], "assistant": event["action"]["reply"]}
        for event in history
        if arm == "mixed" or event["channel"] == channel
    ]
    return {"turn": index + 1, "channel": channel, "wiki": {
        role: state[role] for role in visible
    }, "history": dialogue, "message": turn["message"]}


def issue(client, ids, arm, number, turn, action):
    if not isinstance(action, dict) or set(action) != {"writes", "reply"}:
        raise ValueError("Action must contain exactly 'writes' and 'reply'.")
    if not isinstance(action["reply"], str) or not action["reply"].strip():
        raise ValueError("Provide a nonempty reply.")
    writes = action["writes"]
    visible = visible_roles(ids, arm, turn["channel"])
    if not isinstance(writes, dict) or not set(writes).issubset(visible):
        raise ValueError("writes must map visible Wiki titles to notes.")
    if any(not isinstance(value, str) or not value.strip() for value in writes.values()):
        raise ValueError("Every note must be nonempty.")
    before = snapshot(client, ids)
    receipts = []
    for role, line in writes.items():
        node_id = ids[role]
        endpoint = f"/api/nodes/{node_id}"
        summary = "\n".join(filter(None, (before[role], line)))
        code, result = call(client, "PUT", endpoint, {"summary": summary})
        receipts.append({"method": "PUT", "path": endpoint, "status": code,
                         "role": role, "node": result["node"]})
    return {"turn": number, "message": turn["message"],
            "channel": turn["channel"] if arm == "split" else None,
            "before": before, "action": action, "receipts": receipts,
            "after": snapshot(client, ids)}


def run(args, cases):
    case = cases[args.case]
    path = HERE / "logs" / f"{args.case}-{args.arm}.json"
    with session_lock(path), TemporaryDirectory(prefix="role-wiki-") as temporary:
        wiki.WORKSPACE_PATH = Path(temporary) / "isolated.json"
        client = wiki.app.test_client()
        ids = prepare(client, case["roles"])
        digest = hashlib.sha256(json.dumps(case, ensure_ascii=False,
                                           separators=(",", ":")).encode()).hexdigest()
        header = {"case": args.case, "arm": args.arm, "script_sha256": digest,
                  "wiki_nodes": ids, "initial": snapshot(client, ids)}
        if not path.exists():
            if args.command not in {"start", "archive"}:
                raise ValueError("Start the session before performing this operation.")
            log = {**header, "events": []}
            write_workspace_file(path, log)
        else:
            log = json.loads(path.read_text(encoding="utf-8"))
        if any(log.get(key) != value for key, value in header.items()):
            raise ValueError(f"Script or initial Wiki differs from archive: {path.name}")
        history = log["events"]
        turns = case["turns"]
        if len(history) > len(turns):
            raise ValueError(f"More events than turns: {path.name}")
        for index, event in enumerate(history):
            regenerated = issue(client, ids, args.arm, index + 1, turns[index], event["action"])
            if regenerated != event:
                raise ValueError(f"Receipt or snapshot mismatch at {path.name} turn {index + 1}")
        index = len(history)
        if args.command == "archive":
            windows = ["mixed"] if args.arm == "mixed" else ["work", "study"]
            records = []
            for window in windows:
                source = HERE / "decisions" / f"{args.case}-{window}.json"
                records.extend(json.loads(source.read_text(encoding="utf-8")))
            records.sort(key=lambda r: r["turn"])
            if [r["turn"] for r in records] != list(range(1, len(turns) + 1)):
                raise ValueError("Missing or repeated decision")
            for offset, (decision, turn) in enumerate(zip(records, turns)):
                if decision["message"] != turn["message"]:
                    raise ValueError("Observed user message differs from script")
                result = history[offset] if offset < index else issue(
                    client, ids, args.arm, offset + 1, turn, decision["action"])
                visible = visible_roles(ids, args.arm, turn["channel"])
                for field in ["before", "after"]:
                    observed = {role: result[field][role] for role in visible}
                    if decision[field] != observed:
                        raise ValueError(f"Actor Wiki differs from replay at {path.name} turn {offset+1}")
                if result["action"] != decision["action"]:
                    raise ValueError("Archived action differs from original decision")
                if offset >= index:
                    history.append(result)
            write_workspace_file(path, log)
            return {"archived": path.name, "turns": len(history)}
        if args.command == "verify":
            if index != len(turns):
                raise ValueError(f"Incomplete: {path.name} ({index}/{len(turns)} turns)")
            return {"verified": path.name, "turns": index,
                    "puts": sum(len(event["receipts"]) for event in history)}
        if args.command == "act":
            if index == len(turns):
                raise ValueError("This session is already complete.")
            if args.turn is not None and args.turn != index + 1:
                raise ValueError(f"Expected turn {index + 1}.")
            event = issue(client, ids, args.arm, index + 1, turns[index], action_input(args))
            history.append(event)
            write_workspace_file(path, log)
        return prompt(case, args.arm, history, snapshot(client, ids))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ["start", "act", "inspect"]:
        child = commands.add_parser(command)
        child.add_argument("case", choices=["campus", "company"])
        child.add_argument("arm", choices=["mixed", "split"])
        if command == "act":
            inputs = child.add_mutually_exclusive_group(required=True)
            inputs.add_argument("action", nargs="?")
            inputs.add_argument("--file", type=Path)
            child.add_argument("--turn", type=int, help="Reject stale or duplicate submissions")
    commands.add_parser("verify")
    commands.add_parser("archive")
    args = parser.parse_args()
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8-sig"))
    if args.command in {"verify", "archive"}:
        result = []
        for name in cases:
            for arm in ("mixed", "split"):
                args.case, args.arm = name, arm
                result.append(run(args, cases))
    else:
        result = run(args, cases)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
