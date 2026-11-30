"""Serve the post-hoc research resumption probe using the mixed-window archive."""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def packet(case, condition):
    script = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))[case]
    messages = script["turns"]
    result = {"recent_user_messages": [row["message"] for row in messages[4:7]],
              "question": messages[7]["message"]}
    if condition == "wiki":
        decisions = json.loads((HERE / "decisions" / f"{case}-mixed.json").read_text(encoding="utf-8"))
        result["wiki"] = decisions[6]["after"]
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=["campus", "company"])
    parser.add_argument("condition", choices=["recent", "wiki"])
    parser.add_argument("command", choices=["view", "answer"])
    args = parser.parse_args()
    info = packet(args.case, args.condition)
    if args.command == "view":
        print(json.dumps(info, ensure_ascii=False))
    else:
        answer = sys.stdin.buffer.read().decode("utf-8-sig").strip()
        if not answer:
            sys.exit("Empty reply")
        target = HERE / "handoffs" / f"{args.case}-{args.condition}.json"
        target.parent.mkdir(exist_ok=True)
        with target.open("x", encoding="utf-8") as output:
            json.dump({"input": info, "reply": answer}, output, ensure_ascii=False, indent=2)
            output.write("\n")
