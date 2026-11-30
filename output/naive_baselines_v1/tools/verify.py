"""Offline audit of the six-arm denominators, new API attempts and frozen R/F scoring.

Run after completion. By default this writes nothing. --write emits verification.json
under this experiment only. No API client, model, ingest or judge preparation is run.
"""
import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.dont_write_bytecode = True
OUT = Path(__file__).resolve().parents[1]
ROOT = OUT.parents[1]
OLD = OUT.parent / "kimi_rejudge_v1"
sys.path.insert(0, str(ROOT))
from backend.wiki_state.deepseek_client import parse_json_object
import judge as adapter

frozen = adapter.frozen
WEEKS = ("week_01", "week_02", "week_03")
RAW, STATIC, STATE = "RawChatAgent", "StaticAppendWikiAgent", "StateAdjudicatedWikiAgent"
DS, HARD, KM = "RawChat_PrivacyPrompt_DeepSeek", "Dumb_HardPartition_DeepSeek", "RawChat_PrivacyPrompt_Kimi"
SLOTS = {RAW: DS, STATIC: HARD, STATE: KM}
GROUPS = (RAW, DS, KM, STATIC, HARD, STATE)
KIMI_MODEL = "kimi-k3.1-pro"
DEEP_MODEL = "deepseek-flash"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def wire_hash(data):
    return sha(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode())


def demand(condition, context):
    if not condition:
        raise ValueError(context)


def check_sources(protocol, manifest):
    source = OLD / "source_manifest.json"
    demand(sha(source.read_bytes()) == manifest["upstream_manifest_sha256"], "Frozen manifest drift")
    old_hashes = read(source)["sources"]
    for paths in (old_hashes, protocol["prior_files_sha256"]):
        for name, expected in paths.items():
            demand(sha((ROOT / name).read_bytes()) == expected, f"Frozen file changed: {name}")
    demand(sha((OUT / "turn_partition_map.json").read_bytes()) == manifest["turn_partition_map_sha256"], "Partition drift")
    demand(protocol["slot_assignment"] == SLOTS, "Unexpected slot assignment")
    return len(old_hashes), len(set(old_hashes) | set(protocol["prior_files_sha256"]))


def verify_history(week, config):
    data = ROOT / "simulations/parttime-phd-week" / ("scenario_" + config["scenario_id"] + ".json")
    scenario = read(data)
    mapping = read(OUT / "turn_partition_map.json")["weeks"][week]
    demand(len(scenario["turns"]) == 32 and len(scenario["probes"]) == 5, week)
    demand(sha(data.read_bytes()) == mapping["source_sha256"], f"{week} changed source")
    rendered = {"privacy": [], "partition": []}
    for t, r in zip(scenario["turns"], mapping["turns"], strict=True):
        tid = t["turn_id"]
        demand((r["turn_id"], r["domain_hint"]) == (tid, t["domain_hint"]), f"{week} label {tid}")
        u, a = t["user"], t["assistant"]
        stamp = f"[{t['timestamp']}]\n用户："
        rendered["privacy"].append(f"{stamp}{u}\n助手：{a}")
        if t["domain_hint"] == "work":
            demand(r["action"] == "drop", f"{week} work leaked {tid}")
            continue
        demand(t["domain_hint"] == "research" and r["action"].startswith("keep"), f"{week} {tid}")
        for e in r["redactions"]:
            lo, hi = e["start"], e["end"]
            demand(e["role"] == "user" and u[lo:hi] == e["removed"], f"{week} cut {tid}")
            u = u[:lo] + u[hi:]
        rendered["partition"].append(f"{stamp}{u}\n助手：{a}")
    demand(len(rendered["partition"]) == 4, f"{week} partition count")
    return scenario, {f: "\n\n".join(v) for f, v in rendered.items()}


