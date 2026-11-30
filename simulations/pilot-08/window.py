"""Run one isolated assistant conversation against actual temporary Wiki pages."""
import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from backend import app as wiki


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=["campus", "company"])
    parser.add_argument("window", choices=["mixed", "work", "study"])
    parser.add_argument("command", choices=["view", "act"])
    args = parser.parse_args()
    case = read(HERE / "cases.json")[args.case]
    role = {"campus": {"work": "学生工作", "study": "硕士论文"},
            "company": {"work": "公司经营", "study": "博士课题"}}[args.case].get(args.window)
    roles = {k: v for k, v in case["roles"].items() if role is None or k == role}
    turns = [(i, t["message"]) for i, t in enumerate(case["turns"], 1)
             if role is None or t["channel"] == role]
    directory = HERE / "decisions"
    directory.mkdir(exist_ok=True)
    path = directory / f"{args.case}-{args.window}.json"
    entries = read(path) if path.exists() else []
    if len(entries) >= len(turns):
        print("DONE")
        return
    with TemporaryDirectory() as tmp:
        wiki.WORKSPACE_PATH = Path(tmp) / "wiki.json"
        api = wiki.app.test_client()
        ids = {}
        for name, summary in roles.items():
            res = api.post("/api/nodes", json={"type": "R", "title": name, "summary": summary})
            assert res.status_code == 201, res.get_data(as_text=True)
            ids[name] = res.get_json()["node"]["id"]

        def summaries():
            nodes = {n["id"]: n for n in api.get("/api/workspace").get_json()["nodes"]}
            return {name: nodes[key]["summary"] for name, key in ids.items()}

        def write(action):
            if set(action) != {"writes", "reply"} or not isinstance(action["writes"], dict):
                raise ValueError("Expected writes object and reply")
            if not isinstance(action["reply"], str) or not action["reply"].strip():
                raise ValueError("Expected nonempty reply")
            before = summaries()
            for name, fact in action["writes"].items():
                if name not in ids or not isinstance(fact, str) or not fact.strip():
                    raise ValueError("Invalid Wiki update")
                res = api.put("/api/nodes/" + ids[name], json={"summary": before[name] + "\n" + fact})
                assert res.status_code == 200, res.get_data(as_text=True)
            return summaries()

        for item in entries:
            assert summaries() == item["before"]
            assert write(item["action"]) == item["after"]
        if args.command == "act":
            i, message = turns[len(entries)]
            action = json.loads(sys.stdin.read().lstrip("\ufeff"))
            before = summaries()
            after = write(action)
            entries.append({"turn": i, "message": message, "before": before, "action": action, "after": after})
            pending = path.with_suffix(".tmp")
            pending.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            pending.replace(path)
        if len(entries) == len(turns):
            print("DONE")
        else:
            print(json.dumps({"wiki": summaries(), "user": turns[len(entries)][1]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
