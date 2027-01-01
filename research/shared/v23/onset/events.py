"""Historical event labels. Never called on evaluation outcomes by freeze.py."""
import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

M = 60_000


def pivots(close):
    """Local extremum, first 50 bp in 45 min, 35 bp held at +10 after crossing."""
    t = close.index.to_numpy(dtype='int64')
    if not (np.diff(t) == M).all():
        raise ValueError('minute gap')
    px = close.to_numpy(float)
    ok = np.isfinite(px)
    cents = np.rint(np.where(ok, px, 0)*100).astype(np.int64)
    if (cents[ok] <= 0).any() or (np.abs(cents[ok]-px[ok]*100) > 1e-5).any():
        raise ValueError('bad price')
    history = sliding_window_view(cents, 11)
    complete = sliding_window_view(ok, 66).all(axis=1)
    fwd = sliding_window_view(cents, 56)[10:]
    candidates = []
    for side in (1, -1):
        prior = history[:len(complete), :10]
        at = fwd[:, 0]
        extreme = at < prior.min(1) if side == 1 else at > prior.max(1)
        i = np.flatnonzero(complete & extreme)
        move = side * (fwd[i] - at[i, None]) * 10000
        crossed = move[:, :46] >= 50 * at[i, None]
        first = crossed.argmax(axis=1)
        row = np.arange(len(i))
        valid = ((first > 0) & (move[row, first+10] >= 35*at[i])
                 & (np.minimum.accumulate(move[:, :46], axis=1)[row, first] >= 0))
        candidates.extend(zip(i[valid]+10, i[valid]+10+first[valid], [side]*valid.sum()))
    result = []
    last = -1
    for j, k, side in sorted(candidates):
        if j > last:
            result.append((t[j], t[k], side, px[j], px[k], px[k+10]))
            last = k+10
    return pd.DataFrame(result, columns=['pivot','cross','side','base','target','held'])


def labels(minutes, times):
    """Development labels only. First qualifying start 10..30 minutes after T."""
    # All event candidates ending by T+85 can be decided without later prices.
    e = pivots(minutes)
    first = np.searchsorted(e['pivot'], times + 10*M)
    horizon = np.r_[e['pivot'], np.iinfo('int64').max][first]
    y = np.where(horizon <= times+30*M, np.r_[e.side, 0][first], 0)
    # Quarantine windows around unusable minutes, including prior episode overlap.
    holes = minutes.index[minutes.isna()].to_numpy()
    valid = (np.searchsorted(holes, times-65*M) ==
             np.searchsorted(holes, times+85*M, side='right'))
    return y, valid
