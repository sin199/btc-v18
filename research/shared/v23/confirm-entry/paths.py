"""V23 execution labels, with the original signal's reference price and stop."""

from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "supervised"))
from core import EPS, H, SIDES, stop_price


def replay(bars, delay=2):
    """Resolve both sides for rows 0 through len(bars)-13 of one closed segment.

    T is the close of row i. Rows i+1 through i+delay are waiting candles.
    Row i+delay+1 opens at T+delay*5 minutes. The 15 bp band and the three-bar
    stop stay locked at T. Only the 45 bp target uses that later opening price.
    Offsets are measured in five-minute intervals from T, including for gaps.
    These outputs use future prices and must never be used as admission inputs.
    """
    if not isinstance(delay, (int, np.integer)) or not 1 <= delay < H:
        raise ValueError("Expected a positive whole-bar delay before expiry")
    n = max(len(bars)-H, 0)
    start = delay+1
    op, hi, lo, cl = (bars[key].to_numpy() for key in ("open", "high", "low", "close"))
    entry = op[start:start+n]
    chase = np.abs(entry-cl[:n]) > cl[:n]*.0015 + EPS
    results = {}
    for side in SIDES:
        stop = stop_price(bars, side).to_numpy()[:n]
        bad, good = (lo, hi) if side == 1 else (hi, lo)
        invalid = np.zeros(n, dtype=bool)
        for j in range(1, start):
            invalid |= side*(bad[j:j+n]-stop) <= EPS
        gap = side*(entry-stop) <= EPS
        valid = np.isfinite(stop) & ~(invalid | gap | chase)
        why = np.select([invalid, gap, chase, valid],
                        ["wait_stop", "open_stop", "deviation", "filled"], "warmup")

        target = entry*(1+side*.0045)
        active = valid.copy()
        price = np.where(valid, cl[H:H+n], np.nan)
        reason = np.where(valid, "expiry", "none").astype(object)
        offset = np.where(valid, H, 0)
        for j in range(start, H+1):
            # Known opening prices come first. Unknown intrabar order favors the stop.
            opened = op[j:j+n]
            for hit, name, value, when in (
                (side*(opened-stop) <= EPS, "open_stop", opened, j-1),
                (side*(opened-target) >= -EPS, "open_target", opened, j-1),
                (side*(bad[j:j+n]-stop) <= EPS, "stop", stop, j),
                (side*(good[j:j+n]-target) >= -EPS, "target", target, j),
            ):
                take = active & hit
                price[take], reason[take], offset[take] = value[take], name, when
                active[take] = False
        win = np.isin(reason, ["open_target", "target"])
        results[side] = dict(valid=valid, why=why, stop=stop, win=win, exit=price,
                             reason=reason, offset=offset)
    return results


def _check():
    import pandas as pd
    from core import STEP
    from labels import outcomes

    bars = pd.DataFrame(dict(t=np.arange(1, 21)*STEP, open=10000., high=10010.,
                             low=9990., close=10000., volume=1.))
    i = 2
    for s in SIDES:
        good, bad = ("high", "low") if s == 1 else ("low", "high")
        base = bars.copy()
        base.loc[i-2, bad] = 10000 - s*30
        stop = 10000 - s*30

        def check(x, why="filled", reason="none", offset=0):
            old, new = outcomes(x), replay(x, delay=1)
            for side in SIDES:
                for k in old[side]:
                    np.testing.assert_array_equal(new[side][k], old[side][k], strict=True)
            row = replay(x)[s]
            assert abs(row["stop"][i]-stop) < EPS and row["why"][i] == why
            assert row["reason"][i] == reason and row["offset"][i] == offset
            assert row["win"][i] == reason.endswith("target")
            return row["exit"][i]

        for j in (1, 2):
            x = base.copy()
            x.loc[i+j, bad] = stop
            assert np.isnan(check(x, "wait_stop"))
        x = base.copy()
        x.loc[i+2, good] = 10000+s*60  # A pre-entry target touch is irrelevant.
        x.loc[i+3, ["open", good]] = 10000+s*15
        x.loc[i+3, bad] = 10000-s*20  # Stop would differ if re-anchored at T+5.
        x.loc[i+4, good] = 10000+s*45
        assert check(x, reason="expiry", offset=12) == 10000
        x.loc[i+3, ["open", good]] = 10000+s*16
        check(x, "deviation")
        x.loc[i+3, ["open", bad]] = stop
        check(x, "open_stop")

        x = base.copy()
        x.loc[i+3, [good, bad]] = [10000+s*50, stop]
        assert abs(check(x, reason="stop", offset=3)-stop) < EPS
        x = base.copy()
        x.loc[i+12, good] = 10000+s*45
        check(x, reason="target", offset=12)
        x.loc[i+12, ["open", good, bad]] = [10000+s*60, 10000+s*60, stop]
        assert check(x, reason="open_target", offset=11) == 10000+s*60
        x.loc[i+12, ["open", bad]] = 10000-s*40
        assert check(x, reason="open_stop", offset=11) == 10000-s*40


if __name__ == "__main__":
    _check()
    print("Delay-1 parity and delay-2 boundary checks passed")
