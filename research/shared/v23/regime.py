"""V23 行情状态。只在 UTC 四小时线完整收盘时更新，沿用 V21 的趋势判定。"""
import numpy as np
import pandas as pd

STEP = 300_000
BLOCK = 48
WARMUP = 200


def _smooth(x, n, alpha, first=0):
    """Seed with n defined observations, then use the EMA or Wilder recurrence."""
    out = np.full(len(x), np.nan)
    seed = first + n - 1
    out[seed] = x[first:seed+1].mean()
    for j in range(seed+1, len(x)):
        out[j] = out[j-1] + alpha * (x[j] - out[j-1])
    return out


def _pct(a, b):
    return np.divide(100 * a, b, out=np.zeros_like(b), where=b != 0)


def _direction(high, low, close):
    fast, mid, slow = (_smooth(close, n, 2/(n+1)) for n in (20, 50, 200))
    up = np.diff(high, prepend=np.nan)
    down = -np.diff(low, prepend=np.nan)
    prev = np.r_[np.nan, close[:-1]]
    tr = np.maximum(high, prev) - np.minimum(low, prev)
    atr = _smooth(tr, 14, 1/14, first=1)
    pos = np.where((up > down) & (up > 0), up, 0.)
    neg = np.where((down > up) & (down > 0), down, 0.)
    plus = _pct(_smooth(pos, 14, 1/14, first=1), atr)
    minus = _pct(_smooth(neg, 14, 1/14, first=1), atr)
    dx = _pct(np.abs(plus-minus), plus+minus)
    adx = _smooth(dx, 14, 1/14, first=14)
    long = (close > fast) & (fast > mid) & (mid > slow) & (plus > minus)
    short = (close < fast) & (fast < mid) & (mid < slow) & (plus < minus)
    return np.select([long & (adx > 25), short & (adx > 25)], [1, -1], 0)


def classify(bars: pd.DataFrame) -> pd.DataFrame:
    """t 为五分钟收盘毫秒。满 200 根完整四小时线后，收盘价 > EMA20 > EMA50 >
    EMA200、DI+ > DI− 且 ADX14 > 25 为多，空头镜像。其余归入 range。
    首尾残缺四小时线不计，下一次四小时收盘前沿用上一次状态。
    """
    size = len(bars)
    side = np.zeros(size, dtype=np.int8)
    labels = np.full(size, "warmup", dtype=object)
    if size:
        t = bars["t"].to_numpy()
        if t[0] % STEP or not np.all(np.diff(t) == STEP):
            raise ValueError("Expected consecutive UTC five-minute closing timestamps")
        # A complete block ending 04:00 has close times 00:05 through 04:00.
        offset = int((1 - t[0] // STEP) % BLOCK)
        count = (size - offset) // BLOCK
        if count >= WARMUP:
            def blocks(field):
                values = bars[field].to_numpy(dtype=float)
                return values[offset:offset + count * BLOCK].reshape(count, BLOCK)

            high, low, close = blocks("high"), blocks("low"), blocks("close")
            if (not all(np.isfinite(x).all() for x in (high, low, close)) or
                    np.any((low <= 0) | (low > close) | (close > high))):
                raise ValueError("Invalid price in a closed four-hour block")
            signal = _direction(high.max(axis=1), low.min(axis=1), close[:, -1])
            first = offset + WARMUP * BLOCK - 1
            side[first:] = np.repeat(signal[WARMUP-1:], BLOCK)[:size-first]
            active = side[first:]
            labels[first:] = np.select([active > 0, active < 0],
                                       ["trend_up", "trend_down"], "range")
    return pd.DataFrame({"regime": labels, "trend_side": side}, index=bars.index)
