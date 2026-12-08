"""Reconstruct delivered outputs, fairness and intervention checks from immutable receipts."""
from collections import Counter
from functools import lru_cache
from hashlib import sha256
import json
from generate import HERE, MODELS, RECEIPTS, EXTERNAL, dev, digest, fair_io, public_inputs, read, atomic


@lru_cache(maxsize=2048)
def receipt(h):
    data=read(RECEIPTS/h[:2]/(h+".json"))
    assert digest([data["endpoint"],data["request"]])==h and data["request_sha256"]==h
    return data


def unpack(h):
    doc=receipt(h)
    system,user=doc["request"]["messages"][:2]
    meta,body=user["content"].split(dev.MEMORY_SEPARATOR,1)
    assert body.endswith(dev.MEMORY_END)
    return system["content"],json.loads(meta),body[:-len(dev.MEMORY_END)]


def adopted(trace):
    if not trace or not trace.get("served"):
        return None
    rec=receipt(trace["served"])["attempts"][-1]
    return rec.get("content") if rec["status"]=="ok" else None


def audit():
    rows=public_inputs()
    comps=fair_io.registration()["comparison_matrix"]["conditions"]
    counters=Counter()
    for model in MODELS.values():
        data={}
        for arm in comps:
            home=HERE/"runs"/model/arm
            answers=read(home/"answers.json")
            assert answers.keys()==rows.keys()
            data[arm]={}
            for cid,row in rows.items():
                record=read(home/"versions"/(cid+".json"))
                assert record["source_sha256"]==digest(row) and record["answer"]==answers[cid]
                data[arm][cid]=record
                ans=answers[cid]
                actual=adopted(record["plan"])
                try:
                    obj=json.loads(actual) if actual else None
                except ValueError:
                    obj=None
                assert (obj if isinstance(obj,dict) else None)==ans["plan"]
                chosen=dev.common.valid_slot([(ans["plan"] or {}).get(k) for k in ("date","start","end")])
                shared=[]
                for person in (None,*row["people"]):
                    trace=record["plan"] if person is None else record["drafts"].get(person)
                    if person:
                        assert adopted(trace)==ans["messages"][person]
                    if not trace or not trace.get("first"):
                        continue
                    if arm in EXTERNAL or arm=="statewiki_1pass":
                        assert not trace["retry"]
                    first=trace["first"]
                    system,meta,evidence=unpack(first)
                    assert receipt(first)["request"]["model"]==model
                    assert meta["public_header"]==fair_io.public_header(row["people"],row["topic"],person)
                    expected=dev.common.drafts.SYSTEM if person else dev.common.joint.previous.pilot.PLAN
                    assert system==expected
                    assert sha256(evidence.encode()).hexdigest()==trace["budget"]["memory_sha256"]
                    assert trace["budget"]["tokens_after"]<=4096
                    counters["model_inputs_checked"]+=1
                    if person:
                        if arm=="without_shared_slot":
                            assert "selected_meeting" not in meta and "meeting" not in json.loads(evidence)
                            counters["slot_removed"]+=1
                        else:
                            assert meta["selected_meeting"]==chosen
                        if arm=="without_recipient_projection":
                            shared.append(evidence)
                if len(shared)==2:
                    assert shared[0]==shared[1]
                    counters["unscoped_recipient_pairs_identical"]+=1
                counters["versions"]+=1
        for cid in rows:
            first=data["statewiki_1pass"][cid]
            full=data["statewiki_full"][cid]
            assert (first.get("plan") or {}).get("first")==(full.get("plan") or {}).get("first")
            if first["answer"]["plan"]==full["answer"]["plan"]:
                for person in rows[cid]["people"]:
                    assert first["drafts"].get(person,{}).get("first")==full["drafts"].get(person,{}).get("first")
            counters["paired_plan_inputs"]+=1
    usage={}
    for f in RECEIPTS.glob("*/*.json"):
        d=read(f)
        counter=usage.setdefault(d["request"]["model"],Counter())
        counter["unique_requests"]+=1
        for r in d["attempts"]:
            counter["physical_calls"]+=1
            counter[r["status"]]+=1
            if r.get("usage"):
                for k in ("prompt_tokens","completion_tokens"):
                    counter[k]+=r["usage"].get(k,0)
    assert counters["versions"]==27*192
    output={"checks":dict(counters),"generation_only_usage":usage}
    atomic(HERE/"report"/"generation_audit.json",output)
    print(output)


if __name__=="__main__":
    audit()
