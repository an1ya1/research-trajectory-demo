"""Seal the four state comparisons before enabling the first probe."""
from datetime import datetime, timezone
from common import OUT, WEEKS, BRANCHES, read, digest, save_json, validate_freeze


def canonical_files():
    files=[OUT/"base_manifest.json",OUT/"state_gate.json",OUT/"state_gate.md"]
    for week in WEEKS:
        files.append(OUT/week/"state_diff.json")
        for branch in BRANCHES:
            directory=OUT/week/branch
            latest=max(p for p in (directory/"revisions").iterdir() if p.name.isdecimal())
            files += [directory/"scenario.json",directory/"write_usage.json",latest/"turn.json"]
            files += sorted((latest/"state_store").glob("*.json"))
            files += sorted((latest/"wiki_views").glob("*.md"))
    return {p.relative_to(OUT).as_posix():digest(p) for p in files}


def validate_seal():
    validate_freeze()
    saved=read(OUT/"gate_seal.json")
    if saved["sha256"]!=canonical_files():
        raise ValueError("A branch or its gate differs from the pre-query seal")
    return saved


if __name__=="__main__":
    validate_freeze()
    if (OUT/"gate_seal.json").exists():
        validate_seal()
    else:
        if (OUT/"cells").exists(): raise ValueError("Cannot seal the gate after queries began")
        save_json(OUT/"gate_seal.json",{"verified_at_utc":datetime.now(timezone.utc).isoformat(),"sha256":canonical_files()})
