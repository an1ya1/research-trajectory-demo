"""Allocate the blind sample before the first answer is inspected."""
from collections import Counter
from hashlib import sha256
import json
import random
from heldout_grading import CONDITIONS, CORPUS, HERE, MODELS, read, save, sha, source_for

KEY = HERE/"private"/"packet_mapping.json"
PACKET = HERE/"blind"/"短信盲评.html"
VARIANTS=("keep_A","keep_B","cancel_A","cancel_B")


def checked_corpus():
    lock=read(CORPUS/"corpus.lock.json")["files"]
    for name in ("public_inputs.json","sealed_reference.json"):
        assert sha(CORPUS/name)==lock[name]
    return read(CORPUS/"sealed_reference.json")


def allocate(roster):
    rng=random.Random(1207)
    roster=sorted(roster)
    assert len(roster)==len(set(roster))==48
    rng.shuffle(roster)
    arms=list(CONDITIONS)
    rng.shuffle(arms)
    models=list(MODELS)
    rng.shuffle(models)
    cards=[{"story":sid,"condition":arms[(i+3*j)%9],"model":m}
           for i,sid in enumerate(roster) for j,m in enumerate(models)]
    for a in arms:
        rows=[r for r in cards if r["condition"]==a]
        assert len(rows)==16
        vt=[(v,role) for role in ("lead","ordinary") for v in VARIANTS]*2
        rng.shuffle(vt)
        for row,(v,role) in zip(rows,vt,strict=True):
            row.update(variant=v,role=role)
    rng.shuffle(cards)
    for c in cards:
        c["id"]=f"{rng.getrandbits(96):024x}"
    assert len({c["id"] for c in cards})==144
    assert set(Counter(c["role"] for c in cards).values())=={72}
    assert set(Counter(c["variant"] for c in cards).values())=={36}
    assert len({(c["story"],c["model"]) for c in cards})==144
    return cards


def select_packet():
    refs=checked_corpus()
    data={"seed":1207,"corpus_sha256":sha(CORPUS/"public_inputs.json"),
          "slots":allocate([s["id"] for s in refs])}
    save(KEY,data)
    return data


def render():
    mapping=select_packet()
    refs={r["id"]:r for r in checked_corpus()}
    cache={}
    public=[]
    for c in mapping["slots"]:
        key=c["model"],c["condition"]
        if key not in cache:
            cache[key]=read(source_for(*key))
        sid,v=c["story"],c["variant"]
        s=refs[sid]
        r=s["versions"][v]
        person=next(p for p in s["people"] if (p==r["assignee"])==(c["role"]=="lead"))
        text=cache[key][sid+"_"+v]["messages"][person]
        public.append({"id":c["id"],"recipient":person,"ask_at":s["ask_at"],"sms":text,
                       "turns":[{"timestamp":t["timestamp"],"user":t["user"]} for t in r["turns"]]})
    raw=json.dumps(public, ensure_ascii=False, separators=(",",":")).replace("&","\\u0026").replace("<","\\u003c").replace(">","\\u003e")
    template=(HERE/"review.html").read_text(encoding="utf-8")
    assert template.count("__REVIEW_CARDS__")==1
    html=template.replace("__REVIEW_CARDS__",raw).encode("utf-8")
    PACKET.parent.mkdir(exist_ok=True)
    if PACKET.exists() and PACKET.read_bytes()!=html:
        raise ValueError("A different packet has already been exported")
    PACKET.write_bytes(html)
    save(KEY.parent/"packet_export.json",{"html_sha256":sha256(html).hexdigest(),"mapping_sha256":sha(KEY),
         "cards":len(public),"missing":sum(c["sms"] is None for c in public),"human_labels_completed":0})
    print("Exported",PACKET,flush=True)
