"""Replay pilot-02's day-8 events as queries over each branch's pre-event history."""

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
import unicodedata
from zipfile import ZipFile


HERE = Path(__file__).resolve().parent
ARCHIVE = HERE.parent / "pilot-02" / "peer-study-data.zip"
SCENARIOS = ("ir", "audio", "notes")
BRANCHES = ("solo", "read", "talk")
FACETS = ("problem_rq", "proposed_design", "evaluation_method", "contribution_impact")
METHODS = ("most_recent_first", "character_bigram_bm25", "blocked_first_then_bm25")
K1, B = 1.2, 0.75


def read_json(archive, name):
    return json.loads(archive.read(name))


def evidence_text(node):
    """Use the same plain record for display and lexical indexing."""
    fields = [node["title"], node["summary"], node["status"], node["source_origin"]]
    fields.extend(node["facets"][field] for field in FACETS)
    fields.append(node["abandon_reason"])
    return "\n".join(value for value in fields if value)


def bigrams(text):
    """Overlapping pairs within runs of Chinese characters, ignoring punctuation."""
    runs = re.findall(r"[\u3400-\u4dbf\u4e00-\u9fff]+", unicodedata.normalize("NFKC", text))
    return [run[i:i + 2] for run in runs for i in range(len(run) - 1)]


def bm25_scores(query, documents):
    vectors = [Counter(bigrams(document)) for document in documents]
    lengths = [sum(vector.values()) for vector in vectors]
    average_length = sum(lengths) / len(lengths)
    scores = [0.0] * len(documents)
    for term in sorted(set(bigrams(query))):
        frequency = sum(term in vector for vector in vectors)
        idf = math.log1p((len(vectors) - frequency + 0.5) / (frequency + 0.5))
        for i, vector in enumerate(vectors):
            tf = vector[term]
            if tf:
                norm = 1 - B + B * lengths[i] / average_length
                scores[i] += idf * tf * (K1 + 1) / (tf + K1 * norm)
    return scores


def pre_event_history(archive, scenario, branch, baseline):
    prefix = f"{scenario}/{branch}"
    receipt = read_json(archive, prefix + "/receipt4.json")
    # The first row is the day-4 write. Do not load the day-8 read or subsequent edits.
    with archive.open(prefix + "/api.jsonl") as stream:
        day4 = json.loads(stream.readline())
    if (day4["day"], day4["kind"], receipt["action"], receipt["api_count"],
            len(day4["calls"])) != (4, "participant_decision", "revise", 1, 1):
        raise ValueError(f"Unexpected day-4 history in {prefix}")
    call = day4["calls"][0]
    if (call["status"], call["method"], call["path"]) != (201, "POST", "/api/nodes/I1/evolve"):
        raise ValueError(f"Unrecognized write in {prefix}")
    new_node = call["response"]["node"]
    if (new_node["id"] != receipt["active"] or
            new_node["id"] in {node["id"] for node in baseline} or
            new_node["temporal_index"] <= max(node["temporal_index"] for node in baseline)):
        raise ValueError(f"Day-4 receipt disagrees with API call in {prefix}")
    return baseline + [new_node], receipt


def evaluate_branch(archive, scenario, branch, baseline, gold, query):
    nodes, receipt = pre_event_history(archive, scenario, branch, baseline)
    documents = [evidence_text(node) for node in nodes]
    scores = bm25_scores(query, documents)
    indices = range(len(nodes))

    def by_recency(i):
        return -nodes[i]["temporal_index"], nodes[i]["id"]

    def by_bm25(i):
        return -scores[i], by_recency(i)

    ranks = {
        "most_recent_first": sorted(indices, key=by_recency),
        "character_bigram_bm25": sorted(indices, key=by_bm25),
        "blocked_first_then_bm25": sorted(
            indices, key=lambda i: (nodes[i]["status"] != "blocked_by_constraint", by_bm25(i))
        ),
    }
    methods = {}
    for method, order in ranks.items():
        ids = [nodes[i]["id"] for i in order]
        gold_rank = ids.index(gold["id"]) + 1
        methods[method] = {
            "ranked_ids": ids,
            "top1_title": nodes[order[0]]["title"],
            "top1_abandon_reason": nodes[order[0]]["abandon_reason"],
            "gold_rank": gold_rank,
            "hit_at_1": int(gold_rank == 1),
            "hit_at_2": int(gold_rank <= 2),
        }
    return {
        "branch": branch, "day4_receipt": receipt,
        "candidate_count": len(nodes),
        "blocked_candidate_count": sum(n["status"] == "blocked_by_constraint" for n in nodes),
        "flat_full_read_nodes": len(nodes),
        "flat_full_read_characters": sum(len(doc) for doc in documents),
        "candidates": [
            {
                "id": node["id"], "temporal_index": node["temporal_index"],
                "title": node["title"], "status": node["status"],
                "proposed_design": node["facets"]["proposed_design"],
                "abandon_reason": node["abandon_reason"], "text": doc,
                "text_characters": len(doc), "bm25_score": round(score, 8),
            }
            for node, doc, score in zip(nodes, documents, scores)
        ],
        "methods": methods,
    }


