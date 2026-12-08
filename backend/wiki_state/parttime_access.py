"""Apply an explicit access receipt to a uniquely identified resource dependency."""

import re


ACCESS_DESCRIPTIONS = {
    "pending": "设备使用权限待确认",
    "granted": "设备使用权限已开通",
    "revoked": "设备使用权限已停用",
}

# Accept a factual notification, including a receipt followed by its confirmation.
# Matching the whole message keeps questions, quotations of future conditions,
# unrelated work and mixed/contradictory results on the normal adjudication path.
_NOTICE = r"(?:(?:运维|管理员|管理方|平台|系统|负责人)(?:刚刚|刚)?(?:发来|通知|确认|反馈)|(?:刚刚|刚)?(?:收到))?"
_ACCEPTANCE = r"(?:(?:工单|申请)(?:已|已经)?受理(?:的)?(?:回执|通知)?[，,。；;：:])?"
_RECEIPT = re.compile(
    _NOTICE + r"[：:]?" + _ACCEPTANCE
    + r"(?P<asset>[A-Za-z0-9_\-\u4e00-\u9fff]{0,30}?)(?:的)?(?:使用|访问|登录|操作)?权限"
    + r"(?P<status>(?:仍|尚|还)?(?:待确认|未确认)|(?:已|已经|现已)(?:正式)?(?:开通|启用|停用|撤销|收回))"
    + r"(?:的(?:回执|通知))?(?:[，,。；;](?P<tail>现在(?:可以|不能)使用))?[。.]?"
)
_DEVICE = re.compile(r"终端|工作站|服务器|集群|数据库|计算节点|仪器|设备|账号|账户|平台")
_REQUEST = re.compile(r"申请|办理|开通|启用|授权")
_PURPOSE = re.compile(r"(?:这次|此次|本次|这场|本场)([\u4e00-\u9fffA-Za-z0-9]{2,16})(?=[，,。；;、\s]|$)")
_TENTATIVE = re.compile(r"如果|假如|假设|是否|希望|请确认|尚不能确认|尚未确认|可能|预计|计划|打算")
_ACCESS_CLAUSE = re.compile(r"(?:权限(?:仍|尚|还)?(?:待确认|未确认)|权限(?:尚未|还未|未|已经|已)(?:正式)?(?:开通|启用|撤销|停用)|"
                            r"(?:没有已开通的|未获(?:得)?|没有)[^，；。]{1,24}权限)$")


def _record_text(item):
    return "。".join(item.get(key, "") for key in ("title", "content", "evidence"))


def _access_notice(message):
    match = _RECEIPT.fullmatch(message.strip())
    if not match or (match["asset"] and
                     (not _DEVICE.search(match["asset"]) or _TENTATIVE.search(match["asset"]))):
        return None
    status = match["status"]
    if "确认" in status:
        outcome = "pending"
    elif status.endswith(("停用", "撤销", "收回")):
        outcome = "revoked"
    else:
        outcome = "granted"
    if match["tail"] and match["tail"] != {"granted": "现在可以使用", "revoked": "现在不能使用"}.get(outcome):
        return None
    return outcome, match["asset"]


def _linked(task, resource, owner, asset):
    """A shared device kind alone cannot link a work request to another role."""
    task_text = _record_text(task)
    source_text = _record_text(owner) + "。" + resource["description"]
    if asset and asset not in source_text and resource["description"] not in ACCESS_DESCRIPTIONS.values():
        return False
    if resource["source_item_id"] == task["id"]:
        return True
    device_kinds = set(_DEVICE.findall(source_text)) & set(_DEVICE.findall(task_text))
    if not device_kinds:
        return False
    # Older records can have separate domain-local IDs for the request and the
    # dependent plan. Require the request to refer to that plan's purpose too.
    return any(purpose in source_text for purpose in _PURPOSE.findall(task_text))


def _access_only(description, owner):
    """Do not overwrite a composite record that also carries another restriction."""
    if description in ACCESS_DESCRIPTIONS.values():
        return True
    clauses = [s.strip() for s in re.split(r"[，,。；;]", description) if s.strip()]
    if not clauses or not _ACCESS_CLAUSE.search(clauses[0]) or re.search(r"且|同时|此外|另外|并", clauses[0]):
        return False
    owner_text = _record_text(owner)
    for clause in clauses[1:]:
        # Discard an old fallback/action label only if the pinned domain plan
        # already retains that action. Preserve unfamiliar compound records.
        subject = re.fullmatch(r"(.+)受限|(?:备用|备选|改做)(.+)", clause)
        if not subject or (subject[1] or subject[2]) not in owner_text:
            return False
    return True


def resolve(state, turn, route):
    """Return an evidence-backed candidate and native Wiki operations, or None."""
    notice = _access_notice(turn["user"])
    if notice is None or route not in ("research", "work"):
        return None
    outcome, asset = notice
    tasks = []
    for item in state[route]["items"]:
        if item["slot"] != "task":
            continue
        if item["status"] != "ACTIVE" and not (
            item["status"] == "DONE" and item.get("status_reason") == ACCESS_DESCRIPTIONS["granted"]
        ):
            continue
        task_text = _record_text(item)
        if _REQUEST.search(task_text) and (not asset or asset in task_text):
            tasks.append(item)
    if len(tasks) != 1:
        return None
    task = tasks[0]
    resources = state["shared_resource"]["multi_slots"]["compute_or_env_constraints"]
    matches = []
    for row in resources:
        desc = row["description"]
        if (row["status"] != "ACTIVE" or "权限" not in desc
                or row.get("source_domain") not in ("work", "research")):
            continue
        owner = next((i for i in state[row["source_domain"]]["items"]
                      if i["id"] == row.get("source_item_id") and i["status"] in ("ACTIVE", "PAUSED", "DONE")), None)
        if owner and _access_only(desc, owner) and _linked(task, row, owner, asset):
            matches.append(row)
    if len(matches) != 1:
        return None
    resource = matches[0]
    description = ACCESS_DESCRIPTIONS[outcome]
    # A new/pending application does not cancel an access grant already on file.
    if outcome == "pending" and (task["status"] == "DONE" or resource["description"] == ACCESS_DESCRIPTIONS["granted"]):
        return None
    candidate = {"target_domain": "shared_resource", "source_domain": route, "slot": "compute_or_env_constraints",
                 "summary": description, "evidence": turn["user"], "potential_invalidation": True}
    ops = [{"op": "UPDATE_SHARED", "domain": "shared_resource", "multi_add": [
        {"slot": "compute_or_env_constraints", "id": resource["id"], "description": description}]}]
    if outcome == "granted" and task["status"] == "ACTIVE":
        ops.append({"op": "UPDATE_STATUS", "domain": route, "target_id": task["id"],
                    "fields": {"status": "DONE", "status_reason": description, "checkpoint": None}})
    return candidate, ops
