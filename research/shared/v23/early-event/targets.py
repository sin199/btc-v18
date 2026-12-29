"""V23 independent breakout clock and retrospective executable lead labels."""

from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "supervised"))
from core import EPS, H, SIDES, STEP
from labels import outcomes


def events(bars):
    """Return one signed int8 per close, independently of any alert calendar.

    A close must strictly exceed 1.0015 times the previous six-bar high or
    fall strictly below .9985 times their low. Equality within EPS is not a
    crossing. Both directions share the last accepted event. A suppressed
    crossing does not restart the 12-bar clock. Exactly 12 bars is allowed.
    """
    t = bars["t"].to_numpy()
    if len(t) and (t[0] % STEP or not np.all(np.diff(t) == STEP)):
        raise ValueError("Expected consecutive UTC five-minute closes")
    high = bars.high.shift(1).rolling(6).max()
    low = bars.low.shift(1).rolling(6).min()
    up = bars.close > high*1.0015 + EPS
    down = bars.close < low*.9985 - EPS
    raw = np.select([up, down], [1, -1], 0)
    accepted = np.zeros(len(bars), dtype=np.int8)
    last = -12
    for j in np.flatnonzero(raw):
        if j-last >= 12:
            accepted[j] = raw[j]
            last = j
    return accepted


def targets(bars):
    """Return labels for rows 0 through len(bars)-13 and supervised paths.

    'next' is the absolute position of the strictly next accepted event in
    this input (-1 if absent). It may lie beyond expiry and is never an input
    feature. 'classes' uses at most 12 future rows. An event at T rules out
    a label. The next event must be 3..9 bars ahead, inclusive.

    Use the original T stop, T+5 open and symmetric 15 bp band. Also cap
    *favorable* movement since T at 10 bp. Require a same-side 25 bp close
    relative to T within the hour, first reached in bar 3 or later. A 45 bp
    target from entry must beat the stop by T+60 and occur at or after the
    event minus five minutes. Gaps use the opening clock in outcomes.offset.
    """
    n = len(bars)-H
    if n < 0:
        raise ValueError("Need at least 12 five-minute bars")
    event = events(bars)
    positions = np.flatnonzero(event)
    i = np.arange(n)
    following = np.r_[positions, -1][np.searchsorted(positions, i, side="right")]
    lead = following-i
    eligible = (event[:n] == 0) & (lead >= 3) & (lead <= 9)
    direction = event[np.maximum(following, 0)]

    path = outcomes(bars)
    close = bars.close.to_numpy()
    c = close[:n]
    entry = bars.open.to_numpy()[2:n+2]
    classes = np.zeros(n, dtype=np.int8)
    for side in SIDES:
        first = np.zeros(n, dtype=np.int8)
        for j in range(1, H+1):
            hit = side*(close[j:j+n]-c) >= c*.0025-EPS
            first[(first == 0) & hit] = j
        p = path[side]
        ok = (eligible & (direction == side) & p["valid"] & p["win"]
              & (side*(entry-c) <= c*.0010+EPS)
              & (first >= 3) & (p["offset"] >= lead-1))
        classes[ok] = side
    return {"classes": classes, "next": following, "path": path}


def _check():
    """Synthetic edge cases only. No archive, training, or market access."""
    import pandas as pd

    base = pd.DataFrame(dict(t=np.arange(1, 40)*STEP, open=10000., close=10000.,
                             high=10005., low=9995., volume=1.))
    i = 10
    for s in SIDES:
        good, bad = ("high", "low") if s == 1 else ("low", "high")
        x = base.copy()
        x.loc[6, ["close", good]] = x.at[5, good]*(1+s*.0015)
        x.loc[7, ["close", good]] = 10000+s*60
        x.loc[18, ["close", bad]] = 10000-s*40
        x.loc[19, ["close", bad]] = 10000-s*80
        e = events(x)
        assert e.dtype == np.int8 and list(np.flatnonzero(e)) == [7,19]
        assert (e[7], e[19]) == (s, -s)
        assert targets(x)["next"][[7,19]].tolist() == [19,-1]
        assert targets(x)["classes"][7] == 0

        for j in (2,3,9,10):
            x = base.copy()
            x.loc[i+j, ["close", good]] = 10000+s*90
            y = targets(x)
            assert y["next"][i] == i+j and y["classes"][i] == (s if 3 <= j <= 9 else 0)
            np.testing.assert_array_equal(events(x[:i+j]), events(x)[:i+j])

        x = base.copy()
        x.loc[i+6, ["close", good]] = 10000+s*90
        for j in (4,5):
            z = x.copy()
            z.loc[i+j, good] = 10000+s*45
            assert targets(z)["classes"][i] == (s if j == 5 else 0)
            z.loc[i+j, "open"] = 10000+s*45
            assert targets(z)["classes"][i] == 0  # opening is one clock earlier
        for jump in (10,11):
            z = x.copy()
            z.loc[i+2, ["open", good]] = 10000+s*jump
            assert targets(z)["classes"][i] == (s if jump == 10 else 0)
        for j in (1,6):
            z = x.copy()
            z.loc[i+j, bad] = 10000-s*15
            assert targets(z)["classes"][i] == 0  # waiting or same-bar stop
        z = x.copy()
        z.loc[i, good] = 10000+s*20
        z.loc[i+2, ["close", good]] = 10000+s*25
        assert targets(z)["next"][i] == i+6 and targets(z)["classes"][i] == 0
        x.loc[i+6, "close"] = 10000+s*22
        assert targets(x)["next"][i] == i+6 and targets(x)["classes"][i] == 0


if __name__ == "__main__":
    _check()
    print("Independent event-clock and label tests passed")
