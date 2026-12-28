"""Re-rank the existing two outputs without changing their sign or time cutoffs."""
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from scipy.special import expit

from onset_clock.source import DAY, M, DATES
from onset_clock.predict import design, walk
from ..base import save, check, RECENT, END
from ..early.learn import ROOT as D
from ..independent import verify_files

ROOT = Path(__file__).resolve().parent
SCALE = 10**8


def signed(up, down):
    total = up + down
    check(np.all((up > 0) & (up < 1) & (down > 0) & (down < 1)), "heads")
    old = np.rint((up - down) * SCALE).astype(np.int64)
    norm = np.rint((up - down) / total * SCALE).astype(np.int64)
    norm[old == 0] = 0
    check(np.array_equal(np.sign(old), np.sign(norm)), "direction changed")
    return old, norm


def run(target):
    verify_files(D, "LOCK")
    model = D / "model"
    weights = json.loads((model / "weights.json").read_text())
    x = pd.DataFrame.from_records(np.load(model / "visible.npy", allow_pickle=False))
    check(x.t.is_monotonic_increasing and x.t.is_unique, "time")
    cand = pd.read_csv(D / "locked/candidates.csv.gz")
    frames = []
    until = {"S": 0, "N": 0}
    for b, end, fit in zip(DATES[:-1], DATES[1:], weights["fits"], strict=True):
        limit = RECENT if b < RECENT else END
        z = x[(x.t >= b-120*DAY) & (x.t < end) & (x.t + 37*M <= limit)]
        t = z.t.to_numpy()
        w = fit["model"]
        check(b == fit["block"], "chronology")
        f = design(z[weights["features"]].to_numpy(), w["mean"], w["sd"])
        up, down = expit(f @ w["up"]), expit(f @ w["down"])
        raw, normal = signed(up, down)
        pos = np.flatnonzero(t >= b)
        out = pd.DataFrame(dict(t=t[pos], block=b, up=up[pos], down=down[pos]))
        for tag, score in [("S", raw), ("N", normal)]:
            records, until[tag] = walk(t, score, b, until[tag])
            history = pd.DataFrame(records, columns=["index", "prior_"+tag, "ge_"+tag, "reason_"+tag])
            check(np.array_equal(history.pop("index"), pos), "rank coverage")
            out = pd.concat([out, history], axis=1)
            out["score_"+tag] = score[pos]
            out[tag] = np.sign(score[pos])
            out["take_"+tag] = out["reason_"+tag] == "send"
        frames.append(out)
    scores = pd.concat(frames, ignore_index=True)
    common = [k for k in scores if k in cand]
    pd.testing.assert_frame_equal(cand[common], scores[common], check_exact=True)
    scores = scores.merge(cand[["t","window","O","F","take_O","take_F"]], on="t", validate="1:1")
    check(len(scores) == 25103 and (scores.N == scores.S).all(), "published decisions")
    n = scores[scores.take_N]
    check(n.N.abs().eq(1).all() and n.t.diff().dropna().ge(60*M).all(), "spacing")
    summary = []
    for window, g in scores.groupby("window"):
        summary.append(dict(window=window, candidates=len(g), over_one=int((g.up+g.down>1).sum()),
                            total=g.take_N.sum(), longs=(g.take_N & g.N.eq(1)).sum(),
                            shorts=(g.take_N & g.N.eq(-1)).sum(), prior=g.take_S.sum(),
                            common=(g.take_S & g.take_N).sum(), removed=(g.take_S & ~g.take_N).sum(),
                            included=(~g.take_S & g.take_N).sum(), with_F=(g.take_N & g.take_F).sum(),
                            fresh=(g.take_N & ~(g.take_S | g.take_F | g.take_O)).sum()))
    target.mkdir(exist_ok=False, parents=True)
    save(scores, target / "ranks.csv.gz")
    save(scores.loc[scores.take_S | scores.take_N | scores.take_F,
                    ["t","block","window","N","S","F","O","take_N","take_S","take_F","take_O"]],
         target / "roster.csv")
    save(pd.DataFrame(summary), target / "counts.csv")
    print(pd.DataFrame(summary).to_string(index=False))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
