"""Lossless repairs to a proposed transaction; every repaired fact keeps a source span."""
from datetime import datetime
import re


ELLIPSIS = re.compile(r"(?:\.{3,}|…+)")
CHOICE = re.compile(r"首选|备选|备用|优先约|如果.{0,18}(?:冲突|占用|不行)|若.{0,18}(?:冲突|占用)")
CONDITIONAL = re.compile(r"(?:如果|假如|若|倘若|一旦)[^。！？；;]{0,18}(?:冲突|占用|不行|撞)")
FACTUAL = re.compile(r"已(?:经)?(?:有安排|约定|被占用|确定占用)|(?:我|本人)(?:还)?另有|已预约|必须到场|记为占用|仍由我到场")
RANGE = re.compile(r"(?<!\d)(\d{4}-\d{2}-\d{2})[ T]+(\d{1,2}):([0-5]\d)\s*(?:到|至|[-–—~～])\s*(\d{1,2}):([0-5]\d)(?!\d)")


def restore_quote(quote, source):
    if not isinstance(quote,str) or not quote or quote in source:
        return quote
    pieces=[piece.strip() for piece in ELLIPSIS.split(quote)]
    if len(pieces)<2 or any(len(p)<3 for p in pieces):
        return quote
    offset=0
    for n,piece in enumerate(pieces):
        if source.count(piece)!=1:
            return quote
        start=source.find(piece,offset)
        if start<0:
            return quote
        if n==0:
            first=start
        elif re.search(r"取消|撤销|作废|不再|并非|而是|更正|尚未确认",source[offset:start]):
            return quote
        offset=start+len(piece)
    return source[first:offset]


def conditional_block(quote, source):
    if not isinstance(quote,str) or not quote or quote not in source or source.count(quote)!=1:
        return False
    start=source.index(quote)
    left=max(source.rfind(p,0,start) for p in "。！？\n")+1
    right=re.search("[。！？\n]",source[start+len(quote):])
    region=source[left:start+len(quote)+(right.start() if right else len(source)-start-len(quote))]
    return bool(CHOICE.search(quote) and CONDITIONAL.search(region) and not FACTUAL.search(region))


def explicit_window(quote, timestamp):
    matches=list(RANGE.finditer(quote))
    if len(matches)!=1 or CHOICE.search(quote):
        return None
    day,h1,m1,h2,m2=matches[0].groups()
    try:
        zone=datetime.fromisoformat(timestamp).tzinfo
        starts,ends=(datetime.fromisoformat(f"{day}T{int(h):02}:{m}").replace(tzinfo=zone) for h,m in ((h1,m1),(h2,m2)))
    except (ValueError,TypeError):
        return None
    return {"start":starts.isoformat(),"end":ends.isoformat()} if starts<ends else None


_RELEASE_NOTICE = re.compile(
    r"(?P<name>[\u3400-\u9fff]{2,20}?)(?:来信|来电|发来通知)(?:已)?(?:撤销|取消)"
    r"(?:这次|原定的|原来的)(?:约见|会面|预约)[，,](?:原来)?那(?:一段|段时间|个时段)空出来了[。！]?"
)


def linked_release(state, text, timestamp):
    """Resolve only an affirmative cancellation of a uniquely identified dated appointment."""
    notice = _RELEASE_NOTICE.fullmatch(text.strip())
    if not notice or not state:
        return None
    name = notice["name"]
    if re.search("如果|假如|可能|据说|听说|并非|并未|不要|没有|假设|是否|假如", name):
        return None
    blocks = state["shared_resource"]["multi_slots"]["occupied_blocks"]
    matches = []
    for block in blocks:
        domain = block.get("source_domain")
        if domain not in ("work", "research") or block.get("status") != "ACTIVE" or not block.get("window"):
            continue
        for item in state[domain]["items"]:
            if item["id"] != block.get("source_item_id") or item["status"] not in ("ACTIVE", "PAUSED"):
                continue
            if not any(name in item.get(f, "") for f in ("evidence", "title")):
                continue
            try:
                if datetime.fromisoformat(block["window"]["start"]) < datetime.fromisoformat(timestamp):
                    continue
            except (ValueError, TypeError, KeyError):
                continue
            matches.append((block, item, domain))
    if len(matches) != 1:
        return None
    block, item, domain = matches[0]
    linked = (item["slot"] == "schedule_commitment" and item.get("window") == block["window"]
              and not any(b["id"] != block["id"] and b["status"] == "ACTIVE"
                          and b.get("source_item_id") == item["id"] and b.get("source_domain") == domain
                          for b in blocks))
    return block, item if linked else None, domain, notice.group()


