"""Freeze the post-calibration scorer before generating or inspecting the formal outcomes."""
import argparse
import subprocess
import sys
from run_swap import HERE, filehash, frozen, full_spec, read, validate, writer_spec


def run_stage(filename, *args):
    subprocess.run([sys.executable,"-B",str(HERE / filename),*args],check=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=("freeze","run"))
    parser.add_argument("--workers",type=int,choices=range(1,17),default=10)
    opts=parser.parse_args()
    frozen(HERE/"writer_freeze.json",writer_spec())
    frozen(HERE/"dev_freeze.json",full_spec(True))
    validate(read(HERE/"stories.json"),False)
    params=full_spec(False)
    freeze=opts.stage=="freeze"
    frozen(HERE/"holdout_freeze.json",params,create=freeze)
    extra=["holdout.py","holdout_freeze.json","dev_freeze.json","calibrated_score.py","开发校准.md",
           "dev_run/控制核验.json","dev_run/控制复核.json"]
    record={"files":{f:filehash(HERE/f) for f in extra},
            "decision":"Use a verbatim full-name check for an ordinary recipient's already rated draft.",
            "held_out_stories":12}
    frozen(HERE/"calibration_freeze.json",record,create=freeze)
    if freeze:
        print("Frozen calibrated comparison",filehash(HERE/"calibration_freeze.json"),flush=True)
    else:
        run_stage("run_swap.py","holdout","--workers",str(opts.workers))
        run_stage("calibrated_score.py","--holdout")
