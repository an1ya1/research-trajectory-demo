"""Recover a misrouted confirmation or cancellation of a named existing appointment."""
from copy import deepcopy
from datetime import datetime
from difflib import SequenceMatcher
import re


_REFERENCE = re.compile(r"(?P<name>[\u3400-\u9fffA-Za-z0-9]{2,20}?)(?:那次|这次|的|原定的)(?:约见|预约|会面)"
                        r"(?P<change>维持原(?:来|定)的?时段|时间不变|照常进行|已(?:经)?取消|已经撤销|正式取消)"
                        r"(?:[，,](?P<tail>我照约去|我按原约去|原来留出的时段我可以另排|原来的时段空出来了|我不用再去))?[。！!]?$")
_UNSURE=re.compile(r"如果|假如|听说|也许|据说|可能|并非|不是|没有|是否|转述|示例|假设")
_CLOSE=re.compile(r"取消|撤(?:掉|了|回|销)|放[开掉]|腾[开出]|空[了着出]|不用(?:我|再|去|等|出发|走|守|留|坐|上)|不(?:必|占了)|停办|不用.+了|整档让出")
_KEEP=re.compile(r"维持|照(?:约|常|旧)|还(?:有效|得|要)|仍[按需由要]|没(?:动|变|撤)|不变|保留|留(?:够|着|出来)|依然|按(?:原约|原号|票面)|重新确认")
_ALTER=re.compile(r"改到|提前到.{0,12}[:：]|改为|换到|挪到|不过|但是|其实|除非|假如|如果|是否|可能|据说|听说|\?")
_GENERIC=re.compile(r"约见|预约|时段|时间|原来|私约|私人|那一|半小时|小时|分钟|不用|还要|必须|安排|已经|工作|这次|只有|我还|我得|我要|原定|自己|号的|去的|仍由|参加|材料|先前|现场|按原")


def resource_context(state,history,text,route,stamp):
    """Current resource ID → source item → actual earlier user assertion; these are not new evidence."""
    result=[]
    for block in state["shared_resource"]["multi_slots"]["occupied_blocks"]:
        if block.get("source_domain")!=route or block["status"]!="ACTIVE" or not block.get("window"):
            continue
        item=next((i for i in state[route]["items"] if i["id"]==block.get("source_item_id") and
                   i["status"] in ("ACTIVE","PAUSED","IMPACTED")),None)
        if not item:
            continue
        try:
            if datetime.fromisoformat(block["window"]["end"])<datetime.fromisoformat(stamp):
                continue
        except (ValueError,TypeError,KeyError):
            continue
        for r in history:
            if r["extraction"].get("detected_domain")!=route or not any(
                    op.get("op")=="UPDATE_SHARED" and any(b.get("id")==block["id"] and b.get("slot")=="occupied_blocks"
                    and b.get("source_item_id",item["id"])==item["id"] for b in op.get("multi_add",[]))
                    for op in r["decision"]["ops"]):
                continue
            old=r["user_msg"]
            descriptions=" ".join(str(v or "") for v in (item.get("title"),item.get("evidence"),item.get("content"),block.get("description")))
            spans=[]
            for match in SequenceMatcher(None,text,old,autojunk=False).get_matching_blocks():
                span=text[match.a:match.a+match.size]
                for token in re.findall(r"[\u3400-\u9fffA-Za-z]{2,}",span):
                    for term in re.split(_GENERIC,token):
                        if len(term)>=2 and term in descriptions:
                            spans.append(term)
            quotes=[v for v in re.findall(r"[“《「]([^”》」]{2,32})[”》」]",text) if v in old and v in descriptions]
            result.append({"domain":route,"source_revision":r["revision"],"source_text":old,"block_id":block["id"],
                           "source_item_id":item["id"],"source_title":item["title"],"window":block["window"],
                           "overlap":sorted(set(spans)|set(quotes),key=lambda x:(-len(x),x)),"quoted_anchors":quotes})
            break
    return result


def referenced_change(state,history,text,route,stamp):
    """A broader dated appointment restatement with a distinctive, independently witnessed source label."""
    if _ALTER.search(text):
        return None
    keep,close=bool(_KEEP.search(text)),bool(_CLOSE.search(text))
    if keep==close:
        return None
    contexts=resource_context(state,history,text,route,stamp)
    others=resource_context(state,history,text,"work" if route=="research" else "research",stamp)
    matches=[]
    for candidate in contexts:
        rivals=[r for r in contexts+others if r["block_id"]!=candidate["block_id"]]
        accepted=[a for a in candidate["overlap"] if (len(a)>=3 or a in candidate["quoted_anchors"] or
            re.fullmatch(r"[\u3400-\u9fff]{1,2}(?:叔|姨|婶|老师|师傅)",a)) and all(
            a not in r["source_text"] for r in rivals)]
        if accepted:
            matches.append((candidate,accepted[0]))
    if len(matches)!=1:
        return None
    c,name=matches[0]
    # A cited resource linked to a multi-window project cannot establish that every block changed.
    if any(x["source_item_id"]==c["source_item_id"] and x["block_id"]!=c["block_id"] for x in contexts):
        return None
    block=next(b for b in state["shared_resource"]["multi_slots"]["occupied_blocks"] if b["id"]==c["block_id"])
    item=next(i for i in state[route]["items"] if i["id"]==c["source_item_id"])
    return {**c,"name":name,"target_status":"STALE" if close else "ACTIVE","evidence":text,
            "close_source_schedule":close and item["slot"]=="schedule_commitment" and item.get("window")==c["window"],
            "original_description":block["description"],"reference_method":"literal_overlap_in_three_sources"}


