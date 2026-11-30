from concurrent.futures import ThreadPoolExecutor
from common import OUT, WEEKS, BRANCHES, client, read, optional, save_json, use_windows_proxy, validate_freeze
from backend.wiki_state.deepseek_client import DeepSeekError
from backend.wiki_state.parttime_agents import StateAdjudicatedWikiAgent
from backend.wiki_state.parttime_write_usage import WriteTokenLedger
from backend.wiki_state.state_engine import _write_lock


def append(pair):
    week,branch=pair
    directory=OUT/week/branch
    turns=read(directory/"scenario.json")["turns"]
    assert [t["turn_id"] for t in turns]==list(range(1,35))
    model=client()
    agent=StateAdjudicatedWikiAgent(model,directory,deduplicate_plans=True,anchored=True,state_version=3)
    with _write_lock(directory/".append.lock"):
        ledger=WriteTokenLedger(directory)
        rejected=optional(directory/"rejected_writes.json")
        for turn in turns[-2:]:
            key=str(turn["turn_id"])
            if key in rejected:
                if agent.engine.find_turn(key): raise ValueError("Both rejected and committed")
                continue
            before=agent.engine.snapshot()["revision"]
            print(week,branch,"ingest",key,flush=True)
            try:
                with ledger.observe_turn(model,key):
                    agent.ingest(turn)
            except DeepSeekError as exc:
                if "模型输出连续 3 次未通过校验" not in str(exc): raise
                assert before==agent.engine.snapshot()["revision"] and agent.engine.find_turn(key) is None
                rejected[key]={"timestamp":turn["timestamp"],"revision":before,"error":str(exc)}
                save_json(directory/"rejected_writes.json",rejected)
            else:
                assert agent.engine.find_turn(key)
        print(week,branch,"done at revision",agent.engine.snapshot()["revision"],flush=True)


if __name__=="__main__":
    validate_freeze()
    use_windows_proxy()
    with ThreadPoolExecutor(max_workers=4) as workers:
        list(workers.map(append,[(w,b) for w in WEEKS for b in BRANCHES]))