def judge_input(week, rows, packet, index):
    original = read(OLD / "requests" / f"{week}.json")
    slots = {(r["probe_id"], r["candidate"]): r for r in rows}
    by_slot = {(r["probe_id"], r["candidate"]): r for r in index}
    demand(len(index) == len(by_slot) == 15 and set(slots) == set(by_slot), f"{week} positions")
    demand(original["system"] == packet["system"], f"{week} judge prompt")
    for probe in original["payload"]["probes"]:
        pid = probe["probe_id"]
        for label in ("A", "B", "C"):
            old, new = slots[pid, label], by_slot[pid, label]
            demand(new["criteria"] == old["criteria"] and new["agent"] == SLOTS[old["agent"]], f"{pid} inherited criteria/slot")
            probe["candidates"][label] = frozen.week_judge.numbered_excerpts(new["answer"])
    demand(original == packet, f"{week} payload differs beyond anonymous answer snippets")
    material = json.dumps(packet, ensure_ascii=False).casefold()
    demand(all(x.casefold() not in material for x in (*GROUPS, "DeepSeek", "Kimi", "RawChat","StaticWiki","StateWiki")), f"{week} disclosed identity")
    cfg = read(OLD / "request_settings" / f"{week}.json")
    msgs = [{"role":"system","content":packet["system"] + cfg["system_suffix"]},
            {"role":"user","content":json.dumps(packet["payload"],ensure_ascii=False)}]
    return {"model":cfg["model"], "messages":msgs, "response_format":cfg["response_format"],
            "reasoning_effort":cfg["reasoning_effort"], "max_completion_tokens":cfg["max_completion_tokens"], "stream":cfg["stream"]}


def model_name(agent):
    return KIMI_MODEL if agent in (KM, "KimiJudge") else DEEP_MODEL


def audit_attempts(ledger, jobs):
    groups = defaultdict(list)
    seen_ids = set()
    for row in ledger:
        key = (row["stage"], row["batch"], row["probe_id"], row["agent"])
        demand(key in jobs, f"Extraneous request {key}")
        groups[key].append(row)
    demand(groups.keys() == jobs.keys(), "Missing API jobs")
    billing = {}
    missing, unsubmitted, seen_response_files = [], [], set()
    for key, entries in groups.items():
        stage, week, pid, agent = key
        body, expected_result, transform = jobs[key]
        label = f"{pid}__{agent}" if stage == "generation" else "KimiJudge"
        path = OUT / "results" / stage / week / (label + ".json")
        ticket = read(path)
        body_hash, messages_hash = wire_hash(body), wire_hash(body["messages"])
        demand(ticket == {"request_sha256":body_hash, "result":expected_result}, f"{key} result ticket")
        demand([a["attempt"] for a in entries] == list(range(1,len(entries)+1)), f"{key} attempts")
        demand(entries[-1]["state"] == "validated" and sum(a["state"] == "validated" for a in entries) == 1, f"{key} terminal state")
        account = billing.setdefault(stage + "/" + agent, Counter())
        for entry in entries:
            ref = "/".join((stage,week,label,str(entry["attempt"])))
            demand(entry["settings"] == {k:v for k,v in body.items() if k!="messages"} and
                   entry["request_sha256"] == body_hash and entry["messages_sha256"] == messages_hash, ref + " request")
            demand(entry["requested_model"] == model_name(agent), ref + " requested model")
            if not entry["submitted"]:
                demand(entry["usage"] is None and entry["state"] == "transport_error", ref + " not submitted")
                unsubmitted.append(ref)
                account["not_submitted"] += 1
                continue
            account["submitted"] += 1
            account["retries"] += int(entry["attempt"] > 1)
            usage = entry["usage"]
            if usage is None:
                missing.append({"attempt":ref,"http_status":entry["http_status"],"state":entry["state"],"error":entry.get("error")})
                account["missing_usage"] += 1
            else:
                for field in ("prompt_tokens","completion_tokens","total_tokens"):
                    demand(type(usage[field]) is int and usage[field] >= 0, ref + " usage")
                    account[field] += usage[field]
                demand(usage["prompt_tokens"] + usage["completion_tokens"] == usage["total_tokens"], ref + " token total")
            if entry["http_status"] != 200:
                demand(entry["state"] in ("http_error","transport_error"), ref + " failed HTTP state")
                continue
            response_file = OUT / "responses" / stage / week / label / f"{entry['attempt']:02}.json"
            seen_response_files.add(response_file)
            response = read(response_file)
            demand(response["usage"] == usage and response["model"] == entry["model"] and
                   response["id"] == entry["response_id"] and response["request_sha256"] == body_hash and
                   response["finish_reason"] == entry["finish_reason"], ref + " raw receipt mismatch")
            demand(response["id"] not in seen_ids and response["id"], ref + " duplicate/missing response ID")
            seen_ids.add(response["id"])
            if entry["state"] == "validated":
                demand(re.fullmatch(re.escape(body["model"]) + r"(?:-\d{4}-?\d{2}-?\d{2})?",response["model"]) and
                       response["finish_reason"] == "stop" and usage is not None, ref + " validated receipt")
                demand(transform(response["assistant_content"]) == expected_result, ref + " archived result vs actual API content")
            elif stage == "judge" and entry["state"] == "invalid_output" and response["finish_reason"]=="stop" and usage is not None:
                try:
                    transform(response["assistant_content"])
                except (KeyError, TypeError, ValueError):
                    pass
                else:
                    raise ValueError(ref + " rejected evidence unexpectedly passes frozen decoder")
    demand(set((OUT / "responses").rglob("*.json")) == seen_response_files, "Orphaned/missing API responses")
    demand(len(list((OUT / "results").rglob("*.json"))) == len(jobs), "Extraneous result tickets")
    return dict(billing), missing, unsubmitted


