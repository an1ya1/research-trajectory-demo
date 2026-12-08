"""Offline receipt, intervention, native-validation and denominator checks for the retry experiment."""
from collections import Counter, defaultdict
import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from run import ARMS, B15, CASES, OUT, ROOT, STRUCTURE, SUFFIX, assess, case_inputs, describe, grid, packet, rel, retry_packet
from backend.wiki_state.deepseek_client import parse_json_object


class ValidatorCaptured(Exception):
    pass


def native_check(case, payload):
    """Obtain the real answer-check closure after replaying the reader's upstream stages."""
    if case == "B15":
        cp, = (B15 / "read_checkpoints").glob("*.json")
        stages = grid.read(cp)["stages"]
        snapshot = grid.new_state(None, grid.branch_path("running", "last_work") / "state").engine.snapshot()
    else:
        stages = {"route":{"target_domain":"research", "resource_scope":"recovery", "premise_references":[]}}
        snapshot = grid.read(OUT / "fixtures" / (case + ".json"))["snapshot"]

    class Capture:
        model = grid.MODEL

        def json(self, system, projected, *, validate):
            if projected["stage"] != "answer":
                answer = stages[projected["stage"]]
                validate(answer)
                return answer
            assert payload == projected
            assert packet(payload)["messages"][0]["content"] == system + SUFFIX
            self.check = validate
            raise ValidatorCaptured

    with TemporaryDirectory() as directory:
        client = Capture()
        agent = grid.new_state(client, Path(directory))
        agent.engine = SimpleNamespace(snapshot=lambda:snapshot)
        try:
            agent.answer({"timestamp":payload["timestamp"], "query":payload["user_query"]})
        except ValidatorCaptured:
            return client.check
        raise AssertionError("Native answer validator not reached.")


def native_error(check, content):
    try:
        check(parse_json_object(content))
    except ValueError as exc:
        return str(exc)
    return None


def response(source, expected):
    for name, spec in source.items():
        assert name in ("request", "reply", "usage")
        assert describe(ROOT / spec["path"]) == spec
    assert set(source) == {"request", "reply", "usage"}
    assert grid.read(ROOT / source["request"]["path"]) == expected
    assert grid.read(ROOT / source["usage"]["path"])["http_status"] == 200
    reply = grid.read(ROOT / source["reply"]["path"])
    assert reply["model"] in (grid.MODEL, "deepseek-v4-flash")
    return reply["content"]


def audit(cases):
    all_receipts = set()
    rows = []
    starts = []
    samples = defaultdict(list)
    for f, expected in grid.read(OUT / "method_manifest.json").items():
        assert grid.digest(ROOT / f) == expected
    if any(c != "B15" for c in cases):
        for f, expected in grid.read(OUT / "fixtures/freeze.json").items():
            assert grid.digest(OUT / f) == expected
    for case in cases:
        payload, records, draft, draft_ref = case_inputs(case)
        initial_packet = packet(payload)
        check = native_check(case, payload)
        if case != "B15":
            fixture = grid.read(OUT / "fixtures" / (case + ".json"))
            assert initial_packet["messages"][0]["content"] == fixture["base_system"] + SUFFIX
        strata = ("archived",) if case == "B15" else ("challenge", "natural")
        for stratum in strata:
            base = OUT / "cells" / case / stratum
            initial = grid.read(base / "initial.json")
            if stratum == "natural":
                assert grid.read(base / "initial_call/packet.json") == initial_packet
                draft = response(initial["source"], initial_packet)
                all_receipts.add(initial["source"]["usage"]["path"])
            else:
                assert initial["source"] == draft_ref
                if case == "B15":
                    assert response(draft_ref, initial_packet) == draft
            txt, error = assess(draft, records, payload)
            assert error == native_error(check, draft)
            assert (initial["initial_text"], initial["initial_error"], initial["eligible"]) == (txt, error, error in STRUCTURE)
            starts.append({"case":case, "stratum":stratum, "error":error, "eligible":initial["eligible"]})
            if not initial["eligible"]:
                assert not any((base / arm / "result.json").exists() for arm in ARMS)
                continue
            for arm in ARMS:
                group = base / arm
                result = grid.read(group / "result.json")
                req = grid.read(group / "packet.json")
                assert req == retry_packet(initial_packet, draft, error, arm)
                assert req["messages"][:2] == grid.read(base / "native/packet.json")["messages"]
                if arm != "native":
                    assert req["messages"][2] == {"role":"assistant","content":draft}
                actual = response(result["retry_source"], req)
                all_receipts.add(result["retry_source"]["usage"]["path"])
                request_id = hashlib.sha256(json.dumps(req, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
                samples[request_id].append({"case":case, "stratum":stratum, "arm":arm,
                                            "receipt":result["retry_source"]["usage"]["path"]})
                actual_text, actual_error = assess(actual, records, payload)
                assert actual_error == native_error(check, actual)
                assert all(result[k] == v for k,v in initial.items())
                assert (result["retry_text"], result["validation_error"], result["delivered"]) == (
                    actual_text, actual_error, actual_error is None)
                rows.append({"case":case,"stratum":stratum,"arm":arm,"delivered":result["delivered"],
                             "result":describe(group / "result.json")})
            visible = grid.read(base / "visible_rewrite/packet.json")["messages"]
            preserved = grid.read(base / "preserve/packet.json")["messages"]
            assert visible[:-1] == preserved[:-1] and visible[-1] != preserved[-1]
    usages = [p for case in cases for p in (OUT / "cells" / case).rglob("*_answer_usage.json")]
    counters = Counter(grid.read(p)["http_status"] for p in usages)
    assert {rel(p) for p in usages if grid.read(p)["http_status"] == 200} == {
        p for p in all_receipts if p.startswith(rel(OUT) + "/cells/")}
    counts = {}
    for group in ("archived", "challenge", "natural"):
        initial_rows = [r for r in starts if r["stratum"] == group]
        counts[group] = {"initials":len(initial_rows), "eligible":sum(r["eligible"] for r in initial_rows),
                         "delivered_by_arm":{a:sum(r["delivered"] for r in rows if r["stratum"] == group and r["arm"] == a)
                                             for a in ARMS}}
    return {"cases":list(cases), "starts":starts, "retries":rows, "by_stratum":counts,
            "stages_with_identical_retry_packets":[v for v in samples.values() if len(v)>1],
            "new_http_receipts_by_status":{str(k):v for k,v in counters.items()}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", nargs="+", choices=CASES, default=CASES)
    args = parser.parse_args()
    result = audit(args.cases)
    if tuple(args.cases) == CASES:
        grid.save(OUT / "verification.json", result)
    print(json.dumps({"initials":len(result["starts"]), "retries":len(result["retries"]),
                      "new_http":result["new_http_receipts_by_status"]}, ensure_ascii=False))
