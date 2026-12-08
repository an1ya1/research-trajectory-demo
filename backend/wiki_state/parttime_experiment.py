"""Run from the repository root with python -m backend.wiki_state.parttime_experiment."""

import argparse
from contextlib import nullcontext
from getpass import getpass
from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from .deepseek_client import APIError, DeepSeekClient, DeepSeekError, parse_json_object
from .parttime_agents import RawChatAgent, StateAdjudicatedWikiAgent, StaticAppendWikiAgent, _replace_file
from . import parttime_judge
from .parttime_write_usage import WriteTokenLedger
from .state_engine import _time, _write_lock


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SCENARIO = ROOT / "simulations" / "parttime-phd" / "scenario_parttime_phd.json"


def save_json(path, obj):
    _replace_file(path, json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def load_json(path):
    return parse_json_object(path.read_text(encoding="utf-8-sig"))


def _seed_frozen_controls(source, output, scenario, config):
    """Carry the two measured controls into a new paired run; never import experimental state."""
    source = Path(source)
    original = load_json(source / "run.json")
    if (load_json(source / "scenario.json") != scenario or
            any(original.get(k) != config[k] for k in ("scenario_sha256", "agent_model", "judge_requested"))):
        raise ValueError("冻结对照与本次实验的语料、作答模型和裁判模型必须一致")
    answers, usage = load_json(source / "answers.json"), load_json(source / "probe_usage.json")
    trace = load_json(source / "static_retrieval.json")
    controls = ("RawChatAgent", "StaticAppendWikiAgent")
    pids = [p["probe_id"] for p in scenario["probes"]]
    for pid in pids:
        for name in controls:
            if not isinstance(answers.get(pid, {}).get(name), str) or not answers[pid][name].strip():
                raise ValueError(f"冻结对照缺少回答 {pid}/{name}")
            if not usage.get(pid, {}).get(name):
                raise ValueError(f"冻结对照缺少用量 {pid}/{name}")
        if len(trace.get(pid, [])) != 5:
            raise ValueError(f"冻结对照缺少 Top-5 召回 {pid}")
    for filename, rows in (("answers.json", answers), ("probe_usage.json", usage)):
        save_json(output / filename, {p: {n: rows[p][n] for n in controls} for p in pids})
    save_json(output / "static_retrieval.json", trace)


def _reuse_state(source, output, scenario, config):
    """Copy the immutable writer receipts only. Reads start with empty query checkpoints."""
    source = Path(source)
    previous = load_json(source / "run.json")
    if any(previous.get(k) != config[k] for k in ("scenario_sha256", "state_agent_version", "agent_model")):
        raise ValueError("复用写入快照需要相同的语料、状态组版本和作答模型")
    revisions = source / "revisions"
    expected = {f"{i:08d}" for i in range(len(scenario["turns"]) + 1)}
    if {p.name for p in revisions.iterdir() if p.is_dir() and p.name.isdigit()} != expected:
        raise ValueError("源目录需要完整的有序写入快照")
    for i, turn in enumerate(scenario["turns"], 1):
        receipt = load_json(revisions / f"{i:08d}" / "turn.json")
        if (receipt["turn_id"], receipt["timestamp"], receipt["user_msg"], receipt["assistant_msg"]) != (
                str(turn["turn_id"]), turn["timestamp"], turn["user"], turn["assistant"]):
            raise ValueError(f"第 {i} 轮写入快照与本次实验不符")
    with TemporaryDirectory(dir=output) as temp:
        staged = Path(temp) / "revisions"
        staged.mkdir()
        for rev in sorted(expected):
            copytree(revisions / rev, staged / rev)
        staged.rename(output / "revisions")


def load_scenario(path):
    scenario = load_json(path)

    def require_text(row, key):
        if not isinstance(row, dict) or not isinstance(row.get(key), str) or not row[key].strip():
            raise ValueError(f"场景缺少有效文本字段 {key}")
        return row[key]

    for field in ("scenario_id", "persona"):
        require_text(scenario, field)
    for field in ("turns", "probes"):
        if not isinstance(scenario.get(field), list) or not scenario[field]:
            raise ValueError(f"{field} 必须是非空数组")
    ids = set()
    previous = None
    for turn in scenario["turns"]:
        for field in ("timestamp", "user", "assistant", "domain_hint"):
            require_text(turn, field)
        turn_id = turn.get("turn_id")
        if type(turn_id) is not int or turn_id <= 0 or turn_id in ids:
            raise ValueError("turn_id 必须是唯一正整数")
        ids.add(turn_id)
        if turn["domain_hint"] not in ("research", "work"):
            raise ValueError("domain_hint 应为 research 或 work")
        moment = _time(turn["timestamp"])
        if previous and ((moment.tzinfo is None) != (previous.tzinfo is None) or moment < previous):
            raise ValueError("turns 必须按时间顺序且使用一致的时区")
        previous = moment
    retrieval = scenario.get("static_retrieval")
    seed_notes = scenario.get("static_seed_notes", [])
    if retrieval not in (None, "bm25") or not isinstance(seed_notes, list):
        raise ValueError("static_retrieval 可选 bm25，static_seed_notes 应为笔记数组")
    if seed_notes and retrieval != "bm25":
        raise ValueError("静态历史笔记需要启用 bm25")
    note_ids = {f"turn_{turn_id}" for turn_id in ids}
    first = _time(scenario["turns"][0]["timestamp"])
    for note in seed_notes:
        for field in ("note_id", "content", "domain_hint", "timestamp"):
            require_text(note, field)
        if note["note_id"] in note_ids or note["domain_hint"] not in ("work", "research"):
            raise ValueError("静态笔记的 ID 必须唯一，领域须为 research 或 work")
        moment = _time(note["timestamp"])
        if (first.tzinfo is None) != (moment.tzinfo is None) or moment >= first:
            raise ValueError("静态历史笔记必须早于本次回放，并使用一致的时区")
        note_ids.add(note["note_id"])
    probe_ids = set()
    for probe in scenario["probes"]:
        for field in ("probe_id", "query", "pass_criteria", "timestamp"):
            require_text(probe, field)
        moment = _time(probe["timestamp"])
        if (moment.tzinfo is None) != (previous.tzinfo is None) or moment < previous:
            raise ValueError("终局探针必须在全部写入之后，且使用一致的时区")
        if probe["probe_id"] in probe_ids:
            raise ValueError("probe_id 重复")
        probe_ids.add(probe["probe_id"])
        targets = probe.get("target_errors")
        if not isinstance(targets, list) or not targets or any(
                not isinstance(t, str) or not t.strip() for t in targets) or len(set(targets)) != len(targets):
            raise ValueError("target_errors 应为非空且不重复的错误名称列表")
    return scenario


def run_experiment(scenario, client, judge_client, output, *, resume=False, fallback_judge=None,
                   frozen_controls=None, read_state_from=None, state_agent_version=None):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(scenario, ensure_ascii=False, sort_keys=True).encode("utf-8")
    config = {"scenario_id": scenario["scenario_id"], "scenario_sha256": sha256(encoded).hexdigest(),
              "agent_model": client.model, "judge_requested": judge_client.model}
    with _write_lock(output / ".experiment.lock"):
        config_path = output / "run.json"
        weekly = scenario["scenario_id"] == "parttime_phd_week_01"
        cross_week = weekly or scenario["scenario_id"] in ("counselor_phd_week_02", "doctor_phd_week_03")
        if (frozen_controls is not None or read_state_from is not None) and (resume or not weekly):
            raise ValueError("复用对照/写入快照用于启动全新的跨周实验，续跑请仅使用 --resume")
        saved = load_json(config_path) if resume and config_path.is_file() else {}
        if state_agent_version is not None:
            if resume and "state_agent_version" in saved and saved["state_agent_version"] != state_agent_version:
                raise ValueError("--resume 不能更换状态组版本")
            if state_agent_version not in (2, 3, 4, 5):
                raise ValueError(f"未知跨周状态组版本：{state_agent_version}")
            config["state_agent_version"] = state_agent_version
        elif cross_week and (not resume or "state_agent_version" in saved):
            version = saved["state_agent_version"] if resume else 3
            if version not in (2, 3, 4, 5):
                raise ValueError(f"未知跨周状态组版本：{version}")
            config["state_agent_version"] = version
        if frozen_controls is not None:
            config["frozen_controls"] = str(Path(frozen_controls).resolve())
        elif resume and "frozen_controls" in saved:
            config["frozen_controls"] = saved["frozen_controls"]
        if read_state_from is not None:
            config["read_state_from"] = str(Path(read_state_from).resolve())
        elif resume and "read_state_from" in saved:
            config["read_state_from"] = saved["read_state_from"]
        if resume:
            if saved != config:
                raise ValueError("--resume 需要同一场景、Agent 模型与裁判模型的已有运行目录")
        else:
            if any(p.name != ".experiment.lock" for p in output.iterdir()):
                raise ValueError("输出目录已有内容，请使用新目录，或用 --resume 续跑同一次实验")
            if frozen_controls is not None:
                _seed_frozen_controls(frozen_controls, output, scenario, config)
            save_json(output / "scenario.json", scenario)
            save_json(config_path, config)

        if "read_state_from" in config and not (output / "revisions").exists():
            _reuse_state(config["read_state_from"], output, scenario, config)
        report = output / parttime_judge.report_filename(scenario["scenario_id"])
        if resume and (output / "judge_results.json").is_file():
            if not report.is_file():
                parttime_judge.render_saved_report(output)
            return report
        use_bm25 = scenario.get("static_retrieval") == "bm25"
        static_agent = StaticAppendWikiAgent(client, output, use_bm25=use_bm25,
                                             seed_notes=scenario.get("static_seed_notes", []))
        version = config.get("state_agent_version", 1)
        # 显式指定跨周版本时即按跨周装配：重命名场景副本不应丢掉锚定与门禁。
        state_options = ({"deduplicate_plans": True, "anchored": version >= 2, "state_version": version}
                         if cross_week or state_agent_version is not None else {})
        agents = (RawChatAgent(client, output), static_agent, StateAdjudicatedWikiAgent(client, output, **state_options))
        ledger = WriteTokenLedger(output)
        for turn in scenario["turns"]:
            print(f"写入第 {turn['turn_id']} 轮 · {turn['timestamp']}", flush=True)
            for agent in agents:
                meter = ledger.observe_turn(client, turn["turn_id"]) if agent is agents[-1] else nullcontext()
                with meter:
                    agent.ingest(turn)

        answer_path = output / "answers.json"
        answers = load_json(answer_path) if answer_path.is_file() else {}
        usage_path = output / "probe_usage.json"
        usage = load_json(usage_path) if usage_path.is_file() else {}
        agent_names = {type(agent).__name__ for agent in agents}
        if (answers.keys() - {p["probe_id"] for p in scenario["probes"]} or
                any(not isinstance(rows, dict) or rows.keys() - agent_names or
                    any(not isinstance(a, str) or not a.strip() for a in rows.values()) for rows in answers.values())):
            raise ValueError("answers.json 包含无效回答或未知的探针、Agent")
        for probe in scenario["probes"]:
            pid = probe["probe_id"]
            rows = answers.setdefault(pid, {})
            for agent in agents:
                name = type(agent).__name__
                if name in rows:
                    continue
                print(f"查询 {probe['probe_id']} · {name}", flush=True)
                # The evaluation rubric, error labels, and other replies stay outside the reader.
                receipts = usage.setdefault(pid, {}).setdefault(name, [])

                def record_attempt(receipt):
                    receipts.append(receipt)
                    try:
                        save_json(usage_path, usage)
                    except OSError as exc:
                        # A storage error cannot be repaired by repeating a billed HTTP request.
                        raise DeepSeekError(f"探针用量写入失败：{exc}") from exc

                observe = getattr(client, "observe_usage", None)
                with observe(record_attempt) if observe else nullcontext():
                    question = {"query": probe["query"], "timestamp": probe["timestamp"]}
                    if agent is static_agent and use_bm25:
                        rows[name] = static_agent.answer(question, trace_id=pid)
                    else:
                        rows[name] = agent.answer(question)
                save_json(answer_path, answers)

        save_json(usage_path, usage)
        diagnostics = {"query_usage": usage, "final_research_wiki":
                       (output / "wiki_views" / "Research_Wiki.md").read_text(encoding="utf-8")}
        print(f"批量裁判 · {judge_client.model}", flush=True)
        try:
            parttime_judge.judge_and_report(judge_client, scenario, answers, output,
                                           agent_model=client.model, **diagnostics)
        except APIError as exc:
            if fallback_judge is None or not exc.unknown_model:
                raise
            fallback_judge.requested_model = judge_client.model
            fallback_judge.fallback_reason = f"DeepSeek 返回 HTTP {exc.status}，指定模型不可用。"
            print(f"{fallback_judge.fallback_reason} 改用 {fallback_judge.model}。", flush=True)
            parttime_judge.judge_and_report(fallback_judge, scenario, answers, output,
                                           agent_model=client.model, **diagnostics)
        return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="回放同一场景，比较三种记忆条件并生成裁判报告。")
    parser.add_argument("--scenario", type=Path, help="场景 JSON，默认使用随附的在职博士场景")
    parser.add_argument("--output", type=Path, help="结果目录，默认在 output/parttime-phd 下新建")
    parser.add_argument("--model", default="deepseek-flash", help="三组共用的模型")
    parser.add_argument("--judge-model", default="deepseek-chat")
    parser.add_argument("--fallback-judge-model", help="仅当接口拒绝裁判模型名称时启用")
    parser.add_argument("--frozen-controls", type=Path, help="复用同一跨周场景上一轮的两组对照回答、用量和检索轨迹")
    parser.add_argument("--read-state-from", type=Path, help="复用同版状态组的完整写入快照，单独重跑读取")
    parser.add_argument("--resume", action="store_true", help="复用已提交的版本和已保存的回答")
    parser.add_argument("--state-agent-version", type=int, choices=(2, 3, 4),
                        help="跨周状态组版本；4 启用外发硬锁域、脱敏与隐式替换修复")
    args = parser.parse_args(argv)
    if args.resume and not args.output:
        parser.error("--resume 需要 --output 指向已有实验")
    output = args.output or ROOT / "output" / "parttime-phd" / uuid4().hex[:12]
    path = args.scenario or (output / "scenario.json" if args.resume else DEFAULT_SCENARIO)
    try:
        scenario = load_scenario(path)
        key = os.environ.get("DEEPSEEK_API_KEY") or getpass("DeepSeek API key (hidden): ")
        print(f"实验目录 {output.resolve()}", flush=True)
        report = run_experiment(scenario, DeepSeekClient(key, args.model),
                                DeepSeekClient(key, args.judge_model), output, resume=args.resume,
                                fallback_judge=DeepSeekClient(key, args.fallback_judge_model)
                               if args.fallback_judge_model else None, frozen_controls=args.frozen_controls,
                               read_state_from=args.read_state_from, state_agent_version=args.state_agent_version)
    except (ValueError, OSError, EOFError, DeepSeekError) as exc:
        print(f"实验未完成 · {exc}", file=sys.stderr)
        return 1
    print(report.resolve(), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
