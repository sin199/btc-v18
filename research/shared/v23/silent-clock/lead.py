"""Retrospective feasibility audit, never a signal generator."""
from pathlib import Path
import hashlib
import sys

import numpy as np
import pandas as pd

from data import CUT, EPOCH, M, WAVES, bars, check, source, quotes, save
from events import observe
from score import locked


def rebuild(tape, start, stop):
    """Generate the reference waves from the BTCUSDT perpetual minute archive."""
    index = np.arange((start-EPOCH)//M, (stop-EPOCH)//M-30, 5)
    start_px = tape[index, 0]
    net = tape[index+30, 0]-start_px
    count_bad = np.r_[0, (tape[:, 4] <= 0).cumsum()]
    eligible = ((np.abs(net)*500 >= start_px) &
                (count_bad[index+31] == count_bad[index]))
    i, p, sign = index[eligible], start_px[eligible], np.sign(net[eligible])
    up = np.full(len(i), 30)
    down = np.full(len(i), 30)
    for j in range(29, -1, -1):
        up[(tape[i+j, 1]-p)*500 >= p] = j
        down[(p-tape[i+j, 2])*500 >= p] = j
    k = np.minimum(up, down)
    ok = (k >= 5) & (k < 30) & (np.sign(down-up) == sign)
    order = np.lexsort((i[ok], i[ok]+k[ok]))
    valid = []
    last = -60
    for at, pos in zip((i[ok]+k[ok])[order], np.flatnonzero(ok)[order]):
        if at-last >= 60:
            valid.append(pos)
            last = at
    return pd.DataFrame(dict(anchor=EPOCH+i[valid]*M, side=sign[valid],
                             touch=EPOCH+(i[valid]+k[valid])*M))


def reconstruct_waves(perp, arc, out):
    source_waves = pd.read_csv(source(arc, WAVES), usecols=["anchor", "side", "touch"])
    reference = source_waves[source_waves.touch.between(CUT[4], CUT[-1]-1)]
    w = pd.concat([rebuild(perp, CUT[0], CUT[10]), rebuild(perp, CUT[10], CUT[12])])
    w = w.loc[w.touch >= CUT[4]].reset_index(drop=True)
    pd.testing.assert_frame_equal(w, reference.reset_index(drop=True), check_exact=True)
    check(len(w) == 10314 and w.touch.diff().dropna().ge(60*M).all(), "reference waves")
    path = out/"wave_flags.csv"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    check((digest+"  out/wave_flags.csv") in
          (Path(__file__).parent/"RESULTS.sha256").read_text().splitlines(), "wave lock")
    flags = pd.read_csv(path)
    a = flags[(flags.model == "A") & (flags.lag == 5)].set_index("touch")
    w["hidden"] = a.loc[w.touch, "reason"].to_numpy() == "hidden"
    return w


def match(q, w, perp, market):
    # T+2 must clear touch-29 min, T+5 cannot exceed touch-5 min or the anchor.
    left = np.maximum(CUT[4], w.touch.to_numpy()-31*M)
    right = np.minimum(CUT[-1]-36*M, np.minimum(w.touch.to_numpy()-10*M, w.anchor.to_numpy()-5*M))
    w["grid"] = (left+5*M-1)//(5*M) <= right//(5*M)
    t = q.t.to_numpy()
    wave = np.searchsorted(left, t, side="right")-1
    valid = (wave >= 0) & (t <= right[wave])
    pairs = q.loc[valid].copy().reset_index(drop=True)
    indexes = wave[valid]
    pairs["wave"] = indexes
    room = right[indexes]-t[valid]
    # Recheck the real deadline, not the administrative last T in the test set.
    deadline = np.minimum((w.touch-5*M).to_numpy(), w.anchor.to_numpy())[indexes]
    check((room >= 0).all(), "window")
    both, actual, second = (np.ones(len(pairs), dtype=bool) for _ in range(3))
    tape = perp[(CUT[0]-EPOCH)//M-1:]
    for lag in (2, 5):
        obs = observe(pairs, lag, tape, market)
        nominal = pairs.t.to_numpy()+lag*M
        check((nominal >= w.touch.to_numpy()[indexes]-29*M).all() and
              (nominal <= deadline).all(), "nominal lead")
        second &= nominal+1000 <= deadline
        actual &= (obs.entry.to_numpy() > 0) & (nominal+obs.entry_ms.to_numpy() <= deadline)
        both &= obs.usable_side.to_numpy() == pairs.a.to_numpy()
    pairs["aligned"] = pairs.a.to_numpy() == w.side.to_numpy()[indexes]
    pairs["second"] = second
    pairs["first"] = actual
    pairs["joint"] = actual & both
    return pairs


def maximum(times):
    accepted, next_ok = 0, 0
    for t in times:
        if t >= next_ok:
            accepted += 1
            next_ok = t+60*M
    return accepted


def counts(pairs):
    return dict(right=pairs.wave.nunique(), **{
        key: pairs.loc[pairs[key], "wave"].nunique() for key in ("second", "first", "joint")})


def summarize(waves, pairs):
    reach, realized = [], []
    for group in ("all", "hidden"):
        subset = waves if group == "all" else waves[waves.hidden]
        for side in (0, 1, -1):
            w = subset if not side else subset[subset.side == side]
            pool = pairs[pairs.wave.isin(w.index)]
            passed = pool[pool.old == 1]
            aligned = passed[passed.aligned]
            stats = counts(aligned)
            keys = dict(group=group, side=side)
            reach.append(dict(**keys, waves=len(w), grid=w.grid.sum(),
                              raw=pool.wave.nunique(), passed=passed.wave.nunique(),
                              right=stats["right"], right60=maximum(aligned.t),
                              second=stats["second"], first=stats["first"],
                              joint=stats["joint"], joint60=maximum(aligned.t[aligned.joint])))
            for name in ("A", "E", "C"):
                active = pool[(pool[name] == 1) & pool.aligned]
                check(active.wave.is_unique, "multiple sends for one wave")
                realized.append(dict(**keys, model=name, waves=len(w), **counts(active)))
    return pd.DataFrame(reach), pd.DataFrame(realized)


def main(folder, arc, out, dest):
    q = locked(out)
    perp = bars(folder, "perp")
    w = reconstruct_waves(perp, arc, out)
    pairs = match(q, w, perp, quotes(arc, perp))
    reach, realized = summarize(w, pairs)
    dest.mkdir()
    save(reach, dest, "reach")
    save(realized, dest, "realized")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
