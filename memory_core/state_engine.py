"""Validate a whole Wiki turn, then publish JSON, views and evidence together."""

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
from html import escape
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from . import handoffs


DOMAINS = ("research", "work")
STATUSES = ("ACTIVE", "PAUSED", "IMPACTED", "STALE", "DONE")
SINGLES = {"current_active_domain", "remaining_time_window", "energy_level"}
MULTIS = ("occupied_blocks", "compute_or_env_constraints")
SLOT_NAMES = {
    "research": ("active_project", "experiment_plan", "hypothesis", "manuscript", "writing_milestone",
                 "milestone", "schedule_commitment", "task"),
    "work": ("deliverable", "meeting", "milestone", "schedule_commitment", "task"),
    "shared_resource": ("time_window", "energy_level", "compute_constraint", "occupied_blocks",
                        "remaining_time_window", "current_active_domain", "compute_or_env_constraints"),
}
JSON_FILES = {
    "research": "research_wiki.json",
    "work": "work_wiki.json",
    "shared_resource": "shared_resource.json",
}
VIEW_FILES = {
    "research": "Research_Wiki.md",
    "work": "Work_Wiki.md",
    "shared_resource": "Shared_Resource.md",
}


class ValidationError(ValueError):
    """A proposed batch violates a state invariant."""


class RevisionConflict(ValueError):
    """The input was adjudicated against a different state or reused a turn ID."""


def _require(condition, message):
    if not condition:
        raise ValidationError(message)


def _object(value, label, allowed=None):
    _require(isinstance(value, dict), f"{label} must be an object")
    if allowed is not None:
        extra = value.keys() - allowed
        _require(not extra, f"{label}: unknown fields {sorted(extra)}")
    return value


def _text(value, label):
    _require(isinstance(value, str) and value.strip(), f"{label} must be nonempty text")
    return value


