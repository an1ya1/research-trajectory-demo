"""Count distinct first draws exposed to the recovery-opening gate in the physician study."""
import json
from hashlib import sha256
from pathlib import Path


OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
BASE = OUT.parent / "2026-12-03-bidirectional-recovery"
EDIT = OUT.parent / "2026-12-03-state-route-memory-ablation"
ORACLE = OUT.parent / "2026-12-03-oracle-recovery"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def main():
    first_requests = {}
    for directory, pattern in [(BASE, "cells/*/*/*/state/answer.json"),
                               (EDIT, "cells/*/*/*/*/answer.json")]:
        for answer in directory.glob(pattern):
            first_requests[answer.parent] = sorted((answer.parent / "messages").glob("*_answer_request.json"))[0]
    for row in read(ORACLE / "provenance.json")["rows"]:
        first_call = next(c for c in row["calls"] if c["stage"] == "answer")
        first_requests[ORACLE / "cells" / row["cell"]] = ROOT / first_call["source"]["request"]["path"]
    assert len(first_requests) == 40
    eligible = {}
    for cell, request in first_requests.items():
        cp, = (cell / "read_checkpoints").glob("*.json")
        check = read(cp)
        route = check["stages"]["route"]
        data = read(request)
        payload = json.loads(data["messages"][1]["content"])
        if not (route["resource_scope"] == "recovery" and payload["target_domain"] == "research"):
            continue
        usage = read(request.with_name(request.name.replace("_request.json", "_usage.json")))
        assert usage["http_status"] == 200 and data["attempt"] == usage["attempt"] == 1
        errors = [e["error"] for e in check["validation_failures"] if e["stage"] == "answer"]
        key = request.relative_to(ROOT).as_posix()
        if key in eligible:
            assert errors == eligible[key]["answer_validation_errors"]
        else:
            eligible[key] = {"cells": [], "first_packet_sha256": sha256(request.read_bytes()).hexdigest(),
                             "answer_validation_errors": errors}
        eligible[key]["cells"].append(cell.relative_to(ROOT).as_posix())
    summary = {"study_cells": len(first_requests), "eligible_cell_uses": sum(len(v["cells"]) for v in eligible.values()),
               "distinct_eligible_first_draws": len(eligible),
               "draws_with_opening_error": sum(any("两个以句号" in e for e in v["answer_validation_errors"]) for v in eligible.values()),
               "eligible_first_draw_sources": eligible}
    (OUT / "archive_triggers.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print({k: v for k, v in summary.items() if k != "eligible_first_draw_sources"})


if __name__ == "__main__":
    main()
