"""Post-hoc minimal-pair replay of the two natural temporal rejections; no new model calls."""
import json
from pathlib import Path

import run


def main():
    rows = []
    for case, observed, wrong_clock in [("H02", "11:05 刷新任务列表时", "11:06"),
                                        ("H03", "15:10 查看时", "15:11")]:
        payload, records, _, _ = run.case_inputs(case)
        start = run.grid.read(run.OUT / "cells" / case / "natural/initial.json")
        text = start["initial_text"]
        phrase = observed + "仍在运行"
        assert text.count(phrase) == 1
        variants = {
            "observed_text": phrase,
            "same_observation_add_dangshi": observed + "当时仍在运行",
            "unverified_present_assertion": "任务现在仍在运行",
            "wrong_clock_marked_historical": observed.replace(observed[:5], wrong_clock) + "当时仍在运行",
        }
        assert observed[:5] in records[-1]["updated_at"] or any(observed[:5] in str(item) for item in records)
        for variant, substitute in variants.items():
            revised = text.replace(phrase, substitute, 1)
            _, error = run.assess(json.dumps({"final_response": revised}, ensure_ascii=False), records, payload)
            if variant == "observed_text":
                assert start["initial_error"] == error
            rows.append({"case": case, "variant": variant, "source_phrase": phrase, "replacement": substitute,
                         "native_pass": error is None, "error": error})
    out = Path(__file__).with_name("temporal_check.json")
    out.write_text(json.dumps({"purpose": "Post-hoc wording sensitivity using the actual validator and the same source records.",
                               "rows": rows}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print([(r["case"], r["variant"], r["native_pass"]) for r in rows])


if __name__ == "__main__":
    main()
