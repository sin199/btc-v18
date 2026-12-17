"""Extract only the as-of decisions from a verified history/v15-v17 checkout."""
import argparse
from pathlib import Path
import subprocess
import pandas as pd

HISTORY = "24c949d38e00ae6fd6a97fd3a777c15f384f30eb"
ORIGIN = 1765843200000
STEP = 300000
START = 275 * 288
STOP = 365 * 288


def extract(repo, output):
    def git(*cmd):
        return subprocess.check_output(["git", *cmd], cwd=repo, text=True).strip()

    if git("rev-parse", "HEAD") != HISTORY or git("status", "--porcelain"):
        raise ValueError("Use a clean history checkout at " + HISTORY)
    # Regenerate V17.1 decisions instead of reading an arbitrary ignored CSV.
    src = repo / "versions"
    study = src / "v17/study"
    subprocess.run(["node", "features.cjs"], cwd=study, check=True)
    subprocess.run(["python", "train.py"], cwd=study, check=True)
    pieces = []
    for venue, n, kept in [("bn", 993, 831), ("okx", 782, 669)]:
        name = "v17-" + venue + ".json"
        assert (study / "fit" / name).read_bytes() == (src / "v17/src" / name).read_bytes()
        data = pd.read_csv(study / (venue + "-replay.csv")).query("fold == 275")
        assert len(data) == n and data.passDir.sum() == kept
        assert (data.t == ORIGIN + (data.i + 1) * STEP).all()
        assert (data["at"] == data.t + STEP).all()
        for tag, use, shift in [("V15", data, 0), ("V17", data[data.passDir], 1)]:
            pieces.append(pd.DataFrame(dict(venue=venue, model=tag, i=use.i + shift, side=use.s)))
    # Record each contemporaneous state change. Do not reconstruct from completed trades.
    js = """
const {V16,input,xs,F}=require('./data.cjs')
let prev=null
V16.run(input,r=>{
  const s=r.live?.s||0
  const i=(r.t-xs[0].t)/F-1
  if(i>=275*288-1 && s!==prev) {console.log(i+','+s);prev=s}
})
"""
    states = subprocess.check_output(["node", "-e", js], cwd=src / "v16/study", text=True)
    for line in states.strip().splitlines():
        i, s = map(int, line.split(","))
        pieces.append(pd.DataFrame([dict(venue="bn", model="V16", i=i, side=s)]))
    data = pd.concat(pieces, ignore_index=True)
    assert not data.duplicated(["venue", "model", "i"]).any()
    assert data.i.between(START - 1, STOP - 1).all()
    data.sort_values(["venue", "model", "i"]).to_csv(output, index=False, lineterminator="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("checkout", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    extract(args.checkout.resolve(), args.output)