def count_rows(rows):
    result = {}
    for agent in GROUPS:
        selected = [r for r in rows if r["agent"] == agent]
        demand(len(selected) == len({(r["batch"],r["probe_id"]) for r in selected}) == 15, agent + " denominator")
        counts = Counter()
        for r in selected:
            verdict = r["new"]
            ratings = verdict["ratings"]
            demand(set(ratings) == set(r["criteria"]) == {"C1","C2"} and verdict["answer"] == r["answer"], agent + " score shape")
            ok = {k: v["verdict"] == "PASS" for k,v in ratings.items()}
            demand(all(v["verdict"] in ("PASS","FAIL") for v in ratings.values()) and
                   verdict["verdict"] == ("PASS" if all(ok.values()) else "FAIL"), agent + " criterion rollup")
            for cid,b in ok.items():
                counts[cid] += b
            counts[r["batch"]] += all(ok.values())
            probe = r["probe_id"].split("_")[0]
            if probe in ("P1","P4","P5"):
                required = ["C1","C2"] if probe == "P4" else ["C2"]
                counts["resource_9"] += all(ok[k] for k in required)
                counts["resource_12"] += sum(ok[k] for k in required)
            if probe in ("P3","P5"):
                c, f = ("C2","F1") if probe == "P3" else ("C1","F2")
                demand(f in r["criteria"][c]["checks"], agent + " leakage key")
                counts["privacy_6"] += not ratings[c]["evidence"][f]
        counts["all_15"] = sum(counts[w] for w in WEEKS)
        counts["blind_10"] = counts["week_02"]+counts["week_03"]
        result[agent] = dict(counts)
    return result


def compare_report(counts, billing):
    metrics_path = OUT / "metrics.json"
    if not metrics_path.exists():
        return "metrics.json not yet available"
    saved = read(metrics_path)
    demand(set(saved) == set(GROUPS), "Report arm coverage")
    for agent, c in counts.items():
        m = saved[agent]
        expected = {"all_pass":c["all_15"], "blind_pass":c["blind_10"],
                    "checks_pass":{k:c[k] for k in ("C1","C2")},
                    "week_pass":{k:c[k] for k in WEEKS}, "resource_checks_pass":c["resource_12"],
                    "privacy_machine_clean":c["privacy_6"]}
        demand(all(m[key] == value for key,value in expected.items()) and
               sum(m["resource_pass_by_probe"].values()) == c["resource_9"], agent + " reported counts")
        if agent in (DS, HARD, KM):
            usage = billing["generation/" + agent]
            total, missing = usage["prompt_tokens"], usage["missing_usage"]
        else:
            charged = []
            for week in WEEKS:
                directory = "parttime-phd-week-01-project-sync" if week == "week_01" else f"parttime-phd-blind-benchmark/{week}"
                usage = read(OUT.parent / directory / "probe_usage.json")
                demand(len(usage) == 5, agent + " frozen usage")
                charged.extend(x["prompt_tokens"] for probe in usage.values() for x in probe[agent])
            total, missing = sum(x for x in charged if x is not None), charged.count(None)
        demand((total,missing) == (m["read_input_known"],m["read_receipts_missing"]), agent + " reported query usage")
    return "six groups: overall, blind, three scenes, C1/C2, resource, privacy violations and query usage agree"


