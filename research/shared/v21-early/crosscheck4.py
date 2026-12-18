"""Full clock, prior decision and independent as-of-T selection checks for V21 IV."""
from importlib.util import module_from_spec, spec_from_file_location
from math import fsum, isclose
from pathlib import Path

import numpy as np

import clock4  # makes the frozen third-round modules available
from market import CROSS, EARLY, END, HISTORY, STEP


# Use the archived verifier by path to avoid collisions with other rounds.
_spec = spec_from_file_location("team_checks", Path(__file__).resolve().parents[1]/"v21-team/verify.py")
_team = module_from_spec(_spec)
_spec.loader.exec_module(_team)


def _screen(row, prices, volume):
    """Prices in cents, so signed progress and recovery ties are exact."""
    i, s = row.i, row.side
    if not s:
        return "filtered"
    o,h,l,c = prices
    end = i+1
    if row.regime in ("trend", "expansion"):
        if not volume[end-48:end].all():
            return "bad_data"
        a = slice(end-48, end-12)
        top, bottom = h[a].max(), l[a].min()
        if s*(c[i]-o[end-48]) <= 0:
            return "no_progress"
        if s*(2*c[i]-top-bottom) <= 0:
            return "weak_close"
        return "pass" if bottom < c[i] < top else "extended"

    assert row.regime=="range"
    if not volume[end-12:end].all():
        return "no_volume"
    # Compare the volume-weighted price to a fixed multiple of the close,
    # rather than computing the business module's dot product of deviations.
    day = slice(end-288,end)
    mean = fsum(c[day]*volume[day])/fsum(volume[day])
    room = s*(mean-c[i])
    threshold = c[i]*.006
    if room<threshold and not isclose(room,threshold,rel_tol=1e-12):
        return "low_room"
    adverse = s*(o[end-12]-c[i-3])
    recovery = s*(c[i]-c[i-3])
    if adverse <= 0:
        return "no_push"
    if recovery*2 < adverse or s*(c[i]-o[i-2]) <= 0:
        return "no_recovery"
    return "pass"


def check(bars, grid):
    """Audit one venue and tape; return the number of full indicator prefix checks."""
    if not __debug__:
        raise RuntimeError("Enable assertions")
    assert len(grid) and grid.venue.nunique()==1
    venue = grid.venue.iat[0]
    assert venue in ("bn","okx")
    if venue=="okx":
        start, stop, labels = CROSS, END, "transfer"
    elif grid.period.iat[0]=="fresh":
        start, stop, labels = 1572566400000, EARLY, "fresh"
    else:
        start, stop = EARLY, END
        labels = np.where(grid.t<HISTORY,"early","history")
    np.testing.assert_array_equal(grid.period, labels)
    np.testing.assert_array_equal(grid.t,np.arange(start,stop,48*STEP))
    np.testing.assert_array_equal(np.diff(bars.t),STEP)
    i = grid.i.to_numpy()
    assert i[0]>=335 and i[-1]+48<len(bars)
    t = bars.t.to_numpy()
    # Direct entry and expiry are grid boundaries, independent of confirmation.
    np.testing.assert_array_equal(t[i+2],grid.t+STEP)
    np.testing.assert_array_equal(t[i+48]+STEP,grid.t+48*STEP)
    prefixes = _team.signals(bars,grid)

    raw = bars[["o","h","l","c"]].to_numpy(dtype=float).T
    qty = bars.v.to_numpy(dtype=float)
    assert np.isfinite(raw).all() and np.isfinite(qty).all() and (qty>=0).all()
    prices = np.rint(100*raw).astype(np.int64)
    np.testing.assert_allclose(raw*100,prices,atol=1e-6,rtol=0)
    o,h,l,c = prices
    assert ((l>0)&(l<=o)&(l<=c)&(h>=o)&(h>=c)).all()
    for r in grid.itertuples():
        why = _screen(r,prices,qty)
        expected = (r.side if why=="pass" else 0, why)
        actual = (r.selected,r.selection_reason)
        assert actual==expected,(venue,r.t,actual,expected)
        prefix = clock4.choose(bars.iloc[:r.i+1],r.i,r.side,r.regime)
        assert prefix==expected,(venue,r.t,prefix,expected)
    return prefixes
