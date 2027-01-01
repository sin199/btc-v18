"""Rebuild LC08 reference waves and reconcile LC09 time intersections from paired rows."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from data import CUT, EPOCH, M, WAVES, bars, check, source, save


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


def reconstruct_waves(perp, arc):
    source_waves = pd.read_csv(source(arc, WAVES), usecols=["anchor", "side", "touch"])
    reference = source_waves[source_waves.touch.between(CUT[4], CUT[-1]-1)]
    w = pd.concat([rebuild(perp, CUT[0], CUT[10]), rebuild(perp, CUT[10], CUT[12])])
    w = w.loc[w.touch >= CUT[4]].reset_index(drop=True)
    pd.testing.assert_frame_equal(w, reference.reset_index(drop=True), check_exact=True)
    check(len(w) == 10314 and w.touch.diff().dropna().ge(60*M).all(), "reference waves")


def intersections(out, z):
    actual = pd.read_csv(out/"overlap.csv")
    check(len(actual) == 24 and not actual.duplicated(["model", "lag", "contrast", "subset"]).any(),
          "overlap groups")
    sends = {m: set(g.t) for m, g in z.groupby("model")}
    for row in actual.itertuples():
        a, b = row.contrast.split("-")
        check(a == "J" and b in "APM" and row.model in (a, b), "overlap pair")
        times = sends[a] & sends[b]
        if row.subset == "only":
            times = sends[row.model] - times
        kept = z[(z.model == row.model) & (z.lag == row.lag) & z.t.isin(times)]
        check(len(times) == len(kept) == row.n, "missing rows")
        for key in ("both", "fresh", "inside", "ready", "strict", "use", "joint", "buffer", "events"):
            check(kept[key].sum() == getattr(row, key), key)
        check(row.hits == kept.hit.sum() and row.ready_hits == kept.query("ready == 1").hit.sum(),
              "hits")
        check(row.missing == kept.gross.isna().sum(), "missing")
        expected = [kept[k].mean() for k in ("hit", "gross", "funding", "net14", "net30")]
        np.testing.assert_allclose(expected, [row.accuracy, row.gross, row.funding, row.net14, row.net30],
                                   rtol=0, atol=1e-10, equal_nan=True)


def main(folder, arc, out, dest):
    reconstruct_waves(bars(folder, "perp"), arc)
    z = pd.read_csv(out/"paths.csv", float_precision="round_trip")
    intersections(out, z)
    rows = []
    for name, part in z.groupby("model"):
        wide = part.pivot(index="t", columns="lag", values=["ready", "hit"])
        check(not wide.isna().any().any(), "missing clock")
        for fast in (0, 1):
            for slow in (0, 1):
                sample = wide[(wide["ready", 2] == fast) & (wide["ready", 5] == slow)]
                rows.append(dict(model=name, ready2=fast, ready5=slow, n=len(sample),
                                 hit2=sample["hit", 2].sum(), hit5=sample["hit", 5].sum()))
    save(pd.DataFrame(rows), dest, "readiness")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