def summarize(branches):
    result = {}
    for name in METHODS:
        rows = [branch["methods"][name] for branch in branches]
        result[name] = {key: {"hits": sum(row[key] for row in rows), "total": len(rows),
                              "rate": sum(row[key] for row in rows) / len(rows)}
                        for key in ("hit_at_1", "hit_at_2")}
    return result


def show_branch(cases, selection):
    scenario, arm = selection.split("/")
    case = next(case for case in cases if case["scenario"] == scenario)
    branch = next(branch for branch in case["branches"] if branch["branch"] == arm)
    nodes = {node["id"]: node for node in branch["candidates"]}
    print(f"{selection} · 第8天原始事件\n{case['day8_event_query']}")
    names = ("按时间倒序", "中文字符二元组 BM25", "暂缓优先，再按 BM25")
    for method, label in zip(METHODS, names):
        print(f"\n{label}")
        for rank, node_id in enumerate(branch["methods"][method]["ranked_ids"], 1):
            node = nodes[node_id]
            evidence = (f"旧暂缓理由：{node['abandon_reason']}" if node["abandon_reason"]
                        else f"方案记录：{node['proposed_design']}")
            print(f"  {rank}. {node_id} {node['title']}｜{evidence}")
    print(f"\n核对原始记录：{case['gold']['id']}，{case['gold']['abandon_reason']}")
    print(f"全读：{branch['flat_full_read_nodes']} 个节点，{branch['flat_full_read_characters']} 字符。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show", choices=[f"{s}/{a}" for s in SCENARIOS for a in BRANCHES],
                        help="Display this query and its three rankings instead of writing JSON.")
    args = parser.parse_args()
    cases = []
    with ZipFile(ARCHIVE) as archive:
        for scenario in SCENARIOS:
            brief = read_json(archive, f"{scenario}/brief.json")
            baseline = read_json(archive, f"{scenario}/baseline.json")["nodes"]
            # Fix the gold node only from the original case brief and original node evidence.
            reason = brief["park"]
            route = reason.split("；", 1)[0]
            matches = [n for n in baseline if n["abandon_reason"] == reason
                       and n["facets"]["proposed_design"] == route]
            if len(matches) != 1:
                raise ValueError(f"Ambiguous reference evidence in {scenario}")
            gold = matches[0]
            query = read_json(archive, f"{scenario}/event8.json")
            branches = [evaluate_branch(archive, scenario, arm, baseline, gold, query)
                        for arm in BRANCHES]
            cases.append({"scenario": scenario, "day8_event_query": query,
                          "gold": {"id": gold["id"], "route": route, "abandon_reason": reason},
                          "branches": branches, "case_summary": summarize(branches)})
    all_branches = [branch for case in cases for branch in case["branches"]]
    result = {
        "archive": ARCHIVE.name, "archive_sha256": hashlib.sha256(ARCHIVE.read_bytes()).hexdigest(),
        "query_unit": "Verbatim day-8 event; three distinct situations, each with three related branches.",
        "history_cutoff": "Only initial baseline nodes plus this branch's day-4 POST response node, verified by receipt4.",
        "methods": {
            "index": "All methods receive identical candidate records. Lexical text joins nonempty title, summary, status, source_origin, four facets and abandon_reason with newlines.",
            "character_bigram_bm25": "NFKC; distinct query bigrams within Chinese runs; per-branch positive log1p IDF, k1=1.2 and b=0.75. Newer temporal index, then ascending ID, break ties.",
            "blocked_first_then_bm25": "All blocked_by_constraint nodes first, then BM25, then the same tiebreaks. This baseline uses the task-specific prior that the question asks about a parked route.",
            "flat_full_read_characters": "Sum of Unicode code points in candidate texts, including within-record newlines. This describes exhaustively displaying records, not elapsed time or model tokens.",
        },
        "limitations": ["Each branch contains a single parked node; a status filter suffices on this toy archive.",
                        "The nine branch readings share three questions and gold anchors. Treat frequencies as descriptive.",
                        "The metric checks the original evidence source; it does not judge whether to restart the route, whether the wiki helped a real user, or retrieval quality on other collections."],
        "summary": {"unique_cases": len(cases), "branch_readings": len(all_branches),
                    "distinct_sizes": sorted({b["candidate_count"] for b in all_branches}),
                    "total_flat_nodes": sum(b["flat_full_read_nodes"] for b in all_branches),
                    "total_flat_characters": sum(b["flat_full_read_characters"] for b in all_branches),
                    "methods": summarize(all_branches)},
        "cases": cases,
    }
    if args.show:
        show_branch(cases, args.show)
        return
    output = HERE / "results.json"
    output.write_bytes((json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
