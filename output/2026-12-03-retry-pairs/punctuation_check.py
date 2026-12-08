"""Post-hoc edit check on B15, the archived example that motivated the experiment."""
import json
import re
from pathlib import Path

import run


def main():
    payload, records, content, source = run.case_inputs("B15")
    initial, error = run.assess(content, records, payload)
    assert error == run.STRUCTURE[0]
    opening = re.match(r"^[^。！？!?\n]+。([^。！？!?\n]+)。", initial)
    assert opening
    advice = run.parttime_reader._ADVICE.search(opening[1])
    assert advice and advice[0][0] in "，,:：；;"
    pos = opening.start(1) + advice.start()
    revised = initial[:pos] + "。" + initial[pos + 1:]
    record = json.loads(content)
    record["final_response"] = revised
    text, final_error = run.assess(json.dumps(record, ensure_ascii=False), records, payload)
    edits = [i for i, (a, b) in enumerate(zip(initial, text)) if a != b]
    assert edits == [pos] and len(initial) == len(text)
    report = {"case": "B15", "scope": "Post-hoc punctuation-only feasibility check; not a fourth trial arm.",
              "initial_source": source, "initial_error": error,
              "change": {"offset": pos, "before": initial[pos], "after": text[pos], "nearby": text[pos-10:pos+12]},
              "changed_codepoints": len(edits), "native_validation_error_after_edit": final_error,
              "passed": final_error is None, "text": text}
    destination = Path(__file__).with_name("punctuation_check.json")
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print({"passed": report["passed"], "changed_codepoints": len(edits), "validation_error": final_error})


if __name__ == "__main__":
    main()
