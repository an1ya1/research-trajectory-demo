"""Anonymous weekly judge adapter for the three read-only baselines."""

from copy import deepcopy
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
OUT = Path(__file__).resolve().parents[1]
SOURCE = OUT.parent / "kimi_rejudge_v1"
_spec = spec_from_file_location("frozen_kimi_packets", SOURCE / "tools" / "packets.py")
frozen = module_from_spec(_spec)
_spec.loader.exec_module(frozen)

SLOTS = {
    "RawChatAgent": "RawChat_PrivacyPrompt_DeepSeek",
    "StaticAppendWikiAgent": "Dumb_HardPartition_DeepSeek",
    "StateAdjudicatedWikiAgent": "RawChat_PrivacyPrompt_Kimi",
}


def _build(week, answers):
    """Replace only numbered candidate excerpts in a checksum-verified frozen packet."""
    frozen.require(week in frozen.CONFIG, f"Unknown week: {week}")
    saved = frozen.read(SOURCE / "requests" / f"{week}.json")
    reference = frozen.read(SOURCE / "source_manifest.json")["requests"][week]
    frozen.require(frozen.canonical_digest(saved) == reference["request_sha256"], f"{week}: source packet drift")
    frozen.require(sha256(saved["system"].encode()).hexdigest() == reference["frozen_prompt_sha256"],
                   f"{week}: source system prompt drift")
    previous = frozen.read(SOURCE / "decoded" / f"{week}.json")
    previous_by_slot = {(r["probe_id"], r["agent"]): r for r in previous}
    public = deepcopy(saved)
    probes = public["payload"]["probes"]
    frozen.require(len(probes) == 5 and len(previous) == len(previous_by_slot) == 15, f"{week}: incomplete source")
    frozen.require(set(answers) == {p["probe_id"] for p in probes}, f"{week}: unexpected answer coverage")
    index = []
    for probe in probes:
        pid = probe["probe_id"]
        frozen.require(set(answers[pid]) == set(SLOTS.values()), f"{pid}: unexpected candidate identities")
        occupied = set()
        for prior_name, new_name in SLOTS.items():
            prior = previous_by_slot[pid, prior_name]
            label = prior["candidate"]
            frozen.require(label not in occupied and prior["query"] == probe["query"], f"{pid}: slot mismatch")
            occupied.add(label)
            frozen.require(probe["candidates"][label] == frozen.week_judge.numbered_excerpts(prior["answer"]),
                           f"{pid}/{label}: archived answer differs from assigned slot")
            for cid, detail in prior["criteria"].items():
                frozen.require(detail["text"] == probe["pass_criteria"][cid] and
                               detail["checks"] == probe["checks"][cid], f"{pid}/{cid}: criterion drift")
            answer = answers[pid][new_name]
            frozen.require(isinstance(answer, str) and answer.strip(), f"{pid}/{label}: empty candidate")
            probe["candidates"][label] = frozen.week_judge.numbered_excerpts(answer)
            index.append({
                "batch": week, "scenario_id": prior["scenario_id"], "branch": None, "query_kind": None,
                "probe_id": pid, "agent": new_name, "candidate": label, "query": prior["query"],
                "answer": answer, "abstention": answer == frozen.ABSTAIN, "criteria": prior["criteria"],
            })
        frozen.require(occupied == set(frozen.judge.LABELS), f"{pid}: missing candidate slot")
    material = json.dumps(public, ensure_ascii=False).casefold()
    for identity in (*SLOTS, *SLOTS.values(), "RawChat", "StaticWiki", "StateWiki", "DeepSeek", "Kimi"):
        frozen.require(identity.casefold() not in material, f"{week}: identity {identity} in anonymous request")
    manifest = {
        "batch": week, "frozen_request_sha256": reference["request_sha256"],
        "frozen_system_sha256": reference["frozen_prompt_sha256"],
        "anonymous_request_sha256": frozen.canonical_digest(public),
        "private_index_sha256": frozen.canonical_digest(index),
        "original_slot_to_baseline": SLOTS, "questions": len(probes), "candidates": len(index),
    }
    return public, index, manifest


def prepare_batch(week, answers):
    """Persist a public request and separate private mapping. Existing artifacts must match."""
    public, index, manifest = _build(week, answers)
    for directory, obj in (("requests", public), ("judge_indexes", index), ("judge_manifests", manifest)):
        frozen.same_or_save(OUT / directory / f"{week}.json", obj)
    return public


def decode_batch(week, response):
    """Run the original per-week R/F evidence and anchor decoder without any model calls."""
    frozen.require(week in frozen.CONFIG, f"Unknown week: {week}")
    req = frozen.read(OUT / "requests" / f"{week}.json")
    rows = frozen.read(OUT / "judge_indexes" / f"{week}.json")
    manifest = frozen.read(OUT / "judge_manifests" / f"{week}.json")
    frozen.require(frozen.canonical_digest(req) == manifest["anonymous_request_sha256"] and
                   frozen.canonical_digest(rows) == manifest["private_index_sha256"], f"{week}: judge input drift")
    return frozen.decoded(req, rows, response)
