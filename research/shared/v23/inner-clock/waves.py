"""Rebuild LC10 reference waves from raw bars via LC09 trace.py."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from data import CUT, EPOCH, M, WAVES, bars, check, source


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


if __name__ == "__main__":
    reconstruct_waves(bars(Path(sys.argv[1]), "perp"), Path(sys.argv[2]))
