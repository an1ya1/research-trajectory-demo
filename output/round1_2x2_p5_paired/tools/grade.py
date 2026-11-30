"""One blinded P5 batch for all eight cells."""
from common import OUT,WEEKS,BRANCHES,KINDS,read,client,save_json,use_windows_proxy
from seal_gate import validate_seal
from backend.wiki_state.deepseek_client import APIError
from paired_judge import grade_batch


def main():
    validate_seal()
    use_windows_proxy()
    if (OUT/"judge_results.json").is_file(): return
    cells=[]
    for week in WEEKS:
        for branch in BRANCHES:
            scenario=read(OUT/week/branch/"scenario.json")
            for kind in KINDS:
                cell=OUT/"cells"/week/branch/kind
                q=read(cell/"query.json")
                cells.append({"scenario_id":scenario["scenario_id"],"branch":branch,"query_kind":kind,
                              "turns":scenario["turns"],"timestamp":q["timestamp"],"query":q["query"],
                              "answers":read(cell/"judge_candidates.json")})
    model=client("deepseek-chat")
    try:
        grade_batch(model,cells,OUT)
    except APIError as exc:
        if not exc.unknown_model: raise
        fallback=client("deepseek-flash")
        fallback.requested_model=model.model
        fallback.fallback_reason=f"请求的模型名被 DeepSeek 拒绝（HTTP {exc.status}）。"
        grade_batch(fallback,cells,OUT)


if __name__=="__main__": main()
