"""Record completed work at a user-requested billing pause without inventing missing answers."""
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from generate import HERE, MODELS, READS, atomic, case_generation, public_inputs, read


def inspect():
    rows=public_inputs()
    mem=READS/"mem0"
    good={p.stem for p in (mem/"reads").glob("*.json")}
    rejected={p.stem:read(p) for p in (mem/"missing").glob("*.json")}
    assert not good & rejected.keys()
    waiting=sorted(set(rows)-good-rejected.keys())
    for family,model in MODELS.items():
        dest=HERE/"runs"/model/"mem0"
        # No generator request is possible or permitted for a rejected write.
        for cid in rejected:
            if not (dest/"versions"/(cid+".json")).is_file():
                case_generation(cid,rows[cid],"mem0",None,dest)
    arms={}
    for model in MODELS.values():
        home=HERE/"runs"/model
        versions=[read(f)["answer"] for f in (home/"mem0/versions").glob("*.json")]
        arms[model]={"complete_conditions":sorted(p.parent.name for p in home.glob("*/answers.json")),
                     "mem0_terminal_count":len(versions),"mem0_plan_count":sum(isinstance(v["plan"],dict) for v in versions),
                     "mem0_sms_count":sum(t is not None for v in versions for t in v["messages"].values())}
    score=[read(p)["source"] for p in (HERE/"eval").glob("*/finished.json")]
    checkpoint={"timestamp_utc":datetime.now(timezone.utc).isoformat(),"protocol":"statewiki-heldout-protocol-v2",
        "local_corpus_tag":"statewiki-heldout-corpus-v2","provider_blocker":"Aliyun Qwen HTTP 400 overdue-payment",
        "decision":"resume same experiment after user restores service; incomplete cases remain pending",
        "complete_generation_conditions":sum(len(v["complete_conditions"]) for v in arms.values()),
        "complete_scoring_conditions":len(score),"completed_scores":[[x["model"],x["condition"]] for x in score],
        "mem0_writes":{"committed":sorted(good),"rejected":rejected,"pending":waiting},"generation":arms}
    atomic(HERE/"interim"/"billing_checkpoint.json",checkpoint)
    print(len(good),len(rejected),len(waiting),arms)


if __name__=="__main__":
    inspect()