def proof(state, history, text, route, stamp):
    m=_REFERENCE.fullmatch(text.strip())
    if not m or _UNSURE.search(text):
        return None
    name=m["name"]
    cancelled=bool(re.search("取消|撤销",m["change"]))
    if m["tail"] and (bool(re.search("另排|空出|不用",m["tail"]))!=cancelled):
        return None
    matches=[]
    blocks=state["shared_resource"]["multi_slots"]["occupied_blocks"]
    for block in blocks:
        dom=block.get("source_domain")
        if block["status"]!="ACTIVE" or dom not in ("research","work") or not block.get("window"):
            continue
        source=next((i for i in state[dom]["items"] if i["id"]==block.get("source_item_id") and i["status"] in ("ACTIVE","PAUSED")),None)
        if not source or not any(name in (x or "") for x in (source.get("title"),source.get("evidence"),block.get("description"))):
            continue
        # Verify who or what this event was about in the actual message where this
        # block was written, not only an assistant's abstract/title or project label.
        witnesses=[r for r in history if name in r["user_msg"] and r["extraction"].get("detected_domain")==dom and any(
            op.get("op")=="UPDATE_SHARED" and any(b.get("id")==block["id"] and b.get("slot")=="occupied_blocks"
                and b.get("source_item_id",source["id"])==source["id"] for b in op.get("multi_add",[]))
            for op in r["decision"]["ops"])]
        if not witnesses:
            continue
        matches.append((block,source,dom,witnesses[-1]))
    if len(matches)!=1:
        return None
    b,item,dom,witness=matches[0]
    if dom!=route:
        return None
    try:
        if datetime.fromisoformat(b["window"]["start"])<datetime.fromisoformat(stamp):
            return None
    except (TypeError,ValueError,KeyError):
        return None
    close_item=cancelled and item["slot"]=="schedule_commitment" and item.get("window")==b["window"] and not any(
        other["id"]!=b["id"] and other["status"]=="ACTIVE" and other.get("source_domain")==dom and
        other.get("source_item_id")==item["id"] for other in blocks)
    return {"domain":dom,"name":name,"source_item_id":item["id"],"block_id":b["id"],"window":dict(b["window"]),
            "target_status":"STALE" if cancelled else "ACTIVE","source_revision":witness["revision"],
            "source_text":witness["user_msg"],"evidence":m.group(),"close_source_schedule":close_item,
            "original_description":b["description"]}


def reconcile(extraction, ref, current_domain):
    """Only repair a pure source disagreement, never a contradictory fact or proposed interval."""
    if not ref:
        return None
    dom=ref["domain"]
    c=extraction.get("state_candidates",[])
    if (len(c)!=1 or not isinstance(c[0],dict) or c[0].get("target_domain")!="shared_resource" or
            c[0].get("slot")!="occupied_blocks" or c[0].get("occupancy_status")!=ref["target_status"] or
            extraction.get("detected_domain")==dom and c[0].get("source_domain",dom)==dom):
        return None
    original=c[0]
    if (not original.get("evidence") or original["evidence"] not in ref["evidence"] or
            original.get("window") not in (None,ref["window"]) or
            any(original.get(key) not in (None,ref["block_id"]) for key in ("id","target_id","resource_id")) or
            original.get("source_item_id") not in (None,ref["source_item_id"])):
        return None
    extraction["appointment_reference"]={"original":deepcopy(extraction),"proof":ref}
    switch=bool(current_domain and current_domain!=dom)
    extraction.update(detected_domain=dom,domain_switch={"occurred":switch,"from_domain":current_domain if switch else None,
                                                         "to_domain":dom if switch else None})
    closed=ref["target_status"]=="STALE"
    summary="具名预约已取消，释放原时段" if closed else "本人确认仍按原约到场，保留原时段"
    candidates=[{"target_domain":"shared_resource","slot":"occupied_blocks","source_domain":dom,"summary":summary,
                 "occupancy_status":ref["target_status"],"window":ref["window"],"evidence":ref["evidence"],
                 "potential_invalidation":closed}]
    ops=[{"op":"UPDATE_SHARED","multi_add":[{"slot":"occupied_blocks","id":ref["block_id"],"source_domain":dom,
           "source_item_id":ref["source_item_id"],"status":ref["target_status"],"window":ref["window"],
           "description":ref["original_description"]+"（"+summary+"）"}]}]
    if ref["close_source_schedule"]:
        candidates.append({"target_domain":dom,"slot":"schedule_commitment","window":ref["window"],"evidence":ref["evidence"],
                           "summary":"本人取消这段约见","potential_invalidation":True})
        ops.append({"op":"UPDATE_STATUS","domain":dom,"target_id":ref["source_item_id"],
                    "fields":{"status":"STALE","status_reason":ref["evidence"]}})
    extraction["state_candidates"]=candidates
    return ops
