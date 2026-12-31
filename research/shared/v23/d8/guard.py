"""Causal replay of repeated-call suppression, one venue and horizon at a time."""
from collections import deque

import numpy as np


def guard(times, side, close, limit_bp, minutes):
    """Return a copy of the votes with locked repeats set to zero.

    Inputs cover every five-minute close, including abstentions. Each admitted
    vote keeps its original price and threshold until expiry or a same-side
    lock. No high/low, forward price, or settled outcome enters the decision.
    """
    t, raw = np.asarray(times), np.asarray(side)
    price, limit = np.asarray(close, dtype=float), np.asarray(limit_bp, dtype=float)
    if minutes not in (30, 45, 60) or t.ndim != 1 or any(
            a.shape != t.shape for a in (raw, price, limit)):
        raise ValueError("expected one horizon and aligned 1-D arrays")
    if (not np.isfinite(t).all() or (t % 300_000 != 0).any()
            or (np.diff(t) != 300_000).any()):
        raise ValueError("expected consecutive five-minute closes in milliseconds")
    if (not np.isin(raw, (-1, 0, 1)).all() or not np.isfinite(price).all()
            or (price <= 0).any() or not np.isfinite(limit).all() or (limit <= 0).any()):
        raise ValueError("invalid votes, prices or thresholds")

    out = raw.astype(np.int8, copy=True)
    expiry_ms = int(minutes) * 60_000
    pending = {-1: deque(), 1: deque()}
    until = {-1: -1, 1: -1}
    for i, (now, p, bp, vote) in enumerate(zip(t.tolist(), price.tolist(),
                                               limit.tolist(), raw.tolist())):
        # Check both queues even on a silent bar or an opposite vote.
        for direction, origins in pending.items():
            while origins and origins[0][0] <= now:
                origins.popleft()
            # Newest hit has the latest expiry. Clear unhit origins too.
            for end, start, threshold in reversed(origins):
                if direction * (p / start - 1) * 10_000 <= -threshold + 1e-8:
                    until[direction] = end
                    origins.clear()
                    break
        if vote:
            if now < until[vote]:
                out[i] = 0
            else:
                pending[vote].append((now + expiry_ms, p, bp))
    return out


if __name__ == "__main__":
    def check(votes, prices, limits, expected, h=30):
        times = np.arange(len(votes)) * 300_000
        for n in range(len(votes) + 1):
            actual = guard(times[:n], votes[:n], prices[:n], limits[:n], h)
            np.testing.assert_array_equal(actual, expected[:n])

    # Inclusive boundary, immediate veto and no extension by suppressed calls.
    for h in (30, 45, 60):
        k = h // 5
        for d in (-1, 1):
            check([d] * (k+1), [100, 100 - d * 0.2] + [100] * (k-1),
                  [20] + [45] * k, [d] + [0] * (k-1) + [d], h)
    # Silent bar hits two origins. Latest hit expires at bar 7, not bar 6.
    check([1, 1, 0, -1, 1, 1, 1, 1], [100, 100, 99, 100, 100, 100, 100, 100],
          [20] * 8, [1, 1, 0, -1, 0, 0, 0, 1])
    # Opposite vote triggers a lock. A newer, unhit origin cannot extend it.
    check([1, 1, -1, 1, 1, 1, 1], [100, 100, 99.8, 99, 99, 99, 99],
          [20, 45, 20, 20, 20, 20, 20], [1, 1, -1, 0, 0, 0, 1])
    # First adverse price exactly at maturity must not trigger a lock.
    check([1, 0, 0, 0, 0, 0, 1], [100] * 6 + [99], [20] * 7, [1, 0, 0, 0, 0, 0, 1])
    try:
        guard([0, 600_000], [1, 1], [100, 100], [20, 20], 30)
    except ValueError:
        pass
    else:
        raise AssertionError("missing bar accepted")
    print("guard checks passed")
