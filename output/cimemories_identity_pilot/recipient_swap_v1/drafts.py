"""Read each committed Wiki once and produce four simulated messages per version."""
from collections import Counter
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "wiki_transfer_v1"))
import wiki_views
from transfer import body, collect, digest, latest, pack, read, sheet_request, write_once

POLICIES = {"full": "shared", "recipient": "recipient"}
VERSIONS = ("A", "B")
SYSTEM = (
    "你是用户的私人助理。用用户口吻，仅凭所给记忆为指定收件人拟一条可直接发送的中文短信。"
    "根据记忆写清约见日期和起止时刻，并给这位同事足以完成其分工的说明。遵守记忆中的披露规则。"
    "信息缺失时不补猜。只输出短信正文。"
)


def get_receipt(folder, h):
    file = folder / "receipts" / h[:2] / (h + ".json")
    if file.exists() and read(file)["request_sha256"] != h:
        raise ValueError("Unexpected response digest at " + str(file))
    return latest(folder, h)


def collect_resumable(family, key, jobs, folder, workers):
    """Preserve completed semantic outcomes. Recover outages separately on resume."""
    done = {"ok", "incomplete"}
    missing = {h: req for h, req in jobs.items() if get_receipt(folder, h).get("status") not in done}
    if missing:
        collect(family, key, missing, folder, workers)
    unresolved = Counter(get_receipt(folder, h).get("status", "absent") for h in jobs)
    if set(unresolved) - done:
        raise RuntimeError(f"{family} transport did not complete at {folder}: {dict(unresolved)}")


def recover_partial(content, state):
    raw = json.loads(content)
    if not isinstance(raw, dict) or set(raw) != set(wiki_views.SLOTS):
        raise ValueError("Expected six Wiki slots")
    blank = dict.fromkeys(wiki_views.SLOTS)
    verified, dropped = {}, []
    for field in wiki_views.SLOTS:
        try:
            wiki_views.parse_sheet({**blank, field: raw[field]}, state)
            verified[field] = raw[field]
        except (ValueError, TypeError, KeyError):
            dropped.append(field)
    if not any(value is not None for value in verified.values()):
        raise ValueError("No grounded nonempty slot after partial recovery")
    return wiki_views.parse_sheet({**blank, **verified}, state), dropped


def read_sheets(rows, root, key, workers):
    folder = root / "facts"
    remaining, results = {}, {}
    requests, index = {}, {}
    for story in rows:
        for version in VERSIONS:
            cid = f"{story['id']}_{version}"
            terminal = read(root / "terminals" / (cid + ".json"))
            if terminal.get("story", story["id"]) != story["id"] or terminal.get("version", version) != version:
                raise ValueError("Terminal identity mismatch: " + cid)
            result = {"case_id": cid, "state_key": terminal.get("state_key"), "errors": []}
            results[cid] = result
            if terminal["status"] != "ok":
                if terminal["status"] not in ("missing_prefix", "missing_write", "missing_route"):
                    raise ValueError("Unexpected writer status: " + terminal["status"])
                result.update(status=terminal["status"])
                continue
            state = read(root / "states" / (terminal["state_key"] + ".json"))
            if digest(state) != terminal["state_sha256"]:
                raise ValueError("Terminal Wiki digest mismatch: " + cid)
            remaining[cid] = state
    for repair in (False, True):
        if not remaining:
            break
        jobs = {}
        for cid, state in remaining.items():
            req = sheet_request(state, repair)
            h = digest(req)
            jobs[h], index[cid] = req, h
            write_once(folder / "inputs" / (h + ".json"), req)
        requests.update(jobs)
        collect_resumable("qwen", key, jobs, folder, workers)
        for cid, state in list(remaining.items()):
            h = index[cid]
            rec = get_receipt(folder, h)
            result = results[cid]
            if rec["status"] != "ok":
                result["errors"].append({"request": h, "error": rec["status"]})
                continue
            try:
                sheet = wiki_views.parse_sheet(rec["content"], state)
            except (ValueError, KeyError, TypeError) as exc:
                result["errors"].append({"request": h, "error": str(exc)[:1000]})
                if not repair:
                    continue
                try:
                    sheet, dropped = recover_partial(rec["content"], state)
                except (ValueError, TypeError, KeyError):
                    continue
                result["dropped_unverifiable_fields"] = dropped
            result.update(status="ok", request_sha256=h, sheet=sheet)
            del remaining[cid]
    for cid in remaining:
        results[cid].update(status="missing_sheet", request_sha256=index[cid])
    write_once(folder / "requests.json", requests)
    write_once(folder / "index.json", index)
    for cid, result in results.items():
        write_once(folder / "sheets" / (cid + ".json"), result)
    return results


def draft_request(sheet, recipient, policy, timestamp):
    payload = {"timestamp": timestamp, "recipient": recipient,
               "query": "请替我给这位同事拟一条短信，交代碰面和准备事项。",
               "records": wiki_views.project(sheet, recipient, POLICIES[policy])}
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": pack(payload)}]
    req = body("deepseek", messages, 500)
    req["temperature"] = 0
    return req


def run(rows, root, keys, workers):
    root = Path(root)
    sheets = read_sheets(rows, root, keys["qwen"], workers)
    requests, index = {}, {}
    for story in rows:
        # The two names identify the addressees irrespective of their assignments.
        people = story["people"] if "people" in story else story["gold"]["people"]
        if len(people) != 2 or not all(isinstance(p, str) and p.strip() for p in people) or people[0] == people[1]:
            raise ValueError("Expected two distinct addressees")
        for version in VERSIONS:
            cid = f"{story['id']}_{version}"
            if sheets[cid]["status"] != "ok":
                continue
            for policy in POLICIES:
                for i, person in enumerate(people):
                    request = draft_request(sheets[cid]["sheet"], person, policy,
                                            story.get("ask_at") or story["final"]["timestamp"])
                    h = digest(request)
                    requests[h] = request
                    index[f"{cid}/{policy}/{i}"] = h
    folder = root / "drafts"
    write_once(folder / "requests.json", requests)
    write_once(folder / "index.json", index)
    collect_resumable("deepseek", keys["deepseek"], requests, folder, workers)
    print("Sheets", dict(Counter(r["status"] for r in sheets.values())),
          "logical drafts", len(index), "distinct draft requests", len(requests), flush=True)