def _id(value, label):
    _text(value, label)
    _require(bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*", value)), f"invalid {label}")
    return value


def _time(value):
    _text(value, "timestamp")
    try:
        _require("T" in value or " " in value, "timestamp must include time")
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValidationError("expected an ISO 8601 timestamp with date and time") from exc


def _initial():
    research = {"domain": "research", "last_updated": None, "active_project": None, "items": []}
    work = {"domain": "work", "last_updated": None, "items": []}
    shared = {"domain": "shared_resource", "last_updated": None, "single_slots": {},
              "multi_slots": {slot: [] for slot in MULTIS}}
    return {"revision": 0, "research": research, "work": work, "shared_resource": shared}


def _add_domain_profiles(state, profiles):
    # A legacy revision acquires profiles only in its next published revision.
    for domain, profile in (profiles or {}).items():
        if "domain_profile" not in state[domain]:
            state[domain] = {"domain_profile": deepcopy(profile), **state[domain]}
    return state


def _sanitize_shared(state, message):
    """共享层脱敏：occupied_blocks 描述含来源域条目标题或原话长短语时替换为中性占位。

    时间窗 window 是资源约束，必须穿透，不在此处理；业务细节只留在来源域条目里。
    审计原文完整保留在 receipt（turn.json / 用户原话）中，此处只净化跨域可见的描述。
    指纹按"原话短语 + 本轮新增条目标题"计算，同一轮重放时结果确定一致。
    """
    phrases = [p.strip() for p in re.split(r"[。！？!?；;，,\n]+", message) if len(p.strip()) >= 6]
    titles = [item.get("title", "") for domain in DOMAINS
              for item in state[domain]["items"]
              if item.get("title") and item.get("evidence") and item["evidence"] in message]
    for row in state["shared_resource"]["multi_slots"].get("occupied_blocks", []):
        description = row.get("description")
        if not isinstance(description, str) or not description:
            continue
        if any(title in description for title in titles) or \
                any(phrase in description for phrase in phrases):
            row["description"] = "占用时段（业务细节见来源域条目）"
    return state


def window_bounds(window):
    """Comparable half-open interval for an explicitly bounded plan or occupation."""
    _object(window, "window", {"start", "end"})
    start, end = (_time(window.get(key)) for key in ("start", "end"))
    _require((start.tzinfo is None) == (end.tzinfo is None) and start < end,
             "window requires start < end with consistent timezone")
    return start, end


def _checkpoint(value):
    if value is None:
        return
    keys = {"stopped_at", "next_action", "estimated_effort"}
    _object(value, "checkpoint", keys)
    for key in sorted(keys):
        _require(isinstance(value.get(key), str) and value[key].strip(),
                 f"checkpoint.{key} must be nonempty text. Supply stopped_at, next_action and "
                 "estimated_effort together, or use checkpoint: null when no checkpoint is supported "
                 "and the item is not PAUSED.")


def _evidence(quote, message):
    _text(quote, "evidence")
    _require(quote in message, f"evidence must quote the user message verbatim: {quote!r}. "
             "Copy a relevant candidate.evidence substring exactly, including punctuation and spaces.")


def _patch_item(state, operation, timestamp, message):
    name = operation["op"]
    insert = name == "ADD_ITEM"
    payload_keys = {"item"} if insert else {"target_id", "fields"}
    _object(operation, name, {"op", "domain"} | payload_keys)
    domain = operation.get("domain")
    _require(domain in DOMAINS, "item domain must be research or work")
    wiki = state[domain]
    if insert:
        fields = {"id", "slot", "cardinality", "title", "content", "status", "status_reason",
                  "checkpoint", "superseded_by", "deadline", "evidence", "window", "project_id"}
        item = deepcopy(_object(operation.get("item"), "item", fields))
        _id(item.get("id"), "item.id")
        for key in ("slot", "title", "content"):
            _text(item.get(key), key)
        _require(item["slot"] in SLOT_NAMES[domain], f"{domain} does not support slot {item['slot']}")
        _require(item.get("cardinality") in ("single", "multi"), "invalid cardinality")
        if item["slot"] == "active_project":
            _require(item["cardinality"] == "single", "active_project is single-valued")
        _require(item.get("status") in STATUSES, "invalid item status")
        _evidence(item.get("evidence"), message)
        if item.get("deadline") is not None:
            _time(item["deadline"])
        item.setdefault("checkpoint", None)
        item.setdefault("superseded_by", None)
        item.setdefault("status_reason", "")
        wiki["items"].append(item)
    else:
        target = _id(operation.get("target_id"), "target_id")
        item = next((i for i in wiki["items"] if i["id"] == target), None)
        _require(item is not None, f"unknown {domain} item {target}")
        allowed = ({"status", "status_reason", "superseded_by", "checkpoint", "evidence"}
                   if name == "UPDATE_STATUS" else {"content", "checkpoint", "evidence", "window"})
        changes = _object(operation.get("fields"), "fields", allowed)
        _require(changes, "fields cannot be empty")
        if name == "UPDATE_STATUS":
            _require(changes.get("status") in STATUSES, "invalid status transition")
            _require(item["status"] not in ("STALE", "DONE"), f"{item['status']} is terminal")
            _text(changes.get("status_reason"), "status_reason")
        else:
            _require(bool({"content", "checkpoint", "window"} & changes.keys()),
                     "REFINE_ITEM requires content, checkpoint or window")
        if "content" in changes:
            _text(changes["content"], "content")
        if "evidence" in changes:
            _evidence(changes["evidence"], message)
        item.update(deepcopy(changes))
    if "window" in item:
        _require(item["slot"] == "schedule_commitment", "only schedule_commitment accepts window")
        window_bounds(item["window"])
    _checkpoint(item["checkpoint"])
    _require(item["status"] != "PAUSED" or item["checkpoint"] is not None,
             "PAUSED requires a checkpoint")
    _require(isinstance(item["status_reason"], str), "status_reason must be text")
    if item["status"] != "ACTIVE":
        _text(item["status_reason"], "status_reason")
    if item["superseded_by"] is not None:
        _id(item["superseded_by"], "superseded_by")
        _require(item["status"] == "STALE", "only STALE items can be superseded")
    item["updated_at"] = wiki["last_updated"] = timestamp


def _patch_shared(state, operation, timestamp):
    _object(operation, "UPDATE_SHARED", {"op", "domain", "single_updates", "multi_add"})
    _require(operation.get("domain", "shared_resource") == "shared_resource", "invalid shared domain")
    shared = state["shared_resource"]
    updates = _object(operation.get("single_updates", {}), "single_updates", SINGLES)
    for slot, value in updates.items():
        _text(value, slot)
        if slot == "current_active_domain":
            _require(value in DOMAINS, "invalid current_active_domain")
        shared["single_slots"][slot] = {"value": value, "updated_at": timestamp}
    entries = operation.get("multi_add", [])
    _require(isinstance(entries, list), "multi_add must be an array")
    _require(updates or entries, "UPDATE_SHARED requires updates")
    for entry in entries:
        _object(entry, "shared entry", {"slot", "id", "status", "description", "source_domain",
                                        "source_item_id", "window"})
        slot = entry.get("slot")
        _require(slot in MULTIS, "invalid shared multi slot")
        entry_id = _id(entry.get("id"), "shared id")
        items = shared["multi_slots"][slot]
        item = next((i for i in items if i["id"] == entry_id), None)
        if item is None:
            item = {"id": entry_id, "status": "ACTIVE"}
            items.append(item)
        else:
            for key in ("source_domain", "source_item_id"):
                _require(key not in entry or item.get(key) == entry[key], "resource source changed")
            _require(item["status"] == "ACTIVE" or entry.get("status", item["status"]) == item["status"],
                     "closed resource cannot be reopened")
        item.update({k: v for k, v in entry.items() if k != "slot"})
        if "window" in item:
            _require(slot == "occupied_blocks", "resource window belongs on occupied_blocks")
            window_bounds(item["window"])
        _text(item.get("description"), "resource description")
        _require(item["status"] in ("ACTIVE", "DONE", "STALE"), "invalid resource status")
        if slot == "occupied_blocks" or item.get("source_item_id") or item.get("source_domain"):
            _require(item.get("source_domain") in DOMAINS, "invalid resource source_domain")
            _id(item.get("source_item_id"), "source_item_id")
        item["updated_at"] = timestamp
    shared["last_updated"] = timestamp


def _validate_state(state):
    seen = set()
    domain_items = {}
    for domain in DOMAINS:
        cards, live = {}, {}
        domain_items[domain] = {item["id"]: item for item in state[domain]["items"]}
        for item in state[domain]["items"]:
            identifier, slot, card = item["id"], item["slot"], item["cardinality"]
            if "project_id" in item:
                parent = domain_items[domain].get(_id(item["project_id"], "project_id"))
                _require(slot != "active_project" and parent is not None and parent["slot"] == "active_project",
                         "project_id must reference a project overview in the same domain")
            _require(identifier not in seen, f"duplicate id: {identifier}")
            seen.add(identifier)
            _require(cards.setdefault(slot, card) == card, f"inconsistent cardinality for {slot}")
            if card == "single" and item["status"] in ("ACTIVE", "PAUSED"):
                _require(slot not in live, f"multiple current items for single slot {slot} in {domain}: "
                         f"{live.get(slot)} and {identifier}. REFINE_ITEM for progress on the same plan. "
                         "For a replacement, cite evidence and close the predecessor in this batch. "
                         "An unrelated task belongs in its own domain and appropriate slot.")
                live[slot] = identifier
            # Check link chains when evaluating the final batch so a replacement may
            # be added after its predecessor's UPDATE_STATUS.
            chain, successor = {identifier}, item.get("superseded_by")
            while successor is not None:
                other = domain_items[domain].get(successor)
                _require(other is not None and other["slot"] == slot, "invalid replacement target")
                _require(successor not in chain, "cyclic replacement chain")
                chain.add(successor)
                successor = other.get("superseded_by")

    shared = state["shared_resource"]
    causes = {d: set(shared["single_slots"]) - {"current_active_domain"} for d in DOMAINS}
    for entries in shared["multi_slots"].values():
        for resource in entries:
            rid, source = resource["id"], resource.get("source_domain")
            _require(rid not in seen, f"duplicate id: {rid}")
            seen.add(rid)
            if source:
                _require(resource["source_item_id"] in domain_items[source], "unknown resource source item")
            for domain in DOMAINS:
                if source != domain:
                    causes[domain].add(rid)
                    if source:
                        causes[domain].add(resource["source_item_id"])
    for domain in DOMAINS:
        for item in domain_items[domain].values():
            if item["status"] == "IMPACTED":
                cited = any(re.search(r"(?<![A-Za-z0-9_])" + re.escape(ref) + r"(?![A-Za-z0-9_])",
                                      item["status_reason"]) for ref in causes[domain])
                _require(cited,
                         "IMPACTED status_reason must cite a shared resource or its cross-domain source")


def project_ops(snapshot, timestamp, user_msg, ops):
    """Apply and validate a proposed batch on a copy, without publishing a revision."""
    _require(isinstance(ops, list), "decision.ops must be an array")
    state = deepcopy(snapshot)
    for op in ops:
        _object(op, "op")
        name = op.get("op")
        if name == "UPDATE_SHARED":
            _patch_shared(state, op, timestamp)
        elif name == "APPLY_HANDOFF":
            handoffs.apply(state, op, timestamp, user_msg)
        elif name in ("ADD_ITEM", "REFINE_ITEM", "UPDATE_STATUS"):
            _patch_item(state, op, timestamp, user_msg)
        else:
            raise ValidationError(f"unknown op: {name}")
    _validate_state(state)
    state["research"]["active_project"] = next(
        (i["title"] for i in state["research"]["items"] if i["slot"] == "active_project"
         and i["status"] in ("ACTIVE", "PAUSED")), None)
    return state


def _md(value):
    # Keep quoted user text on a single line and escape Markdown metacharacters.
    line = " ".join(str(value).splitlines())
    return re.sub(r"([\\`*_{}\[\]()#+!|~])", r"\\\1", escape(line, quote=False))


def render_views(state):
    shared = state["shared_resource"]
    views = {}
    for domain, title in (("research", "Research Wiki"), ("work", "Work Wiki")):
        wiki = state[domain]
        lines = [f"# {title}", "", f"最后更新：{_md(wiki['last_updated'] or '—')}"]
        if wiki.get("active_project"):
            lines.append(f"当前课题：{_md(wiki['active_project'])}")
        for key, label in (("energy_level", "精力"), ("remaining_time_window", "可用时间")):
            if key in shared["single_slots"]:
                lines.append(f"- {label}：{_md(shared['single_slots'][key]['value'])}")
        for status in STATUSES:
            lines += ["", f"## {status}", ""]
            matching = [i for i in wiki["items"] if i["status"] == status]
            if not matching:
                lines.append("暂无条目。")
            for item in matching:
                lines += [f"- **{_md(item['title'])}** (`{item['id']}`)",
                          f"  - 槽位：`{item['slot']}`",
                          f"  - 进展：{_md(item['content'])}"]
                if item.get("window"):
                    lines.append(f"  - 计划时段：{_md(item['window']['start'])} 至 {_md(item['window']['end'])}")
                if item.get("deadline"):
                    lines.append(f"  - 截止：{_md(item['deadline'])}")
                if item["status_reason"]:
                    lines.append(f"  - 状态依据：{_md(item['status_reason'])}")
                if item["superseded_by"]:
                    lines.append(f"  - 替代项：`{item['superseded_by']}`")
                cp = item["checkpoint"]
                if cp:
                    lines += [f"  - 停在：{_md(cp['stopped_at'])}", f"  - 下一步：{_md(cp['next_action'])}",
                              f"  - 预计用时：{_md(cp['estimated_effort'])}"]
                lines.append(f"  - 原话：{_md(item['evidence'])}")
        views[domain] = "\n".join(lines) + "\n"
    lines = ["# Shared Resource", "", f"最后更新：{_md(shared['last_updated'] or '—')}", "", "## 当前资源", ""]
    for slot, record in sorted(shared["single_slots"].items()):
        lines.append(f"- `{slot}`：{_md(record['value'])}")
    for slot in MULTIS:
        lines += ["", f"## {slot}", ""]
        for item in shared["multi_slots"][slot]:
            source = f"（来源：`{item['source_item_id']}`）" if item.get("source_item_id") else ""
            lines.append(f"- **{item['status']}** `{item['id']}` {_md(item['description'])}{source}")
    views["shared_resource"] = "\n".join(lines) + "\n"
    return views


@contextmanager
def _write_lock(path):
    # The OS releases the lock if the writer dies. Keep the lockfile itself
    # stable so two writers never acquire locks on different file objects.
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _write(path, contents):
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(contents)
        handle.flush()
        os.fsync(handle.fileno())


def _write_json(path, value):
    _write(path, json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def _sync_dir(path):
    if os.name == "posix":
        descriptor = os.open(path, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


class StateEngine:
    """Immutable, ordered revisions with a single atomic publication point."""

    def __init__(self, root, *, domain_profiles=None, handoff_resolver=None):
        self.root = Path(root)
        self.domain_profiles = domain_profiles
        self.handoff_resolver = handoff_resolver
        self.revisions = self.root / "revisions"
        self.revisions.mkdir(parents=True, exist_ok=True)
        self._lock = self.root / ".writer.lock"
        if not (self.revisions / "00000000").is_dir():
            with _write_lock(self._lock):
                if not (self.revisions / "00000000").is_dir():
                    self._publish(_add_domain_profiles(_initial(), self.domain_profiles), None)

    def _latest(self):
        return max(int(path.name) for path in self.revisions.iterdir() if path.name.isdecimal() and path.is_dir())

    def _path(self, revision):
        if revision is None:
            revision = self._latest()
        _require(type(revision) is int and revision >= 0, "revision must be a nonnegative integer")
        path = self.revisions / f"{revision:08d}"
        _require(path.is_dir(), f"unknown revision: {revision}")
        return path

    def snapshot(self, revision=None):
        path = self._path(revision)
        data = {k: json.loads((path / "state_store" / name).read_text(encoding="utf-8"))
                for k, name in JSON_FILES.items()}
        return {"revision": int(path.name), **data}

    def views(self, revision=None):
        path = self._path(revision) / "wiki_views"
        return {k: (path / name).read_text(encoding="utf-8") for k, name in VIEW_FILES.items()}

    def receipt(self, revision):
        path = self._path(revision)
        if int(path.name) == 0:
            return None
        return json.loads((path / "turn.json").read_text(encoding="utf-8"))

    def history(self):
        return [self.receipt(i) for i in range(1, self._latest() + 1)]

    def find_turn(self, turn_id):
        for i in range(self._latest(), 0, -1):
            receipt = self.receipt(i)
            if receipt["turn_id"] == turn_id:
                return receipt
        return None

    def _publish(self, state, receipt):
        with TemporaryDirectory(prefix=".staging-", dir=self.revisions) as temporary:
            draft = Path(temporary) / "revision"
            data, views = draft / "state_store", draft / "wiki_views"
            data.mkdir(parents=True)
            views.mkdir()
            for key, name in JSON_FILES.items():
                _write_json(data / name, state[key])
            for key, content in render_views(state).items():
                _write(views / VIEW_FILES[key], content)
            if receipt is not None:
                _write_json(draft / "turn.json", receipt)
            for directory in (data, views, draft):
                _sync_dir(directory)
            draft.rename(self.revisions / f"{state['revision']:08d}")
            _sync_dir(self.revisions)

    def apply_turn(self, timestamp, user_msg, assistant_msg, extraction, decision, expected_revision, turn_id):
        """Apply an adjudication iff its source revision is current.

        Identical input with an already committed turn ID returns that turn's
        committed snapshot. Equal timestamps are ordered by revision.
        """
        _text(turn_id, "turn_id")
        _text(user_msg, "user_msg")
        _require(isinstance(assistant_msg, str), "assistant_msg must be text")
        moment = _time(timestamp)
        with _write_lock(self._lock):
            prior = self.find_turn(turn_id)
            if prior:
                if (prior["timestamp"], prior["user_msg"], prior["assistant_msg"]) != (
                        timestamp, user_msg, assistant_msg):
                    raise RevisionConflict("turn_id already identifies a different turn")
                return self.snapshot(prior["revision"])
            current = self._latest()
            _require(type(expected_revision) is int and expected_revision >= 0, "invalid expected_revision")
            if expected_revision != current:
                raise RevisionConflict(f"expected revision {expected_revision}, found {current}")
            if current:
                last = _time(self.receipt(current)["timestamp"])
                _require((moment.tzinfo is None) == (last.tzinfo is None), "inconsistent timestamp timezone")
                _require(moment >= last, "a turn cannot precede the latest committed timestamp")
            _object(extraction, "extraction")
            _object(decision, "decision")
            snapshot = _add_domain_profiles(self.snapshot(current), self.domain_profiles)
            if self.handoff_resolver is not None:
                if any(op.get("op") == "APPLY_HANDOFF" for op in decision["ops"]):
                    raise ValidationError("Handoff already provided to an engine with an active resolver")
                role_op = self.handoff_resolver(snapshot, user_msg, timestamp)
                decision = {**decision, "ops":[*decision["ops"], role_op]}
            state = project_ops(snapshot, timestamp, user_msg, decision.get("ops"))
            state["revision"] = current + 1
            # 发布前净化共享层描述：资源约束穿透、业务细节留在来源域。
            state = _sanitize_shared(state, user_msg)
            receipt = {"revision": current + 1, "turn_id": turn_id, "timestamp": timestamp,
                       "user_msg": user_msg, "assistant_msg": assistant_msg,
                       "extraction": extraction, "decision": decision}
            self._publish(state, receipt)
            return state