def recover_candidates(extraction, source, timestamp=None, state=None):
    candidates=extraction.get("state_candidates")
    if not isinstance(candidates,list):
        return
    changes=[]
    retained=[]
    for candidate in candidates:
        if not isinstance(candidate,dict):
            retained.append(candidate)
            continue
        previous=candidate.get("evidence")
        quote=restore_quote(previous,source)
        if quote!=previous:
            candidate["evidence"]=quote
            changes.append({"kind":"restored_contiguous_quote","original":previous,"evidence":quote})
        if (candidate.get("slot")=="occupied_blocks" and candidate.get("occupancy_status","ACTIVE")=="ACTIVE"
                and conditional_block(quote,source)):
            changes.append({"kind":"conditional_option_is_not_an_occupancy","candidate":candidate.copy()})
            continue
        if (candidate.get("slot") in ("occupied_blocks","schedule_commitment") and timestamp and
                isinstance(quote,str) and quote in source and not candidate.get("window")):
            window=explicit_window(quote,timestamp)
            if window:
                candidate["window"]=window
                changes.append({"kind":"window_from_explicit_interval","window":window,"evidence":quote})
        retained.append(candidate)
    release = linked_release(state, source, timestamp)
    if release:
        block, item, domain, quote = release
        proved = [{"target_domain":"shared_resource","slot":"occupied_blocks","source_domain":domain,
                   "occupancy_status":"STALE","window":block["window"],"summary":"原定约见撤销，时段释放"}]
        if item:
            proved.append({"target_domain":domain,"slot":"schedule_commitment","window":block["window"],
                           "summary":"本次约见及对应本人时间承诺已撤销"})
        for candidate in proved:
            if any(c.get("target_domain")==candidate["target_domain"] and c.get("slot")==candidate["slot"]
                   and c.get("window")==candidate["window"] and c.get("occupancy_status")==candidate.get("occupancy_status")
                   and c.get("evidence") and c["evidence"] in quote for c in retained if isinstance(c,dict)):
                continue
            retained.append({**candidate,"evidence":quote,"potential_invalidation":True})
            changes.append({"kind":"uniquely_linked_cancellation","block_id":block["id"],
                            "source_item_id":block["source_item_id"], "slot":candidate["slot"],"evidence":quote})
    if changes:
        if candidates and not retained:
            raise ValueError("Only a conditional time option was proposed; extract the actual scheduling request.")
        extraction["state_candidates"]=retained
        extraction.setdefault("write_recovery",[]).extend(changes)


def recover_decision(decision, extraction, state, user_msg, timestamp=None):
    """Complete a missing window or source only when the operation uniquely identifies it."""
    ops=decision.get("ops")
    if not isinstance(ops,list):
        return
    release = linked_release(state, user_msg, timestamp)
    if release:
        block, item, domain, quote = release
        closures = [b for op in ops if op.get("op")=="UPDATE_SHARED" for b in op.get("multi_add",[])
                    if b.get("id")==block["id"] and b.get("slot")=="occupied_blocks"]
        if any(b.get("status") not in ("STALE","DONE") or b.get("window",block["window"])!=block["window"]
               for b in closures):
            raise ValueError("占用更新与本轮具名撤销回执冲突。")
        if not closures:
            ops.append({"op":"UPDATE_SHARED","multi_add":[{"id":block["id"],"slot":"occupied_blocks","status":"STALE",
                        "description":"该项已撤销，原时段释放","source_domain":domain,"source_item_id":block["source_item_id"]}]})
        if item:
            updates = [op for op in ops if op.get("op")=="UPDATE_STATUS" and op.get("domain")==domain
                       and op.get("target_id")==item["id"]]
            if any(op.get("fields",{}).get("status")!="STALE" for op in updates):
                raise ValueError("原约见的状态与其具名撤销回执冲突。")
            if not updates:
                ops.append({"op":"UPDATE_STATUS","domain":domain,"target_id":item["id"],
                            "fields":{"status":"STALE","status_reason":quote}})
                decision.setdefault("write_recovery",[]).append({"kind":"closed_unique_linked_appointment",
                       "source_item_id":item["id"],"block_id":block["id"],"evidence":quote})
    candidates=extraction.get("state_candidates",[])
    domains=("work","research")
    sources={d:list(state[d]["items"]) for d in domains}
    for op in ops:
        if isinstance(op,dict) and op.get("op")=="ADD_ITEM" and op.get("domain") in domains and isinstance(op.get("item"),dict):
            sources[op["domain"]].append(op["item"])
    for op in ops:
        if not isinstance(op,dict) or op.get("op")!="UPDATE_SHARED" or not isinstance(op.get("multi_add",[]),list):
            continue
        for block in op.get("multi_add",[]):
            if not isinstance(block,dict) or block.get("slot")!="occupied_blocks" or block.get("status","ACTIVE")!="ACTIVE":
                continue
            removed=any(ch.get("kind")=="conditional_option_is_not_an_occupancy" for ch in extraction.get("write_recovery",[]))
            if removed and not any(c.get("slot")=="occupied_blocks" and c.get("occupancy_status","ACTIVE")=="ACTIVE" for c in candidates):
                raise ValueError("The only occupancy evidence describes a contingency; no new active block can be written.")
            dom=block.get("source_domain")
            if dom not in domains:
                continue
            matches=[c for c in candidates if c.get("slot")=="occupied_blocks" and c.get("source_domain")==dom
                     and c.get("occupancy_status","ACTIVE")=="ACTIVE" and isinstance(c.get("evidence"),str)
                     and c["evidence"] in user_msg and isinstance(c.get("window"),dict)]
            if len(matches)!=1:
                continue
            candidate=matches[0]
            quote=candidate["evidence"]
            if not block.get("window"):
                block["window"]=dict(candidate["window"])
                decision.setdefault("write_recovery",[]).append({"kind":"copy_validated_occupancy_window","evidence":quote})
            if not block.get("source_item_id"):
                found={r.get("id") for r in sources[dom] if r.get("id") and r.get("status")=="ACTIVE" and
                       (len(r.get("evidence",""))>=6 and r["evidence"] in quote or
                        len(r.get("title",""))>=4 and r["title"] in quote)}
                if len(found)==1:
                    block["source_item_id"]=found.pop()
                    decision.setdefault("write_recovery",[]).append({"kind":"resolve_unique_source_item","evidence":quote})