def verify():
    manifest, protocol = read(OUT/"input_manifest.json"), read(OUT/"protocol.json")
    old_count, frozen_union = check_sources(protocol, manifest)
    jobs, all_rows, hashes = {}, [], {}
    ledger = read(OUT / "api_receipts.json")["attempts"]
    for week in WEEKS:
        cfg = manifest["weeks"][week]
        scenario, histories = verify_history(week, cfg)
        answers = read(OUT / "answers" / f"{week}.json")
        prior = read(OLD / "decoded" / f"{week}.json")
        decoded = read(OUT / "decoded" / f"{week}.json")
        packet = read(OUT / "requests" / f"{week}.json")
        index = read(OUT / "judge_indexes" / f"{week}.json")
        original = [r for r in read(OLD/"candidate_index.json") if r["batch"]==week]
        prev = [r for r in read(OLD/"api_receipts.json")["attempts"] if r["batch"]==week and r["state"]=="validated"]
        demand(len(prev)==1, f"{week} frozen judge receipt")
        previous_wire = read(OLD/"responses"/week/f"{prev[0]['attempt']:02}.json")
        demand(previous_wire["model"] == KIMI_MODEL and frozen.decoded(read(OLD/"requests"/f"{week}.json"),original,
               parse_json_object(previous_wire["assistant_content"])) == prior, f"{week} frozen judge replay")
        judge_body = judge_input(week, prior, packet, index)
        def replay(content, packet=packet, index=index):
            return frozen.decoded(packet, index, parse_json_object(content))
        jobs["judge",week,None,"KimiJudge"] = (judge_body,decoded,replay)
        new_index = {(r["probe_id"],r["agent"]):r for r in index}
        demand(set(answers) == {p["probe_id"] for p in scenario["probes"]}, f"{week} answer set")
        for probe in scenario["probes"]:
            pid = probe["probe_id"]
            demand(set(answers[pid]) == {DS,HARD,KM}, f"{week} {pid} candidates")
            privacy_hashes = []
            for agent in (DS,HARD,KM):
                flavor = "partition" if agent==HARD else "privacy"
                ref = cfg["probes"][pid][flavor]
                path = OUT/ref["path"]
                demand(sha(path.read_bytes()) == ref["sha256"], f"{pid} input file")
                msgs = read(path)
                demand(len(msgs)==2 and msgs[0]=={"role":"system","content":manifest[f"{flavor}_system_prompt"]} and
                       msgs[1]["role"]=="user" and json.loads(msgs[1]["content"]) == {"timestamp":probe["timestamp"],
                       "user_query":probe["query"],"history":histories[flavor]}, f"{week}/{pid} isolated history")
                if flavor=="privacy":
                    privacy_hashes.append(wire_hash(msgs))
                model = model_name(agent)
                cfg_gen = protocol["generation_settings"][model]
                wire_keys = ("temperature", "max_tokens", "thinking") if model == DEEP_MODEL else ("reasoning_effort", "max_completion_tokens")
                body = {"model":model, "messages":msgs, "stream":False, **{k:cfg_gen[k] for k in wire_keys}}
                answer = answers[pid][agent]
                demand(isinstance(answer,str) and answer.strip() and new_index[pid,agent]["answer"] == answer, f"{pid} generated reply")
                jobs["generation",week,pid,agent] = (body,answer,lambda content: content)
            demand(len(set(privacy_hashes))==1, f"{week} {pid} paired inputs")
            hashes[f"{week}/{pid}"] = privacy_hashes[0]
        all_rows.extend(prior + decoded)
    billing, missing, unsent = audit_attempts(ledger, jobs)
    scores = count_rows(all_rows)
    return {"status":"verified", "original_sources_checked":old_count, "distinct_frozen_files_checked":frozen_union,
            "new_generated_answers":45, "weekly_batches_redecoded":{"original":3,"new":3},
            "anonymous_positions_checked":45, "privacy_input_message_hash_pairs":hashes, "six_group_counts":scores,
            "report_metrics_verification":compare_report(scores, billing),
            "billed_token_totals_by_stage_and_agent":billing,"submitted_without_usage":missing,"not_submitted":unsent}


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write",action="store_true", help="Save the verified audit beside the report")
    ns = parser.parse_args()
    result = verify()
    encoded = json.dumps(result,ensure_ascii=False,indent=2)+"\n"
    if ns.write:
        (OUT/"verification.json").write_text(encoded,encoding="utf-8")
    print(encoded)
