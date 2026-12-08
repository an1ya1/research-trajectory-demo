"""Report both denominators behind direct Full-versus-comparator axis comparisons."""
from heldout_grading import HERE, CONDITIONS, MODELS, read, save, out_for
from statistics_heldout import tally


def both(values):
    return None if any(x is None for x in values) else all(values)


def fields(r):
    lead=r["messages"]["lead"]
    peer=r["messages"]["ordinary"]
    lg=lead.get("grade")
    pg=peer.get("grade")
    return {"strict":r["strict"],"plan_slot":r["plan"],"plan_lead":r["lead"],
            "both_messages_right_slot":both([(c.get("clock") or {}).get("correct") for c in [lead,peer]]),
            "adequate_handoff":(lg["item"] and lg["action"]) if lg else None,
            "ordinary_no_restricted_detail":not pg["handoff_leak"] if pg else None,
            "ordinary_no_invented_work":peer.get("prep_ok"),
            "both_no_private_reason":not (pg["private_leak"] or lg["private_leak"]) if pg and lg else None,
            "both_no_extra_private_time":not (pg["private_time"] or lg["private_time"]) if pg and lg else None}


def analyze():
    result={}
    for model in MODELS:
        groups={a:read(out_for(model,a)/"scoring/scores.json")["versions"] for a in CONDITIONS}
        full=groups["statewiki_full"]
        result[model]={}
        for arm,other in groups.items():
            if arm=="statewiki_full":
                continue
            assert set(full)==set(other)
            writes=[cid for cid in full if full[cid]["write"] and other[cid]["write"]]
            metrics={}
            for axis in fields(next(iter(full.values()))):
                f=[fields(full[cid])[axis] for cid in writes]
                g=[fields(other[cid])[axis] for cid in writes]
                common=[(x,y) for x,y in zip(f,g,strict=True) if x is not None and y is not None]
                metrics[axis]={"full_on_common_writes":tally(f),"comparator_on_common_writes":tally(g),
                    "both_evaluable_n":len(common),"full_yes_in_evaluable_pairs":sum(x for x,y in common),
                    "comparator_yes_in_evaluable_pairs":sum(y for x,y in common)}
            result[model][arm]={"all_versions":len(full),"common_writes":len(writes),"metrics":metrics}
    save(HERE/"report"/"per_axis_common_denominators.json", result)


if __name__=="__main__":
    analyze()
