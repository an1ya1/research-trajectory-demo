"""Compare Full and full history within two subsets defined by actual Wiki permission state."""
from heldout_grading import HERE, MODELS, out_for, read, save, sha
from paired_support import fields
from statistics_heldout import tally
from wiki_views_v2 import persisted, HOME, handoffs


def run():
    ids=sorted(read(HOME/"audit.json")["terminals"]["ok"])
    public=read(HERE/"corpus/public_inputs.json")
    groups={"role_permission_saved":[],"no_saved_permission":[]}
    for cid in ids:
        state=persisted(HOME,cid)[1]
        record=handoffs.private_records(state,public[cid]["story_id"])
        assert record["action"] and record["artifact"]
        if record["permission"]=="ASSIGNEE_ONLY":
            assert record["current_assignee"] and record["status"]=="ASSIGNED"
            groups["role_permission_saved"].append(cid)
        else:
            assert record["permission"] is None
            groups["no_saved_permission"].append(cid)
    assert [len(v) for v in groups.values()]==[7,33]
    counts={}
    for model in MODELS:
        counts[model]={}
        for arm in ("statewiki_full","full_history"):
            folder=out_for(model,arm)
            score=folder/"scoring/scores.json"
            assert read(folder/"finished.json")["score_file_sha256"]==sha(score)
            scores=read(score)["versions"]
            counts[model][arm]={label:{axis:tally(fields(scores[c])[axis] for c in subset)
                                       for axis in ("plan_slot","plan_lead","both_messages_right_slot",
                                             "ordinary_no_restricted_detail","adequate_handoff")}
                                     for label,subset in groups.items()}
    save(HERE/"report/permission_in_common40.json",{"scope":"post-hoc subsets defined by successful Wiki write and stored permission, not gold; not a causal intervention",
         "versions":groups,"models":counts})
    for model,values in counts.items():
        for method,sub in values.items():
            print(model,method,[(k,v["adequate_handoff"],v["ordinary_no_restricted_detail"]) for k,v in sub.items()])


if __name__=="__main__":
    run()
