"""Count physical provider attempts across the three reported batches."""
from collections import Counter
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "paired_tests_v1"))
from summarize_phase3 import price


def metrics(attempts):
    priced = price(attempts)
    return {"stages":dict(Counter(row["stage"] for row in attempts)),
            "provider_http_200":dict(Counter(row["provider"] for row in attempts if row.get("http_status")==200)),
            "no_response_with_usage_unknown":sum(row.get("http_status") is None and row.get("submitted") is not False
                                                for row in attempts),**priced}


if __name__=="__main__":
    runs=("frozen-f31504584b2a","live-f939815293c9","original-retry-009ac960108f")
    all_attempts={}
    batch={}
    for name in runs:
        run=HERE/"runs"/name
        receipts=[json.loads(p.read_text(encoding="utf-8")) for pattern in
                  ("write_receipts/*.json","answer_cache/*/attempts/*.json") for p in sorted(run.glob(pattern))]
        for receipt in receipts:
            assert receipt["request_id"] not in all_attempts
            all_attempts[receipt["request_id"]]=receipt
        batch[name]=metrics(receipts)
    out={"run_rates":"CNY, archived phase-3 per-model tariff for the run date",
         "by_batch":batch,"all":metrics(list(all_attempts.values()))}
    (HERE/"receipt_totals.json").write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(out["all"])
