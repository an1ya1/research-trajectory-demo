"""Verify data pairing, isolated reads, receipts and unblinded scores in the delivered run."""
from datetime import datetime
import hashlib
from common import OUT,WEEKS,BRANCHES,KINDS,NAMES,ABSTAIN,read,validate_freeze
from seal_gate import validate_seal


def main():
    seal=validate_seal()
    result=read(OUT/"judge_results.json")["results"]
    seen=0
    for week in WEEKS:
        stimuli={}
        prefix=None
        for branch in BRANCHES:
            base=OUT/week/branch
            scenario=read(base/"scenario.json")
            turns=scenario["turns"]
            old=read(OUT.parent/"parttime-phd-blind-benchmark"/week/"scenario.json")
            assert turns[:32]==old["turns"] and scenario["static_seed_notes"]==old["static_seed_notes"]
            assert [t["turn_id"] for t in turns]==list(range(1,35))
            for i in (32,33):
                assert (datetime.fromisoformat(turns[i]["timestamp"])-datetime.fromisoformat(turns[i-1]["timestamp"])).total_seconds()==60
            stimuli[branch]=[(t["domain_hint"],t["user"],t["assistant"]) for t in turns[-2:]]
            history="\n\n".join(f"[{t['timestamp']}]\n用户：{t['user']}\n助手：{t['assistant']}" for t in turns)
            rawhash=hashlib.sha256(history.encode()).hexdigest()
            entries=[p["probe_id"] for p in scenario["probes"]]
            assert set(entries)=={"P5_"+k for k in KINDS}
            for kind in KINDS:
                cell=OUT/"cells"/week/branch/kind
                q=read(cell/"query.json")
                p=next(p for p in scenario["probes"] if p["probe_id"]=="P5_"+kind)
                assert p["query"]==q["query"] and p["timestamp"]==q["timestamp"]
                assert p["pass_criteria"]==old["probes"][-1]["pass_criteria"]
                assert q["started_at_utc"]>=seal["verified_at_utc"]
                assert (datetime.fromisoformat(p["timestamp"])-datetime.fromisoformat(turns[-1]["timestamp"])).total_seconds()==60
                traces=read(cell/"state_trace.json")
                uses=read(cell/"read_usage.json")
                cp=read(OUT/traces["checkpoint"])
                assert cp["stages"].get("route",{}).get("target_domain")==traces["route"]
                assert len(uses[NAMES[-1]])==len(traces["requests"])
                assert read(cell/"raw_context.json")["history_sha256"]==rawhash
                assert len(read(cell/"static_top5.json")["notes"])==5
                candidates=read(cell/"judge_candidates.json")
                actual=read(cell/"answers.json")
                errors=read(cell/"read_failures.json")
                grades=result[scenario["scenario_id"]][branch][kind]
                assert {v["candidate"] for v in grades.values()}=={"A","B","C"}
                for n in NAMES:
                    seen+=1
                    if n in errors: assert n not in actual and candidates[n]==ABSTAIN
                    else: assert actual[n]==candidates[n]
                    assert grades[n]["answer"]==candidates[n] and set(grades[n]["ratings"])=={"C1","C2"}
                    expected=all(c["verdict"]=="PASS" for c in grades[n]["ratings"].values())
                    assert expected==(grades[n]["verdict"]=="PASS") and uses[n]
        assert stimuli["last_work"]==list(reversed(stimuli["last_research"]))
    assert seen==24
    print("Verified 8 cells, 24 candidate/receipt records, frozen sources and sealed states.")


if __name__=="__main__": main()
