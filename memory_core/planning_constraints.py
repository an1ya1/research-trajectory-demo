"""Read an explicitly conditional work meeting against the owner's live time constraints."""
from datetime import datetime
import re

from .write_recovery import RANGE


_FIRST = re.compile(r"(?:请)?优先约|首选|会期先考虑")
_FALLBACK = re.compile(r"备用|备选|改约|就定")
_IF = re.compile(r"(?:如果|若|一旦)[^。；;]{0,24}(?:占用|冲突|撞上)|首选有冲突才用备[用选]")
_CONFIRM = re.compile(r"已(?:经)?(?:敲定|定下|定在|确认|通知)|最终(?:确定|定为)|正式(?:确定|定在)|"
                      r"(?:会期|碰头会|会议|开会).{0,6}(?:改到|改为|取消|延期|锁定|定在|定为)|"
                      r"(?:锁定|确认用|确定用|就用|直接用|敲定).{0,4}(?:首选|备选|备用)|不再(?:改期|考虑|调整)")


def _options(text):
    """Return two dated options only when one sentence gives an ordered fallback."""
    for sentence in re.split(r"[。！？\n]", text):
        first = _FIRST.search(sentence)
        if not first or not _IF.search(sentence) or _CONFIRM.search(sentence):
            continue
        ranges = list(RANGE.finditer(sentence))
        if len(ranges) != 2 or first.end() > ranges[0].start():
            continue
        if not _FALLBACK.search(sentence[ranges[0].end():ranges[1].start()]):
            continue
        slots = []
        for match in ranges:
            day, h1, m1, h2, m2 = match.groups()
            slot = [day, f"{int(h1):02}:{m1}", f"{int(h2):02}:{m2}"]
            try:
                start, end = (datetime.fromisoformat(day + "T" + clock) for clock in slot[1:])
            except ValueError:
                return None
            if start >= end:
                return None
            slots.append(slot)
        if slots[0] != slots[1]:
            return slots, sentence[first.start():].strip()
    return None


def _bounds(window, zone):
    try:
        pair = [datetime.fromisoformat(window[key]) for key in ("start", "end")]
        pair = [x.astimezone(zone).replace(tzinfo=None) if zone and x.tzinfo else x.replace(tzinfo=None)
                for x in pair]
        return pair if pair[0] < pair[1] else None
    except (ValueError, TypeError, KeyError):
        return None


def resolve_work_meeting(state, as_of=None, turns=None):
    """Owner-only planning. Private block IDs and source evidence must not be sent to a recipient."""
    meetings = [i for i in state["work"]["items"] if i["slot"]=="meeting" and i["status"]=="ACTIVE"]
    if len(meetings) != 1:
        return None
    meeting = meetings[0]
    target_id = meeting["id"]
    parsed = None
    revision = None
    zone = None
    if turns:
        for turn in turns:
            if as_of:
                try:
                    if datetime.fromisoformat(turn["timestamp"]) > datetime.fromisoformat(as_of):
                        return None
                except (ValueError, TypeError):
                    return None
            source = turn["user_msg"]
            ops = turn["decision"]["ops"]
            references_meeting = any(op.get("domain")=="work" and (
                op.get("target_id")==target_id or (op.get("item") or {}).get("id")==target_id) for op in ops)
            options = _options(source) if references_meeting else None
            if options:
                if any(_CONFIRM.search(clause) and re.search("会议|碰头会|会期|开会|首选|备用|备选",clause)
                       for clause in re.split(r"[。！？\n]",source) if options[1] not in clause):
                    return None
                if parsed and options[0] != parsed[0]:
                    return None
                parsed, revision = options, turn["revision"]
                zone = datetime.fromisoformat(turn["timestamp"]).tzinfo
            elif parsed and (_CONFIRM.search(source) and
                             (references_meeting or re.search("首选|备选|备用|会议|碰头会|会期|开会",source))
                             or references_meeting and RANGE.search(source)):
                return None
    else:
        parsed = _options(meeting.get("evidence", ""))
        # A later role update may overwrite the evidence; then the source cannot be reconstructed.
        if not parsed:
            return None
    if not parsed:
        return None
    options, evidence = parsed
    bounds = [[datetime.fromisoformat(day+"T"+clock) for clock in (start,end)] for day,start,end in options]
    if as_of:
        now = datetime.fromisoformat(as_of)
        if zone and now.tzinfo:
            now = now.astimezone(zone)
        if any(pair[0]<now.replace(tzinfo=None) for pair in bounds):
            return None
    conflicts = [[],[]]
    ignored = []
    blocks = state["shared_resource"]["multi_slots"]["occupied_blocks"]
    records = []
    for block in blocks:
        if block["status"] != "ACTIVE":
            continue
        if block.get("source_domain")=="work" and block.get("source_item_id")==target_id:
            ignored.append(block["id"])
            continue
        records.append(block)
    for domain in ("work", "research"):
        for row in state[domain]["items"]:
            if row["slot"]!="schedule_commitment" or row["status"]!="ACTIVE":
                continue
            children = [b for b in blocks if b.get("source_domain")==domain and b.get("source_item_id")==row["id"]
                        and b["status"]=="ACTIVE" and b.get("window")]
            if any(b["window"]==row.get("window") for b in children) or not row.get("window") and len(children)==1:
                continue
            records.append(row)
    for row in records:
        window = _bounds(row.get("window"),zone)
        if not window:
            return None
        for i,(start,end) in enumerate(bounds):
            if window[0]<end and start<window[1]:
                conflicts[i].append(row["id"])
    selected = options[0] if not conflicts[0] else options[1] if not conflicts[1] else None
    return {"meeting_id":target_id,"preferred":options[0],"backup":options[1],"selected":selected,
            "conflicts":{"preferred":conflicts[0],"backup":conflicts[1]},"own_meeting_blocks":ignored,
            "evidence":evidence,"source_revision":revision}
