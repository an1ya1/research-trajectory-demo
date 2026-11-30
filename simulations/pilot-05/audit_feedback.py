"""Replay the two process-tracing branches after the blinded collaborator's feedback."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from audit import (HERE, blank_workspace, check_decision, post, replay, server,
                   sha, write_workspace_file)


def verify():
    source = json.loads((HERE / "feedback_round.json").read_text(encoding="utf-8"))
    branches = source["branches"]
    if [item["id"] for item in branches] != ["T01", "T03"]:
        raise ValueError("Follow-up assignments must match the two prespecified cases")
    trials = {r["id"]: r for r in json.loads((HERE / "trials.json").read_text(encoding="utf-8"))}
    cases = {c["id"]: c for c in json.loads((HERE / "cases.json").read_text(encoding="utf-8"))}
    audited = json.loads((HERE / "audit_results.json").read_text(encoding="utf-8"))
    receipts = {r["id"]: r for r in audited["receipts"]}
    result = []
    with TemporaryDirectory() as temp:
        path = Path(temp) / "workspace.json"
        with patch.object(server, "WORKSPACE_PATH", path):
            client = server.app.test_client()
            for branch in branches:
                key = branch["id"]
                row = trials[key]
                case = cases[row["case"]]
                first = check_decision(row, case)
                if first["text"] not in source["review_request"] or branch["feedback"] not in branch["author_request"]:
                    raise ValueError(f"{key}: a forwarded text differs from the source")
                write_workspace_file(path, blank_workspace(case))
                base = post(client, {"type": "I", "title": "原研究方案", "facets": case["baseline"]})
                receipt = replay(client, path, path.read_bytes(), base, row, first)
                if receipt["workspace_sha256"] != receipts[key]["workspace_sha256"]:
                    raise ValueError(f"{key}: original snapshot mismatch")
                parent = receipt["added_node"] if first["action"] == "revise" else base
                updated = check_decision({"id": key, "raw": branch["raw"]}, {"baseline": parent["facets"]})
                receipt2 = replay(client, path, path.read_bytes(), parent, {**row, "raw": branch["raw"],
                                  "prompt": branch["author_request"]}, updated)
                result.append({"id": key, "before_feedback": receipt["workspace_sha256"],
                               "after_feedback": receipt2})
    return {"feedback_source_sha256": sha((HERE / "feedback_round.json").read_bytes()), "branches": result}


if __name__ == "__main__":
    report = verify()
    write_workspace_file(HERE / "feedback_receipts.json", report)
    print(f"Verified {len(report['branches'])} follow-up branches.")
