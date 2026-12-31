"""Score-only BTC close proxies on the last 90 archive days. No live fills."""
from functools import cache
import hashlib
from pathlib import Path
import sys

import numpy as np
import pandas as pd

V23 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V23))
from engine import SLOT, START, STEP, funding_cache, read_market

MINUTE = 60_000
SOURCES = {
    'bn': ('minute.npz', '4ef3f1d801ddee809b764e34d6624a80f26b23d053d2efae2a79a8b64f706f5c'),
    'okx': ('okx-minute.npz', '6abd819253fd2d5c85457aafa6b66f27b4aa8b85c7d47bc51e588a95aec1c7f8'),
}


@cache
def _archive(venue):
    bars, rates = read_market(venue)
    tape = bars.iloc[START:]
    n = 90 * 288
    if len(tape) != n:
        raise ValueError('unexpected archive length')
    path, digest = SOURCES[venue]
    path = V23.parents[1] / path
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError('minute archive changed')
    with np.load(path) as source:
        if venue == 'bn':
            close, volume = source['c'][-n:], source['v'][-n:]
        else:
            trades = source['a'][-n:]
            count, first, last = (trades[:, :, j].ravel() for j in range(3))
            if (np.any(count < 1) or not np.array_equal(last-first+1, count)
                    or not np.array_equal(first[1:], last[:-1]+1)):
                raise ValueError('non-contiguous OKX trades')
            close, volume = trades[:, :, 6], trades[:, :, 7]
    if (close.shape != (n, 5) or volume.shape != close.shape
            or not np.isfinite(close).all() or not np.isfinite(volume).all()
            or np.any(close <= 0) or np.any(volume <= 0)):
        raise ValueError('invalid minute data')
    np.testing.assert_array_equal(close[:, -1], tape.close)
    np.testing.assert_allclose(volume.sum(axis=1), tape.volume, rtol=0, atol=1e-8)
    # The final minute in each group is also the exact 5-minute close.
    return int(tape.t.iat[0]), int(tape.t.iat[-1]), close.ravel(), pd.Series(funding_cache(bars, rates))


def prices(venue, times, minutes, delay):
    """Price T+delay to T+delay+minutes. fund_bp > 0 means long pays.

    Each input T is an int64 UTC five-minute close in milliseconds. Empty
    reason means verified. Invalid rows retain their original position.
    """
    if venue not in SOURCES or minutes not in (30, 45, 60) or delay not in (0, 2, 5):
        raise ValueError('unsupported venue, horizon or delay')
    t = np.asarray(times)
    if t.ndim != 1 or t.dtype.kind != 'i':
        raise ValueError('expected an array of integer timestamps')
    first, last, close, settlements = _archive(venue)
    reason = np.select(
        [t % STEP != 0, (t < first) | (t > last), t > last-(minutes+delay)*MINUTE],
        ['off_grid', 'outside_90d', 'beyond_archive'], default='')
    idx = np.flatnonzero(reason == '')
    opened = t[idx] + int(delay)*MINUTE
    # The first T is at minute index 4, since minute index 0 ends at T-4m.
    loc = (opened-first)//MINUTE + 4
    entry = close[loc]
    end = opened + int(minutes)*MINUTE
    # At most one eight-hour settlement lies in (opened, end].
    due = (opened//SLOT + 1)*SLOT
    charge = np.where(due <= end, settlements.reindex(due).to_numpy(), 0.)
    valid = np.isfinite(charge)
    reason[idx[~valid]] = 'missing_funding'
    result = np.full((len(t), 3), np.nan)
    values = np.column_stack([entry, close[loc + int(minutes)], charge*10_000/entry])
    result[idx[valid]] = values[valid]
    frame = pd.DataFrame(result, columns=['entry', 'exit_px', 'fund_bp'])
    frame['reason'] = reason
    return frame
