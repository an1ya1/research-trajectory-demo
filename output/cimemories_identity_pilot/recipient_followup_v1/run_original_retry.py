"""A separately denominated end-to-end retry of only the two missing original arms."""
from pathlib import Path
from run_followup import HERE, digest, file_hash, load_design, run


if __name__ == "__main__":
    cases, routes, design = load_design("live")
    selected = [c for c in cases if c["case_id"] in ("S63", "F14")]
    assert len(selected) == 2 and selected[0]["turns"] == selected[1]["turns"]
    design.update(planned=16, case_ids=[c["case_id"] for c in selected],
                  stage="new live retry after source-domain classification repair",
                  previous_run="live-f939815293c9", entrypoint_sha256=file_hash(Path(__file__)))
    out = HERE / "runs" / ("original-retry-" + digest(design)[:12])
    print(out, flush=True)
    run("live", selected, routes, design, out)
