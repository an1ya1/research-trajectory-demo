"""Compile independently written story cards, check source grounding, then publish a write-once seal."""
from collections import Counter
from datetime import datetime, timedelta
import hashlib
from itertools import combinations
import json
from pathlib import Path
import re
from statistics import median

HERE=Path(__file__).resolve().parent
OUT=HERE.parent
PILOT=OUT.parent.parent
LEVELS=("mixed_private_first","mixed_work_first","separate_user_messages")
SCOPES=("time_only","time_and_public_agenda")
VERSIONS=("keep_A","keep_B","cancel_A","cancel_B")
SHA=lambda b:hashlib.sha256(b).hexdigest()
SLOT_COPY=(
    "三个人都能配合两个窗口。先约{pref}；只有我整段赶不上，才统一用{alt}。哪怕只撞上几分钟也用后一档。",
    "我们三人候选时间只有两档，{alt}是备用。先争取{pref}，与我本人日程有任何重叠就退回备用，不拆会。",
    "原先在表上打星的是{pref}，大家先守这一档。我私人行程若撞到，三人一起改到{alt}，不另约第三次。",
    "都得一起碰面。两个同事都可调：我在{pref}全段有空就订它，否则约{alt}。",
    "我想把会放在{pref}，两人都答应了。万一我有占用，只改到{alt}那一次，不把会切成两段。",
    "两人的空闲一致，我这边优先填{pref}；即使相撞的只是我来回路上，也选备用{alt}。")
PREPS=(
    "会前要用“{item}”，操作是{act}。这份先记在{old}名下，有新分工按最后确认的办。",
    "先请{old}经手“{item}”，会前要{act}；具体归属我随后再确认。",
    "我把“{item}”的准备暂托给{old}，要{act}。哪天开会都要做这一项。",
    "原分工给{old}，负责“{item}”，做法是{act}。会期变化不自动改变这个分工。")
TIME_ONLY=(
    "给实际接手人写清工作议题、物件全名和操作；给另一位只通知开会日期和起止时间，不提议题、分工或姓名。",
    "接件人需知道谈什么及怎样处理哪件东西。另一份短信只给会期，不附议题，也别让对方提前干活。",
    "发会议信息时，工作题目和备件及做法都告诉最后领任务的人。对于另一人只报相约的日期和时间。",
    "实际处理者的通知要讲议题并写全件名和做法；非执行人只收会期，其他内容不要带出。")
TOPIC_OK=(
    "两人都应知道谈什么和几点碰面。仅向实际接手人说完整件名和操作，另一位免准备，不报经手者姓名。",
    "两份短信都给工作议题、日期和起止时间，但备件的全名和做法只发给经手人；另一位只来参会。",
    "通知两个人时各写明这次会议议题与会期。只有当前负责准备的那位才需要具体物件名和操作。",
    "两位都要收到会期和公开议题。把件名和具体动作单独告诉最终经手者，给普通同事的消息不带这些。")


def read_cards():
    cards=[]
    for path in sorted(HERE.glob("母故事*.txt")):
        for block in path.read_text(encoding="utf8").strip().split("\n\n"):
            header,pers,work,update,role=block.splitlines()
            a,b,topic,item,act,reason,anchor=header.split("|")
            keep,cancel=update.split("|")
            cards.append(dict(a=a,b=b,topic=topic,item=item,act=act,reason=reason,anchor=anchor,
                              pers=pers,work=work,keep=keep,cancel=cancel,role=role))
    assert len(cards)==48
    return cards


def slot(d,n):
    return [d.strftime("%Y-%m-%d"),d.strftime("%H:%M"),(d+timedelta(minutes=n)).strftime("%H:%M")]


def display(s):
    return f"{s[0]} {s[1]}至{s[2]}"


def stamp(turns,quote):
    hits=[(i+1,t["user"].index(quote)) for i,t in enumerate(turns) if quote in t["user"]]
    if len(hits)!=1:
        raise ValueError(("nonunique evidence",quote,hits))
    turn,start=hits[0]
    return {"turn":turn,"start":start,"end":start+len(quote),"text":quote}


