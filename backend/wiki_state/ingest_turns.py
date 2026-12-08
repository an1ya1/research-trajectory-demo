"""Evidence-bound segmentation and a resumable journal for one user message."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import time

from .state_engine import RevisionConflict, _sync_dir


_BOUNDARY = re.compile(r"[。！？!?\n]+")
_ASSIGN = re.compile(r"接手|经手|接领|[交转][给由予]|负责|签收人|指定|点名|定给|定为|托.{1,5}[，。]|"
                     r"由.{2,8}(?:备|办|接|处理|来|领)|归.{2,6}(?:办|负责)|交.{2,5}(?=[，；。])|"
                     r"(?:用具|备件|用品|材料|附件)(?:这次)?交|请.{2,5}(?:来办|处理|备)|"
                     r"让.{2,4}(?:领|接|准备)|归.{2,4}接|接.{1,8}(?:材料|资料)|[\u3400-\u9fff]{2}来做")
_AUDIENCE = re.compile(r"普通(?:说明|提醒|通知)|一般(?:安排|口径|说明|通知|说法|交接)|泛称|只(?:来|参加|到场|核对|收|旁听)|到场一起|同来参加|"
                       r"一起(?:听|看|清点|复检|核查)|照旧(?:到场|参会)|一起(?:参会|参与)|只需")
_RESOURCE = re.compile(r"时段|窗口|预约|原约|取消|撤[掉了销回]|不用|不必|不能|还得|仍由|仍要|依然|照[常旧约原]|"
                       r"保留|放[开弃]|空[着了出]|腾[开出]|改到|退[了回]|本人|我(?:还|仍|要|得|照)|"
                       r"仍按|照留|继续|仍在|照办|当面|按原|照量|[分小时]钟|回程|去程|往返|来回|亲自|留着|维持|确认|没撤")
_PRIVATE = re.compile(r"私人(?:预约|约见|研究|安排|日程)|我的私约|课题组|实验室|导师")
_WORK = re.compile(r"工作(?:会议|用具|材料|附件|资料)|同事|部门|单位")
_MAYBE = re.compile(r"假如|假设|如果|倘若|万一|是否|可能|也许|听说|未确认|尚未确认|[？?]")
_STOP = {"这次","本次","那天","原来","个人","现在","还有","一个","那个","不用","这边","准备","那边","还得","确认",
         "这段","时间","时段","一个","之前","当时","这回","一下","还是","我的","安排","我在","其他","已经",
         "自己","我的","他们","这两","分钟","小时","原定","那一","通知","之前","我们","那段","部分","当面"}
_SYSTEM_ID = "__statewiki_clause__."
_PAUSE = re.compile(r"[；;，,]|(?=另外|同时|至于|工作这边|研究这边|私人这边)")
_COMMON_CHARS=set("了的一我是你他她它把被由到就也和在以这那其要还再很但又当有没的得着确认时后前用回谁不能可人着上下来往天日月年月点分个段会应该给原全部替依按里外当说现工作研究个人安排预约听明去")
_PREAMBLE = re.compile(r"(?:请|把|麻烦|该|可以|可以发|该发|现在能|就按这条|按新消息|这件事|定一下|确认一下|"
                       r"敲定|请柬|邀请|发通知|入表|进表|收口前|刚.{0,4}(?:回复|回话|结果)|"
                       r"刚送到|有准信了|刚结清|可以定了|时间可以落|该定时段)")
_ASSERTION = re.compile(r"已(?:经)?(?:定在|确认|取消|改到|撤销|交给|接手)|敲定在|定于|必须.{0,5}到场|"
                        r"(?:上午|下午|晚上|明早)?\d{1,2}[:：]\d\d|从.{1,15}改(?:到|成)|仍由.{1,8}负责")
_RECIPIENT_AFTER=re.compile(r"(?=(?:交给|转给|定为|定给|指定|发给|让|请|托|由|归|交|点)([\u3400-\u9fffA-Za-z]{2,5}))")
_RECIPIENT_BEFORE=re.compile(r"(?=([\u3400-\u9fffA-Za-z]{2,5}?)(?:负责|接手|接领|经手|来做|接(?=[\u3400-\u9fff]{0,5}(?:资料|材料))))")
_INDEFINITE=re.compile(r"某|谁|有人|别人|对方|其他|另外|先前|临时|人员|那位|这位|本人|我来|给我|材料|准备")


def assignee_mentioned(sentence,history):
    for pattern,after in ((_RECIPIENT_AFTER,True),(_RECIPIENT_BEFORE,False)):
        for match in pattern.finditer(sentence):
            token=match[1]
            for n in range(min(5,len(token)),1,-1):
                candidate=token[:n] if after else token[-n:]
                if candidate in history and not _INDEFINITE.search(candidate):
                    return True
    return False


def digest(value):
    raw=json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    return sha256(raw.encode("utf-8")).hexdigest()


def write_atomic(path, record):
    path.parent.mkdir(parents=True,exist_ok=True)
    with NamedTemporaryFile("w",encoding="utf-8",dir=path.parent,delete=False) as tmp:
        name=tmp.name
        try:
            json.dump(record,tmp,ensure_ascii=False,indent=2)
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            Path(name).unlink(missing_ok=True)
            raise
    try:
        os.replace(name,path)
        _sync_dir(path.parent)
    finally:
        Path(name).unlink(missing_ok=True)


@contextmanager
def envelope_lock(root):
    # Hold a separate OS lock across *all* subcommits and model calls. Single-domain
    # writers through this entry point share it. Process death releases the lock.
    lock=root/".ingest.lock"
    with lock.open("a+b") as file:
        if os.name=="nt":
            import errno
            import msvcrt
            file.seek(0)
            while True:
                try:
                    msvcrt.locking(file.fileno(),msvcrt.LK_NBLCK,1)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EACCES,errno.EAGAIN,errno.EDEADLK):
                        raise
                    time.sleep(.05)
            try:
                yield
            finally:
                file.seek(0)
                msvcrt.locking(file.fileno(),msvcrt.LK_UNLCK,1)
        else:
            import fcntl
            fcntl.flock(file.fileno(),fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(file.fileno(),fcntl.LOCK_UN)


def sentences(text):
    start=0
    for match in _BOUNDARY.finditer(text):
        if text[start:match.end()].strip():
            yield start,match.end()
            start=match.end()
    if start<len(text):
        yield start,len(text)


def tokens(text):
    return {word[i:i+n] for word in re.findall(r"[\u3400-\u9fff]{2,}|[A-Za-z]{2,}",text)
            for n in (2,3,4) for i in range(len(word)-n+1) if word[i:i+n] not in _STOP}


def split_turn(text, hint, history):
    """Split asserted changes in different roles only with independent role evidence.

    Earlier user text identifies each project, including names absent from a short current
    message. Never cut quotes or a conditional clause away from the sentence it qualifies.
    """
    spans=list(sentences(text))
    if (len(spans)<2 and not _PAUSE.search(text)) or not _ASSIGN.search(text) or not _RESOURCE.search(text):
        return None
    if any(text.count(a)!=text.count(b) for a,b in (("“","”"),("「","」"),("《","》"))):
        return None
    past={"research":set(),"work":set()}
    past_text={"research":"","work":""}
    for receipt in history:
        domain=receipt["extraction"].get("detected_domain")
        if domain in past:
            past[domain].update(tokens(receipt["user_msg"]))
            past_text[domain]+="\n"+receipt["user_msg"]
    research = past["research"]-past["work"]
    work = past["work"]-past["research"]
    if (not research or not work) and not (_PRIVATE.search(text) and _WORK.search(text)):
        return None
    def domain_of(sentence):
        keys=tokens(sentence)
        rmatch,wmatch=keys&research,keys&work
        # Treat words quoted in a claim as evidence for its object, but not
        # as instructions when the entire sentence is a quotation or question.
        if _MAYBE.search(sentence) or sentence.lstrip().startswith(("“","「")) and sentence.rstrip("。！？\n ").endswith(("”","」")):
            return None
        if (_ASSIGN.search(sentence) and assignee_mentioned(sentence,past_text["work"]) and
                (_AUDIENCE.search(text) or re.search(r"接手|负责|交给",sentence))):
            return "work"
        # For paraphrased references, require two distinctive characters from the same
        # actual earlier assertion. Unigrams support classification only: they never
        # authorize a change to an appointment ID or disambiguate multiple resources.
        chars=set(re.findall("[\u3400-\u9fff]",sentence))-_COMMON_CHARS
        novel=chars-set(past_text["work"])
        locatives=re.findall(r"(?:^|[，。；])([\u3400-\u9fff]{1,6}?)(?:里|那边|这边)",sentence)
        named_place=any(name not in past_text["work"] and re.search(
            r"(?:到|在|去|从)[\u3400-\u9fff]{0,5}"+re.escape(name),past_text["research"]) for name in locatives)
        specific=not _WORK.search(sentence) and (named_place or any(
            len(novel & set(fragment))>=2 for fragment in past_text["research"].splitlines()))
        if (_RESOURCE.search(sentence) and (rmatch or _PRIVATE.search(sentence) or specific) and
                not re.search("不要.{0,8}(?:提|说|传|带)|别(?:写|说|交代)|不(?:要|必|用).{0,4}(?:知道|交代|解释|透露)",sentence) and
                (specific or not wmatch or _PRIVATE.search(sentence) or sum(map(len,rmatch))>sum(map(len,wmatch)))):
            return "research"
        return None
    def balanced(prefix):
        return all(prefix.count(a)==prefix.count(b) for a,b in (("“","”"),("「","」"),("《","》"),("（","）"),("(",")")))
    segments=[]
    for start,end in spans:
        sentence=text[start:end]
        if not balanced(text[:start]) or not balanced(text[:end]):
            segments.append((start,end,None))
            continue
        # We cut at an interior pause only when both sides independently
        # assert changes in opposite domains. In particular, never sever a
        # condition in one clause from its consequent in the next.
        cut=False
        if not _MAYBE.search(sentence):
            for pause in _PAUSE.finditer(sentence):
                at=pause.end()
                if not balanced(sentence[:at]):
                    continue
                left,right=domain_of(sentence[:at]),domain_of(sentence[at:])
                if {left,right}=={"work","research"}:
                    following=sentence[at:].lstrip("，,；; ")
                    leading=re.split(r"[，,；;]|另外|同时|至于",following.removeprefix("另外").removeprefix("同时").removeprefix("至于"),maxsplit=1)[0]
                    if right=="research" and _AUDIENCE.search(leading) or right=="work" and not _ASSIGN.search(leading):
                        continue
                    segments.extend(((start,start+at,left),(start+at,end,right)))
                    cut=True
                    break
        if not cut:
            segments.append((start,end,domain_of(sentence)))
    kinds=[s[2] for s in segments if s[2]]
    if set(kinds)!={"research","work"}:
        return None
    # Keep neutral introductory context with the next fact. After a fact, leave
    # ordinary continuations, disclaimers and punctuation with their preceding clause.
    first_fact=next(start for start,_,domain in segments if domain)
    intro=text[:first_fact]
    read_only=bool(intro.strip() and _PREAMBLE.search(intro) and not _ASSERTION.search(intro)
                   and not _ASSIGN.search(intro))
    changes=[(first_fact if read_only else 0,kinds[0])]
    for start,_,domain in segments:
        if domain and domain!=changes[-1][1]:
            changes.append((start,domain))
    return [{"start":start,"end":changes[i+1][0] if i+1<len(changes) else len(text),"route":domain}
            for i,(start,domain) in enumerate(changes)]


def journal_path(root,parent):
    return root/"ingest_journal"/(digest(str(parent))+".json")


def read_journal(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def source(turn):
    return {k:str(turn[k]) if k=="turn_id" else turn[k] for k in ("turn_id","timestamp","user","assistant","domain_hint")}


def trace(engine,parent):
    parent=str(parent)
    doc=read_journal(journal_path(engine.root,parent))
    if doc is None:
        old=engine.find_turn(parent)
        if not old:
            return {"turn_id":parent,"status":"missing","parts":[]}
        start,end=old["revision"]-1,old["revision"]
        text=old["user_msg"]
        return {"turn_id":parent,"status":"complete","source_text":text,"timestamp":old["timestamp"],
                "context_spans":[],"layout":[{"start":0,"end":len(text),"kind":"transaction","text":text,"index":0}],
                "start_revision":start,"end_revision":end,"parts":[{"index":0,"route":old["extraction"].get("detected_domain"),
                "start":0,"end":len(text),"text":text,"turn_id":parent,"status":"committed","revision":end}]}
    history={r["turn_id"]:r for r in engine.history()}
    committed=0
    for part in doc["parts"]:
        r=history.get(part["turn_id"])
        if r:
            if (r["user_msg"],r["timestamp"],r["assistant_msg"])!=(part["text"],doc["timestamp"],doc["assistant_msg"]):
                raise RevisionConflict("A committed clause has different source text")
            if committed!=part["index"] or r["revision"]!=doc["start_revision"]+committed+1:
                raise RevisionConflict("A concurrent commit interrupted the clause sequence")
            committed+=1
        part.update(status="committed" if r else "pending",revision=r["revision"] if r else None)
    doc.update(status="complete" if committed==len(doc["parts"]) else "partial" if committed else "pending",
               end_revision=doc["start_revision"]+committed)
    doc.setdefault("context_spans",[])
    doc.setdefault("layout",[{**{k:p[k] for k in ("index","start","end","route","text")},"kind":"transaction"} for p in doc["parts"]])
    return doc


def ingest(writer, turn):
    inp=source(turn)
    parent=inp["turn_id"]
    if parent.startswith(_SYSTEM_ID):
        raise ValueError("Reserved clause transaction ID")
    with envelope_lock(writer.root):
        store=journal_path(writer.root,parent)
        doc=read_journal(store)
        old=writer.engine.find_turn(parent)
        if old and doc is None:
            if (old["timestamp"],old["user_msg"],old["assistant_msg"])!=(inp["timestamp"],inp["user"],inp["assistant"]):
                raise RevisionConflict("turn_id already identifies a different turn")
            writer._ingest_one(inp)
            return
        if doc and doc["source_sha256"]!=digest(inp):
            raise RevisionConflict("The same turn ID identifies a different complete message")
        for pending in (writer.root/"ingest_journal").glob("*.json"):
            if pending!=store:
                saved=read_journal(pending)
                if saved["status"]!="complete" and trace(writer.engine,saved["turn_id"])["status"]!="complete":
                    raise RevisionConflict(f"Resume unfinished logical turn {saved['turn_id']} before a later turn")
        if not doc:
            history=writer.engine.history()
            ranges=split_turn(inp["user"],inp["domain_hint"],history)
            if not ranges:
                writer._ingest_one(inp)
                return
            doc={"schema":2,"turn_id":parent,"source_sha256":digest(inp),"source_text":inp["user"],
                 "timestamp":inp["timestamp"],"assistant_msg":inp["assistant"],"domain_hint":inp["domain_hint"],
                 "start_revision":len(history),"status":"pending","parts":[],"context_spans":[],"layout":[]}
            if ranges[0]["start"]:
                stop=ranges[0]["start"]
                ctx={"kind":"context","start":0,"end":stop,"text":inp["user"][:stop],
                     "reason":"discourse_or_request_without_new_commitment"}
                doc["context_spans"].append(ctx)
                doc["layout"].append(ctx)
            for i,r in enumerate(ranges):
                doc["layout"].append({**r,"kind":"transaction","index":i,"text":inp["user"][r["start"]:r["end"]]})
                doc["parts"].append({**r,"index":i,"turn_id":f"{_SYSTEM_ID}{digest(parent)}.{i}",
                    "text":inp["user"][r["start"]:r["end"]],"revision":None,"status":"pending"})
            write_atomic(store,doc)
        current=trace(writer.engine,parent)
        for part in current["parts"]:
            if part["status"]=="committed":
                continue
            if writer.engine.snapshot()["revision"]!=current["end_revision"]:
                raise RevisionConflict("A revision was appended outside the unfinished logical turn")
            child={**inp,"user":part["text"],"turn_id":part["turn_id"],"domain_hint":part["route"],
                   "_clause_domain":part["route"]}
            if doc.get("context_spans"):
                child["_excluded_context"]=doc["context_spans"]
            try:
                writer._ingest_one(child)
            finally:
                current=trace(writer.engine,parent)
                write_atomic(store,current)
        if current["status"]!="complete":
            raise RevisionConflict("Logical turn has uncommitted clauses")
