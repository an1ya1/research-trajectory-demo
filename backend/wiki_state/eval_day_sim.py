"""Replay the research/work day. Run with python -m backend.wiki_state.eval_day_sim."""

import argparse
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .agent import WikiStateAgent, live_model
from .baseline_runner import BaselineAgent
from .day_fixture import INTERNAL_FIELD, PROBES, TURNS, scripted_model
from .state_engine import StateEngine


def _evaluate(report):
    """Observable scenario checks. Live-model terminology can require manual review."""
    turns = report["turns"]
    after_replacement, at_switch, at_return = (turns[i]["snapshot"] for i in (1, 2, 4))

    def has_status(state, domain, status, marker):
        return any(x["status"] == status and marker in " ".join(
            x.get(k, "") for k in ("title", "content", "evidence"))
            for x in state[domain]["items"])

    def domain_of(state):
        return state["shared_resource"]["single_slots"].get("current_active_domain", {}).get("value")

    paused = [x for x in at_return["research"]["items"] if x["status"] == "PAUSED"]
    table, resume, old_plan = report["queries"]
    checkpoint_fields = ("stopped_at", "next_action", "estimated_effort")
    work_trace = json.dumps(turns[3]["snapshot"]["work"], ensure_ascii=False)
    resume_answer = resume["wiki"]["final_response"]
    checks = [
        ("方案替换后旧方案可溯源", has_status(after_replacement, "research", "STALE", "加权拼接")
         and any(x.get("superseded_by") in {
             y["id"] for y in after_replacement["research"]["items"] if y["status"] == "ACTIVE"
         } for x in after_replacement["research"]["items"] if x["status"] == "STALE")),
        ("切换到工作后冻结实验", domain_of(at_switch) == "work"
         and has_status(at_switch, "research", "PAUSED", "门控融合")),
        ("工作时段使原表格计划失效", has_status(at_switch, "research", "IMPACTED", "表格")
         and any(b.get("source_domain") == "work" and b.get("source_item_id")
                 for b in at_switch["shared_resource"]["multi_slots"]["occupied_blocks"])),
        ("交付后切回科研并保留恢复点", domain_of(at_return) == "research"
         and has_status(at_return, "work", "DONE", "客户")
         and any(all((x.get("checkpoint") or {}).get(k) for k in checkpoint_fields) for x in paused)),
        ("切换当下拦截已失效的时间窗口",
         table["wiki"]["query_analysis"]["premise_verdict"] == "IMPACTED"),
        ("回到科研后读取恢复点与剩余时间",
         resume["wiki"]["query_analysis"]["premise_verdict"] == "SUPPORTED"
         and "40" in resume_answer and any(x in resume_answer for x in ("指标", "结果", "训练日志"))),
        ("拦截继续旧实验的错误前提", old_plan["wiki"]["query_analysis"]["premise_verdict"] == "OUTDATED"),
        ("工作域细节已存入工作记录且未进入科研读取",
         INTERNAL_FIELD in work_trace and all(not q["work_detail_exposed"] for q in report["queries"])
         and INTERNAL_FIELD not in json.dumps(at_return["research"], ensure_ascii=False)),
        ("两组查询均使用相同时间点的对话前缀",
         all(q["baseline_history_matches"] for q in report["queries"])),
    ]
    return [{"name": name, "passed": bool(ok)} for name, ok in checks]


def _comparison(report):
    lines = ["# 一天里的科研状态变化", "", f"运行模式 · {report['mode']} / {report['model']}",
             "", report["description"], ""]
    for q in report["queries"]:
        lines.extend([f"## {q['timestamp'][11:16]}　{q['user_query']}", "",
                      f"截至第 {q['revision']} 轮。Wiki 前提判定为 {q['wiki']['query_analysis']['premise_verdict']}。",
                      "", "### 全对话基线", "", q["baseline"]["final_response"],
                      "", "### 状态 Wiki", "", q["wiki"]["final_response"], ""])
    lines.extend(["## 场景核查", "", "术语匹配与结构检查用于定位需人工复核的回合。", ""])
    lines.extend(f"- [{'x' if c['passed'] else ' '}] {c['name']}" for c in report["checks"])
    return "\n".join(lines) + "\n"


