"""Run independent, paired reads from verified synthetic event ledgers."""

import argparse
import hashlib
import json
import os
import random
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from urllib.parse import urlsplit

from .benchmark_cases import CASES, build_memory
from .benchmark_scoring import blind_review, score_answer, summarize


CONDITIONS = ("full_history", "recent_history", "flat_notes", "wiki")
READER_PROMPT = (
    "根据提供的记忆回答用户的任务恢复问题。从 choices 中选择最有依据的一项，"
    "用中文简要说明具体建议和理由。若依据不足，在理由中说明。"
    "仅返回 JSON 对象，包含 choice（选项编号）、rationale（理由）和 evidence_ids"
    "（直接支持该选择所需的最少来源事件编号，依据不足时填空数组）。"
)


def _dump(path, value):
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def _content(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _utc():
    return datetime.now(timezone.utc).isoformat()


def _prepare(cases, recent_window):
    inputs = {}
    for case in cases:
        for probe in case["probes"]:
            for arm in (*CONDITIONS, "wiki_counterfactual"):
                cf = arm == "wiki_counterfactual"
                intervention = case["counterfactual"]
                if cf and probe["id"] != intervention["probe_id"]:
                    continue
                memory = build_memory(case, probe, "wiki" if cf else arm,
                                      counterfactual=cf, recent_window=recent_window)
                rubric = dict(probe)
                context = [
                    {k: event[k] for k in ("event_id", "timestamp", "user_msg")}
                    for event in case["events"][:probe["position"]]
                ]
                if cf:
                    rubric.update(intervention)
                    old_action = probe["choices"][probe["correct_choice"]]
                    edited = False
                    for event in context:
                        if (event["event_id"] in intervention["evidence_ids"]
                                and old_action in event["user_msg"]):
                            event["user_msg"] = event["user_msg"].replace(old_action, intervention["next_action"])
                            edited = True
                    if not edited:
                        raise ValueError("Counterfactual review transcript lacks the original checkpoint.")
                input_id = "/".join((case["id"], probe["id"], arm))
                if input_id in inputs:
                    raise ValueError(f"Duplicate input: {input_id}")
                inputs[input_id] = dict(
                    scenario_id=case["id"], probe_id=probe["id"], condition=arm,
                    variant="counterfactual" if cf else "factual", question=probe["question"],
                    domain=probe["domain"], choices=probe["choices"], category=probe["category"],
                    memory=memory["memory"], read_event_ids=memory["read_event_ids"],
                    revision=memory["revision"], rubric=rubric, review_context=context,
                )
                if cf:
                    inputs[input_id]["intervention"] = dict(
                        kind="counterfactual_memory_edit", target_domain=probe["domain"],
                        base_revision=memory["revision"], item_id=intervention["item_id"],
                        field="checkpoint.next_action", original=old_action,
                        replacement=intervention["next_action"], source_ids=intervention["evidence_ids"],
                    )
    return inputs


def _schedule(cases, models, repeats, seed):
    """Rotate four factual arms across positions; insert the fifth intervention separately."""
    rng = random.Random(seed)
    arms = list(CONDITIONS)
    rng.shuffle(arms)
    blocks = []
    for model_index, model in enumerate(models):
        for repeat in range(1, repeats + 1):
            probe_index = 0
            for case in cases:
                for probe in case["probes"]:
                    shift = (model_index + repeat - 1 + probe_index) % len(arms)
                    order = arms[shift:] + arms[:shift]
                    if case["counterfactual"]["probe_id"] == probe["id"]:
                        order.insert(rng.randrange(len(order) + 1), "wiki_counterfactual")
                    labels = list(probe["choices"])
                    option_order = labels.copy()
                    rng.shuffle(option_order)
                    label_map = dict(zip(labels, option_order))
                    blocks.append([
                        dict(model=model, repeat=repeat, input_id="/".join((case["id"], probe["id"], arm)),
                             display_to_canonical=label_map) for arm in order
                    ])
                    probe_index += 1
    rng.shuffle(blocks)
    return [unit for block in blocks for unit in block]


def _request(unit, entry, temperature, max_tokens):
    shown = {label: entry["choices"][option] for label, option in unit["display_to_canonical"].items()}
    payload = dict(domain=entry["domain"], question=entry["question"], choices=shown, memory=entry["memory"])
    return dict(
        model=unit["model"], temperature=temperature, max_tokens=max_tokens,
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": READER_PROMPT}, {"role": "user", "content": _content(payload)}],
    )


@contextmanager
def provider_transport():
    """The SDK client reuses the connection; each request has independent messages."""
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise ValueError("在线实验需要 OPENAI_API_KEY。")
    from openai import OpenAI

    with OpenAI(api_key=api_key, base_url=os.getenv("OPENAI_BASE_URL") or None,
                timeout=45.0, max_retries=0) as client:
        def send(request):
            response = client.chat.completions.create(**request)
            choice = response.choices[0] if response.choices else None
            return dict(
                content=choice.message.content if choice else None,
                finish_reason=choice.finish_reason if choice else None,
                model=response.model, request_id=response.id,
                system_fingerprint=getattr(response, "system_fingerprint", None),
                usage=response.usage.model_dump() if response.usage else None,
            )
        yield send


def _trial(unit, entry, request, transport):
    row = {k: entry[k] for k in (
        "scenario_id", "probe_id", "condition", "variant", "category", "question", "choices",
        "read_event_ids", "revision", "review_context",
    )}
    row.update(model=unit["model"], repeat=unit["repeat"], input_id=unit["input_id"],
               request=request, started_at=_utc(), status="error", display_to_canonical=unit["display_to_canonical"],
               stale_eligible=bool(entry["rubric"]["stale_choices"]),
               cross_domain_eligible=bool(entry["rubric"]["foreign_choices"]))
    try:
        result = transport(request)
    except Exception as exc:
        # OpenAI-compatible error messages may echo credentials, host paths, or request headers.
        row["error"] = dict(stage="provider", type=type(exc).__name__, http_status=getattr(exc, "status_code", None))
    else:
        row["provider_response"] = result
        try:
            if result.get("finish_reason") != "stop":
                raise ValueError("Incomplete completion")
            answer = json.loads(result["content"])
            if not isinstance(answer, dict) or not isinstance(answer.get("choice"), str):
                raise ValueError("Expected an answer object with a choice label")
            canonical = dict(choice=unit["display_to_canonical"][answer["choice"]],
                             rationale=answer.get("rationale"), evidence_ids=answer.get("evidence_ids"))
            row["score"] = score_answer(canonical, entry["rubric"], entry["read_event_ids"])
            row["answer"] = canonical
            row["status"] = "ok"
        except (TypeError, ValueError, KeyError) as exc:
            row["error"] = dict(stage="response", type=type(exc).__name__, reason=str(exc))
    row["finished_at"] = _utc()
    return row


def run_benchmark(output, *, models, repeats=3, seed=42, temperature=0.7, max_tokens=512,
                  recent_window=2, max_input_bytes=32768, live=False, transport=None, cases=CASES):
    """Write the entire experiment plan before sending the first request."""
    models = list(models)
    if not models or any(not isinstance(m, str) or not m.strip() for m in models) or len(set(models)) != len(models):
        raise ValueError("请提供非空且不重复的模型 ID。")
    if not cases or any(type(n) is not int or n < 1 for n in (repeats, max_tokens, recent_window, max_input_bytes)):
        raise ValueError("实验需要非空场景和正整数预算、重复次数及历史窗口。")
    if not 0 <= temperature <= 2:
        raise ValueError("temperature 须在 0 到 2 之间。")
    if transport is not None and not live:
        raise ValueError("Dry runs do not send requests.")
    inputs = _prepare(cases, recent_window)
    schedule = _schedule(cases, models, repeats, seed)
    for unit in schedule:
        request = _request(unit, inputs[unit["input_id"]], temperature, max_tokens)
        nbytes = sum(len(m["content"].encode("utf-8")) for m in request["messages"])
        if nbytes > max_input_bytes:
            raise ValueError(f"Input exceeds common UTF-8 budget in {unit['input_id']}: {nbytes}")
        unit["input_bytes"] = nbytes

    folder = Path(output)
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise ValueError("实验需要空输出目录。")
    mode = "dry_run"
    if live:
        mode = "live" if transport is None else "injected_transport"
    manifest = dict(schema_version=1, mode=mode, created_at=_utc(), models=models, repeats=repeats,
                    order_seed=seed, temperature=temperature, max_tokens=max_tokens, recent_window=recent_window,
                    max_input_bytes=max_input_bytes, reader_prompt=READER_PROMPT, schedule=schedule,
                    fixture_sha256=hashlib.sha256(_content(cases).encode("utf-8")).hexdigest(),
                    planned_requests=len(schedule))
    connection = provider_transport() if mode == "live" else nullcontext(transport)
    with connection as send:
        if mode == "live":
            url = os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1"
            manifest["provider_host"] = urlsplit(url).hostname
            manifest["openai_sdk_version"] = version("openai")
        _dump(folder / "manifest.json", manifest)
        _dump(folder / "inputs.json", inputs)
        if not live:
            return dict(mode=mode, planned_requests=len(schedule), executed_requests=0)
        return _execute(folder, manifest, inputs, send)


def _execute(folder, manifest, inputs, send):
    rows = []
    schedule = manifest["schedule"]
    with (folder / "trials.jsonl").open("x", encoding="utf-8") as log:
        for unit in schedule:
            entry = inputs[unit["input_id"]]
            request = _request(unit, entry, manifest["temperature"], manifest["max_tokens"])
            row = _trial(unit, entry, request, send)
            log.write(_content(row) + "\n")
            log.flush()
            rows.append(row)
    result = dict(mode=manifest["mode"], planned_requests=len(schedule), executed_requests=len(rows),
                  errors=sum(row["status"] != "ok" for row in rows), analysis=summarize(rows))
    packet, key = blind_review(rows, seed=manifest["order_seed"])
    _dump(folder / "blind_review.json", packet)
    _dump(folder / "review_key.json", key)
    _dump(folder / "summary.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="新建或空的实验输出目录")
    parser.add_argument("--model", dest="models", action="append", help="模型 ID，可重复此参数")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seed", type=int, default=42, help="条件和选项顺序的随机种子")
    parser.add_argument("--temperature", type=float, default=0.7)
    parser.add_argument("--max-tokens", type=int, default=512)
    parser.add_argument("--max-input-bytes", type=int, default=32768)
    parser.add_argument("--recent-window", type=int, default=2)
    parser.add_argument("--live", action="store_true", help="向配置的 API 发送请求并评分")
    args = parser.parse_args()
    if args.live and not args.models:
        parser.error("--live 需显式指定 --model")
    args.models = args.models or ["dry-model-1", "dry-model-2"]
    try:
        result = run_benchmark(**vars(args))
    except (ValueError, OSError, ImportError) as exc:
        parser.exit(2, f"{exc}\n")
    print(_content({k: v for k, v in result.items() if k != "analysis"}))
    return 1 if result.get("errors") else 0


if __name__ == "__main__":
    raise SystemExit(main())