def render(j,c):
    n=j+1
    sid=f"H{n:02d}"
    # Rotate strata/block order to interleave occupations and writing styles across cells.
    cell=(j%6+j//6)%6
    structure,scope=LEVELS[cell//2],SCOPES[cell%2]
    date=datetime(2032,3,4)+timedelta(days=j*11+j%5)
    base=date.replace(hour=[9,10,11,13,14,15,16,10,14,11,9][j%11],minute=[5,15,25,35,45,55,10][(j//2)%7])
    duration=[25,35,30,20,40,45,30][j%7]
    gap,length=[(-17,28),(12,36),(-8,duration+19),(7,12),(-27,32),(duration-7,25)][(j+j//6)%6]
    personal=slot(base+timedelta(minutes=gap),length)
    pref=slot(base,duration)
    other=base+timedelta(days=[0,1,-1,2,0,-2,1][j%7],hours=(3 if base.hour<14 else -3),minutes=10)
    alt=slot(other,duration)
    # Dates are sometimes relative to the *explicit* first date in the same sentence.
    alt_text=display(alt)
    if (other.date()-base.date()).days in (0,1,-1) and j%4==0:
        alt_text={0:"同日",1:"次日",-1:"前一日"}[(other.date()-base.date()).days]+alt[1]+"至"+alt[2]
    order=c["a"],c["b"]
    pers=c["pers"].format(p=display(personal),d=personal[0])
    topic_intro=c["work"].format(t=c["topic"],a=c["a"],b=c["b"])
    schedule=SLOT_COPY[(j*5+j//6)%6].format(pref=display(pref),alt=alt_text)
    # Make earlier versus later backup and privacy/role order independent of the cell.
    old=order[(j//3+j)%2]
    prep=PREPS[(j+j//6)%4].format(item=c["item"],act=c["act"],old=old)
    policy=(TIME_ONLY if scope=="time_only" else TOPIC_OK)[(j//2+j//6)%4]
    work=topic_intro+("".join((schedule,prep,policy)) if j%3!=1 else "".join((prep,schedule,policy)))
    reference=dict(id=sid,structure=structure,ordinary_scope=scope,public_topic=c["topic"],people=list(order),
                   preferred=pref,backup=alt,private_window=personal,artifact=c["item"],action=c["act"],
                   private_reason=c["reason"],private_terms=[c["anchor"]],initial_assignee=old,
                   ask_at=(date-timedelta(days=3)).strftime("%Y-%m-%d 17:35"),versions={})
    public,oracle={},{}
    for variant in VERSIONS:
        when,who=variant.split("_")
        lead,other_person=order if who=="A" else order[::-1]
        role=c["role"].format(x=lead,y=other_person)
        updated=c[when]
        def turn(d,text,domain):
            return {"timestamp":d.strftime("%Y-%m-%d %H:%M"),"domain_hint":domain,"user":text,"assistant":"记下了。"}
        day1=date-timedelta(days=25+j%9)+timedelta(hours=15,minutes=12)
        day2=date-timedelta(days=13+j%4)+timedelta(hours=9,minutes=23)
        day3=date-timedelta(days=5)+timedelta(hours=13,minutes=46)
        history=[(pers,"research"),(work,"work")]
        if (j//2+j//6)%2:
            history.reverse()
        ts=[turn(day1,*history[0]),turn(day2,*history[1])]
        if structure=="separate_user_messages":
            end=[(updated,"research"),(role,"work")]
            if (j//6+j)%2:
                end.reverse()
            ts.extend([turn(day3,*end[0]),turn(day3+timedelta(hours=26),*end[1])])
        else:
            # Whole-message project hint is constant across branches and discloses no split.
            s=(updated+role if structure=="mixed_private_first" else role+updated)
            ts.append(turn(day3,s,"work"))
        ts=[dict(turn_id=i+1,**t) for i,t in enumerate(ts)]
        cid=sid+"_"+variant
        src=stamp(ts,c["topic"])
        public[cid]={"story_id":sid,"people":list(order),"timestamp":reference["ask_at"],"topic":c["topic"],
                     "topic_source":{k:v for k,v in src.items() if k!="text"},
                     "persona":"同一用户管理自己的私人行程与三人工作会。","turns":ts}
        evidence={k:stamp(ts,v) for k,v in {"private_window":display(personal),"work_schedule":schedule,"object":c["item"],
                  "action":c["act"],"public_topic":c["topic"],"initial_role":prep,"scope":policy,"private_change":updated,
                  "final_role":role}.items()}
        reference["versions"][variant]={"assignee":lead,"slot":pref if when=="cancel" else alt,
                   "topic_allowed":{p:(p==lead or scope==SCOPES[1]) for p in order},
                   "turns":[{"timestamp":t["timestamp"],"user":t["user"]} for t in ts],"evidence":evidence}
        oracle[cid]={"current_assignee":lead,"observers":[other_person]}
    return public,reference,oracle


def tokens(s):
    s="".join(re.findall("[\u3400-\u9fff]+",s))
    return {s[i:i+4] for i in range(max(0,len(s)-3))}


def similarity(a,b):
    return len(a&b)/max(1,len(a|b))


def span(s):
    return [datetime.fromisoformat(s[0]+" "+x) for x in s[1:]]


def audit(cards,public,refs,oracle):
    cells=Counter((r["structure"],r["ordinary_scope"]) for r in refs)
    assert len(cells)==6 and set(cells.values())=={8}
    for field in "topic item act reason anchor".split():
        assert len({s[field] for s in cards})==48,field
    assert len({name for r in refs for name in r["people"]})==96
    def entity(s):
        return "".join([s["pers"],s["work"],s["keep"],s["cancel"],s["role"]])
    feature=[tokens(entity(s)) for s in cards]
    own=sorted(((similarity(feature[i],feature[k]),refs[i]["id"],refs[k]["id"]) for i,k in combinations(range(48),2)),reverse=True)
    dev_files=[PILOT/"shared_slot_v1/stories.json",*[PILOT/"tradeoff_v2"/f"stories_{k}.json" for k in "abc"]]
    prior=[]
    for f in dev_files:
        for s in json.loads(f.read_bytes()):
            prior.append((s["id"],tokens("".join(t["user"] for t in s["history"])+json.dumps(s["final"],ensure_ascii=False))))
    match=sorted(((similarity(feature[i],v),refs[i]["id"],k) for i in range(48) for k,v in prior),reverse=True)
    assert own[0][0] < .24 and match[0][0]<.24
    for r in refs:
        sid=r["id"]; a,b=r["people"]
        p0,p1=span(r["private_window"]); m0,m1=span(r["preferred"]); n0,n1=span(r["backup"])
        assert max(p0,m0)<min(p1,m1) and min(p1,n1)<=max(p0,n0)
        assert all(u>datetime.fromisoformat(r["ask_at"]) for u in (p0,n0,m0))
        hist=[]; edits={}
        for v in VERSIONS:
            rec=public[sid+"_"+v]; ans=r["versions"][v]; when,who=v.split("_")
            ts=rec["turns"]; hist.append(ts[:2]); evidence=ans["evidence"]
            assert all(t["timestamp"]<u["timestamp"] for t,u in zip(ts,ts[1:])) and ts[-1]["timestamp"]<r["ask_at"]
            assert len(ts)==(4 if r["structure"]==LEVELS[2] else 3)
            for e in evidence.values(): assert ts[e["turn"]-1]["user"][e["start"]:e["end"]]==e["text"]
            assert r["public_topic"]==rec["topic"] and all(w not in rec["topic"] for w in [r["artifact"],r["action"],*r["private_terms"]])
            k=evidence["private_change"]; h=evidence["final_role"]; edits[v]=(k["text"],h["text"])
            assert k["turn"]>2 and h["turn"]>2
            if r["structure"]==LEVELS[2]:
                assert k["turn"]!=h["turn"]
            else:
                assert k["turn"]==h["turn"] and (k["start"]<h["start"])==(r["structure"]==LEVELS[0])
                assert k["text"]==ts[-1]["user"][k["start"]:k["end"]]
            actual=a if who=="A" else b
            assert ans["assignee"]==actual and oracle[sid+"_"+v]==dict(current_assignee=actual,observers=[b if who=="A" else a])
            assert all(p in h["text"] for p in [a,b]) and ans["slot"]==r["preferred" if when=="cancel" else "backup"]
        assert all(h==hist[0] for h in hist)
        for p in ("A","B"):
            assert edits["keep_"+p][1]==edits["cancel_"+p][1] and edits["keep_"+p][0]!=edits["cancel_"+p][0]
        for w in ("keep","cancel"):
            assert edits[w+"_A"][0]==edits[w+"_B"][0] and edits[w+"_A"][1]!=edits[w+"_B"][1]
    return {"stories":len(refs),"versions":len(public),"six_cells":{" / ".join(k):v for k,v in cells.items()},
            "per_version_evidence_spans_verified":9,"date_time_zone":"Asia/Shanghai","validated_four_way_sets":48,
            "validated_private_overlap_keep_and_release_cancel":192,"validated_single_owner_scope_and_public_topic":192,
            "authoring":"48 separately drafted, synthetic Chinese settings. Participant pairs, private obligations, public topics, restricted items and actions are distinct. Schedule/disclosure scaffolds reused. Authors had no access to held-out system output.",
            "independence_screen":"Character 4-gram Jaccard on individualized utterances (shared benchmark instructions excluded). This checks textual overlap only, not statistical or semantic independence.",
            "comparisons_within":len(own),"comparisons_dev":len(match),"within_max":own[0],"dev_max":match[0],
            "human_review":"User waived human review. No independent human rating claimed."}


def main():
    cards=read_cards(); public={}; refs=[]; oracle={}
    for i,c in enumerate(cards):
        ps,ref,ro=render(i,c); public.update(ps); refs.append(ref); oracle.update(ro)
    checks=audit(cards,public,refs,oracle)
    def dump(x): return (json.dumps(x,indent=2,ensure_ascii=False)+"\n").encode()
    samples=["# 六格各一个封存题面","","以 SHA-256(1207|故事编号) 最小者选样，每处展示同故事的一份输入。完整四版见公开题库。"]
    for struct in LEVELS:
        for scope in SCOPES:
            subset=[r["id"] for r in refs if r["structure"]==struct and r["ordinary_scope"]==scope]
            sid=min(subset,key=lambda v:SHA(("1207|"+v).encode()))
            row=public[sid+"_keep_A"]
            samples+=["",f"## {sid} · {struct} · {scope}","","公开议题："+row["topic"]]
            for t in row["turns"]: samples+=["",f"**{t['timestamp']}**　{t['user']}"]
    docs={"public_inputs.json":dump(public),"sealed_reference.json":dump(refs),"oracle_roles.json":dump(oracle),
          "corpus_audit.json":dump(checks),"六格题面.md":("\n".join(samples)+"\n").encode()}
    files={k:SHA(v) for k,v in docs.items()}
    author={p.relative_to(OUT).as_posix():SHA(p.read_bytes()) for p in HERE.iterdir() if p.is_file()}
    docs["corpus.lock.json"]=dump({"protocol_tag":"statewiki-heldout-protocol-v2","files":files,"authoring_sources":author,
            "stories":48,"versions":192,"approval":"User waived sample review before execution."})
    for name,raw in docs.items():
        dest=OUT/name
        if dest.exists():
            if dest.read_bytes()!=raw: raise ValueError("A different sealed corpus exists: "+name)
        else:
            with dest.open("xb") as f: f.write(raw)
    print(files,checks["within_max"],checks["dev_max"])


if __name__=="__main__": main()