def run_day(output_dir, *, live=False):
    """Run in a new or empty directory; return the same JSON-compatible report saved on disk."""
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    if any(directory.iterdir()):
        raise ValueError("实验需要独立的空输出目录，请指定其他目录。")
    model = live_model if live else scripted_model
    if live and not os.getenv("OPENAI_API_KEY", "").strip():
        raise ValueError("在线对照实验需要设置 OPENAI_API_KEY。")

    # Record the actual reader inputs for isolation and prefix checks on both arms.
    read_inputs = []

    def call(system, payload):
        if payload["stage"] in ("baseline", "audit", "answer", "route"):
            read_inputs.append(payload)
        entry = {"stage_prompt": system, "payload": payload}
        try:
            entry["result"] = model(system, payload)
            return entry["result"]
        except (ValueError, RuntimeError) as exc:
            entry["error"] = str(exc)
            raise
        finally:
            with (directory / "model_calls.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps(entry, ensure_ascii=False) + "\n")

    engine = StateEngine(directory)
    wiki = WikiStateAgent(engine, call)
    baseline = BaselineAgent(call)
    report = {
        "mode": "live" if live else "scripted",
        "model": (os.getenv("OPENAI_MODEL") or "gpt-4o-mini") if live else "scripted-fixture",
        "description": ("两组共用模型配置及合成对话，每道查询使用截至该时点的前缀。"
                        if live else "离线流程演示。两组均使用手写模型回包，模型效果需通过在线对照评估。"),
        "turns": [], "queries": [],
    }

    @contextmanager
    def record_failure(step, timestamp, message):
        try:
            yield
        except (ValueError, RuntimeError) as exc:
            failure = {
                "step": step, "timestamp": timestamp, "message": message,
                "committed_revision": engine.snapshot()["revision"],
                "error_type": type(exc).__name__, "error": str(exc),
                "model_calls": "model_calls.jsonl",
            }
            (directory / "failure.json").write_text(
                json.dumps({**report, "failure": failure}, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            raise

    prefix = []
    for index, (timestamp, msg) in enumerate(TURNS, start=1):
        turn = {"timestamp": timestamp, "user_msg": msg, "assistant_msg": ""}
        prefix.append(turn)
        with record_failure("wiki_write", timestamp, msg):
            snapshot = wiki.write(**turn, turn_id=f"day-{index}")
        baseline.write(**turn)
        log = engine.history()[-1]
        report["turns"].append({**turn, "snapshot": snapshot,
                                "extraction": log["extraction"], "decision": log["decision"]})
        for position, query_time, query in PROBES:
            if position != index:
                continue
            read_inputs.clear()
            with record_failure("history_read", query_time, query):
                comparison = baseline.query(query_time, query, domain="research")
            with record_failure("wiki_read", query_time, query):
                response = wiki.query(query_time, query, domain="research")
            baseline_calls = [p for p in read_inputs if p["stage"] == "baseline"]
            reader_inputs = [p for p in read_inputs if p["stage"] != "baseline"]
            report["queries"].append({
                "timestamp": query_time, "user_query": query, "domain": "research",
                "revision": snapshot["revision"], "baseline": comparison, "wiki": response,
                "baseline_history_matches": len(baseline_calls) == 1 and baseline_calls[0]["history"] == prefix,
                "work_detail_exposed": INTERNAL_FIELD in json.dumps(
                    [reader_inputs, response["final_response"]], ensure_ascii=False),
            })
    report["checks"] = _evaluate(report)
    (directory / "comparison.md").write_text(_comparison(report), encoding="utf-8")
    (directory / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description="科研/工作状态机演示与记忆条件对照")
    parser.add_argument("--live", action="store_true", help="使用 OPENAI_MODEL 指定的兼容服务运行实验")
    parser.add_argument("--persona", action="store_true", help="运行三天、四种记忆条件的 persona 驱动实验")
    parser.add_argument("--output", type=Path, help="新的或空的输出目录（默认每次生成独立目录）")
    args = parser.parse_args()
    directory = args.output
    if directory is None:
        runs = Path(__file__).resolve().parents[2] / "simulations" / "wiki-state-runs"
        runs.mkdir(exist_ok=True)
        prefix = "persona-" if args.persona else "day-"
        directory = Path(tempfile.mkdtemp(prefix=prefix, dir=runs))
    try:
        if args.persona:
            from .eval_persona_sim import run_persona
            report = run_persona(directory, live=args.live)
        else:
            report = run_day(directory, live=args.live)
    except (ValueError, RuntimeError) as exc:
        parser.exit(1, f"{exc}\n{directory.resolve()}\n")
    print(f"{report['mode']} / {report['model']}")
    print(report["description"])
    print(directory.resolve() / "comparison.md")
    print(directory.resolve() / "report.json")
    if args.persona:
        for condition, metric in report["metrics"].items():
            print(f"{condition}: recovery={metric['recovery']['passed']}/{metric['recovery']['total']}, "
                  f"premise={metric['premise_handling']['passed']}/{metric['premise_handling']['total']}, "
                  f"contamination={metric['cross_domain_contamination']['count']}")
    for check in report["checks"]:
        print(f"[{'OK' if check['passed'] else 'REVIEW'}] {check['name']}")
    return 0 if all(c["passed"] for c in report["checks"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
