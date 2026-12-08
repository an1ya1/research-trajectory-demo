"""Rebuild the eight shared histories offline from archived write responses alone."""
from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
import socket
from tempfile import TemporaryDirectory
from unittest.mock import patch

from experiment import HERE, OUT, WriteClient, atomic_json, cases, digest, freeze, old, read, turns


class ReplayUnavailable(RuntimeError):
    pass


def blocked(*args, **kwargs):
    raise ReplayUnavailable("Offline replay forbids transport and fallback on a missing receipt")


def copy_receipts(keys, sandbox):
    copied = {}
    for prefix in keys:
        archive = OUT / "write_receipts" / prefix
        for src in sorted(archive.rglob("*.json")):
            rel = src.relative_to(OUT / "write_receipts")
            dst = sandbox / "write_receipts" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            copyfile(src, dst)
            if src.read_bytes() != dst.read_bytes():
                raise ValueError(f"Receipt copy mismatch: {rel}")
            row = read(dst)
            stage = row["stage"]
            endpoint = {"extract": old.QWEN_URL, "adjudicate": old.URL}[stage]
            key = digest({"url": endpoint, "body": row["request"]})
            if key != row["request_sha256"] or endpoint != row["endpoint"]:
                raise ValueError(f"Invalid receipt request digest or endpoint: {rel}")
            copied[row["request_id"]] = {"path": rel.as_posix(), "record_digest": digest(row)}
    return copied


def replay_story(story, sandbox):
    source = {"persona": story["persona"], "turns": turns(story)}
    keys = [digest({**source, "turns": source["turns"][:n]}) for n in (1, 2)]
    failures = [OUT / "failed_prefixes" / (k + ".json") for k in keys]
    expected_failure = next((f for f in failures if f.is_file()), None)
    expected_file = expected_failure or OUT / "states" / (keys[-1] + ".json")
    expected = read(expected_file)
    archived = copy_receipts(keys, sandbox)
    requested, hits = [], []
    # Preserve the original model selection. No real credential is read or passed.
    client = WriteClient("offline", old.MODEL, run_dir=sandbox, qwen_extract_key="offline")
    request_once = client.request_once

    def exact_request(body, stage, attempt):
        endpoint = {"extract": old.QWEN_URL, "adjudicate": old.URL}[stage]
        key = digest({"url": endpoint, "body": body})
        req = {"prefix": client.journal_dir.name, "stage": stage, "attempt": attempt, "hash": key}
        requested.append(req)
        row = request_once(body, stage, attempt)
        saved = archived.get(row["request_id"])
        if (not saved or saved["record_digest"] != digest(row) or row["request_sha256"] != key
                or row["request"] != body or row["attempt"] != attempt or row["stage"] != stage):
            raise ReplayUnavailable(f"Response does not match the requested receipt: {key}")
        hits.append(row["request_id"])
        return row

    result = {"story": story["id"], "prefix_keys": keys, "original": expected if expected_failure
              else {"state_sha256": digest(expected), "revision": expected["revision"]},
              "archived_receipts": len(archived), "requested": requested}
    try:
        with ExitStack() as guards:
            guards.enter_context(patch.object(client, "request_once", exact_request))
            # WriteClient reads and validates cached receipts before this fallback.
            guards.enter_context(patch.object(old.PrefixClient, "request_once", blocked))
            guards.enter_context(patch.object(client.opener, "open", blocked))
            guards.enter_context(patch.object(socket, "getaddrinfo", blocked))
            guards.enter_context(patch.object(socket.socket, "connect", blocked))
            guards.enter_context(patch.object(socket.socket, "connect_ex", blocked))
            state, key, error = old.write_state(source, client, sandbox)
        actual = error if error else {"state_sha256": digest(state), "revision": state["revision"]}
        actual_dir = "failed_prefixes" if error else "states"
        actual_file = sandbox / actual_dir / (key + ".json")
        byte_match = expected_file.read_bytes() == actual_file.read_bytes()
        result.update(replay=actual, same_outcome=actual == result["original"],
                      identical_file_bytes=byte_match, replay_key=key)
    except ReplayUnavailable as exc:
        result.update(replay={"unavailable": str(exc)}, same_outcome=False, identical_file_bytes=False)
    result["verified_receipt_hits"] = len(hits)
    result["used_all_original_receipts"] = Counter(hits) == Counter(archived.keys())
    result["exact_reproduction"] = (result["same_outcome"] and result["identical_file_bytes"]
                                     and result["used_all_original_receipts"])
    return result


def main():
    freeze()
    results = []
    for story in cases():
        with TemporaryDirectory(prefix="prefix-replay-") as temp:
            results.append(replay_story(story, Path(temp)))
    report = {"input": "Frozen two-turn histories; only archived write_receipts copied to new per-story temporary directories",
              "scope": "Replay of archived responses with original write pipeline; no model resampling",
              "freeze_file_sha256": sha256((HERE / "freeze.json").read_bytes()).hexdigest(),
              "stories": len(results), "exact_reproductions": sum(r["exact_reproduction"] for r in results),
              "verified_receipt_hits": sum(r["verified_receipt_hits"] for r in results),
              "details": results}
    atomic_json(HERE / "前缀回放.json", report)
    for r in results:
        print(r["story"], r["exact_reproduction"], r["verified_receipt_hits"], flush=True)
    if report["exact_reproductions"] != report["stories"]:
        raise SystemExit("Some prefixes did not reproduce exactly; see the per-story report")


if __name__ == "__main__":
    main()
