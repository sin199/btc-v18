"""V21 regime labels computed at the last five-minute row of each closed UTC 4h bar."""
import numpy as np
import pandas as pd

STEP = 300_000
BLOCK = 48


def _smooth(x, n, alpha, first=0):
    """Seed with n observations starting at the first defined value."""
    y = np.full(len(x), np.nan)
    k = first+n-1
    if k < len(x):
        y[k] = x[first:k+1].mean()
        for j in range(k+1, len(x)):
            y[j] = y[j-1]+alpha*(x[j]-y[j-1])
    return y


def _percent(a, b):
    return np.divide(100*a, b, out=np.zeros_like(b), where=b!=0)


def classify(bars):
    """Return causal labels and their inputs; an incomplete final block is ignored."""
    size = len(bars)//BLOCK*BLOCK
    if not bars.index.equals(pd.RangeIndex(len(bars))):
        raise ValueError("Expected a zero-based index")
    t = bars.t.to_numpy()[:size]
    if size and (t[0] % 86_400_000 or np.any(np.diff(t)!=STEP)):
        raise ValueError("Expected a continuous five-minute grid from UTC midnight")

    def blocks(key):
        return bars[key].to_numpy(dtype=float)[:size].reshape(-1, BLOCK)

    high = blocks("h").max(axis=1)
    low = blocks("l").min(axis=1)
    c = blocks("c")[:,-1]
    if not np.isfinite([high,low,c]).all() or np.any((high<c)|(low>c)|(low<=0)):
        raise ValueError("Invalid closed four-hour prices")
    n = len(c)
    i = pd.Index(np.arange(BLOCK-1, size, BLOCK), name="i")
    prev = pd.Series(c).shift().to_numpy()
    tr = np.maximum(high, prev)-np.minimum(low, prev)
    base = pd.Series(tr).shift().rolling(14).mean().to_numpy()
    ratio = np.divide(tr, base, out=np.full(n, np.nan), where=base>0)
    upper = pd.Series(high).shift().rolling(6).max().to_numpy()
    lower = pd.Series(low).shift().rolling(6).min().to_numpy()

    up = pd.Series(high).diff().to_numpy()
    down = -pd.Series(low).diff().to_numpy()
    atr = _smooth(tr, 14, 1/14, 1)
    plus = _percent(_smooth(np.where((up>down)&(up>0), up, 0), 14, 1/14, 1), atr)
    minus = _percent(_smooth(np.where((down>up)&(down>0), down, 0), 14, 1/14, 1), atr)
    dx = _percent(np.abs(plus-minus), plus+minus)
    adx = _smooth(dx, 14, 1/14, 14)
    fast, mid, slow = (_smooth(c, p, 2/(p+1)) for p in (20,50,200))

    direction = np.select([(c>fast)&(fast>mid)&(mid>slow)&(plus>minus),
                           (c<fast)&(fast<mid)&(mid<slow)&(plus<minus)], [1,-1], 0)
    trend = (adx>25)&(direction!=0)
    burst = (ratio>=1.5)&((c>upper)|(c<lower))
    warmup = np.arange(n)<199
    label = np.select([warmup, burst, trend], ["warmup","expansion","trend"], "range")
    bias = np.select([warmup, burst, trend], [0, np.where(c>upper, 1, -1), direction], 0)
    return pd.DataFrame(dict(regime=label, bias=bias, ema20=fast, ema50=mid, ema200=slow,
                             adx14=adx, di_plus=plus, di_minus=minus, tr_ratio=ratio,
                             prior_high=upper, prior_low=lower), index=i)
