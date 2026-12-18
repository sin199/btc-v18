"""Causal 5-minute factors using only the exchange being evaluated."""
from contextlib import chdir
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parent
sys.path.insert(0, str(RESEARCH))

from common import D, N, T
from train import features as v18_features, htf
from integrity import okxdata

BAR_MS = 300_000
DAY_MS = D * BAR_MS


def lag(values, bars=1):
    return pd.Series(values).shift(bars).to_numpy()


def rolling(values, bars, stat="mean"):
    window = pd.Series(values).rolling(bars)
    return getattr(window, stat)().to_numpy()


def roc(values, bars):
    return 10_000 * np.log(values / lag(values, bars))


def asof(source_ms, values, decision_ms, wait_ms, max_age_ms):
    """Lag publication conservatively and refuse to carry old values indefinitely."""
    available = source_ms + wait_ms
    if not np.all(np.diff(available) > 0):
        raise ValueError("Source timestamps must be strictly increasing")
    chosen = np.searchsorted(available, decision_ms, side="right") - 1
    index = np.maximum(chosen, 0)
    valid = (chosen >= 0) & (decision_ms - available[index] <= max_age_ms)
    return np.where(valid, values[index], np.nan)


def load(venue):
    name = {"bn": "binance.bin", "okx": "okx.bin"}[venue]
    shape = (N, 10 if venue == "bn" else 9)
    bars = np.fromfile(RESEARCH / name, dtype="<f8").reshape(shape)
    np.testing.assert_array_equal(bars[:, 0], T + np.arange(N) * BAR_MS)
    o, h, l, c, volume, quote = bars[:, 1:7].T
    if not (np.isfinite(bars).all() and (l > 0).all() and
            (l <= np.minimum(o, c)).all() and (h >= np.maximum(o, c)).all() and
            (volume > 0).all() and (quote > 0).all()):
        raise ValueError(f"Invalid OHLCV archive for {venue}")

    checks = pd.read_csv(HERE / "data/candle-checks.csv")
    checks = checks[checks.venue == venue]
    indexes = ((checks.open_ms.to_numpy() - T) // BAR_MS).astype(int)
    np.testing.assert_allclose(bars[indexes, :7], checks.iloc[:, 1:], rtol=1e-8, atol=1e-8)
    return bars


def price_factors(bars):
    unsigned, signed = v18_features(bars)
    c = bars[:, 4]
    r = roc(c, 1)
    trend = roc(c, 12)
    volatility = np.sqrt(0.5 * (rolling(r ** 2, 12) + rolling(r ** 2, D)))
    pressure = trend / (volatility * np.sqrt(12) + 1)
    trend_features = np.column_stack([htf(bars, np.arange(N), n) for n in (12, 48)]).astype(float)
    trend_features[:11, 0] = np.nan
    trend_features[:47, 1] = np.nan
    # Fine-grained range proximity and compression beyond the frozen V18 matrix.
    extra = []
    for size in (12, 48):
        high = lag(rolling(bars[:, 2], size, "max"))
        low = lag(rolling(bars[:, 3], size, "min"))
        down_wick = np.maximum(0, 10_000 * np.log(low / bars[:, 3]))
        up_wick = np.maximum(0, 10_000 * np.log(bars[:, 2] / high))
        extra.extend([
            10_000 * np.log(c / high), 10_000 * np.log(c / low),
            up_wick * (c <= high), down_wick * (c >= low),
        ])
    fast = np.sqrt(rolling(r * r, 6))
    extra.extend([fast / (volatility + 0.1), pressure])
    return (np.column_stack([signed, trend_features]),
            np.column_stack([signed, trend_features, unsigned, *extra]), trend, volatility)


def oi_factors(venue, times, micro):
    if venue == "bn":
        # Use the sample in the first row of a UTC day. Treat its period as end-stamped
        # only after an extra day, so either common labeling convention is safe.
        daily = micro.oi.to_numpy()[::D]
        sample_ms = times[::D] - BAR_MS
    else:
        data = pd.read_csv(HERE / "data/okx-daily-oi.csv")
        sample_ms = data.ts_ms.to_numpy()
        daily = data.btc.to_numpy()
    aligned = asof(sample_ms, daily, times, DAY_MS + BAR_MS, DAY_MS - BAR_MS)
    columns = [roc(aligned, D), roc(aligned, 3 * D), roc(aligned, 7 * D)]
    if venue == "bn":
        intraday = lag(micro.oi.to_numpy(), 2)
        columns += [roc(intraday, 12), roc(intraday, 48),
                    np.log(lag(micro.accounts.to_numpy(), 2)),
                    np.log(lag(micro.top.to_numpy(), 2))]
    return np.column_stack(columns[:3]), np.column_stack(columns)


def funding_data(venue):
    funding = pd.read_csv(HERE / f"data/{venue}-funding.csv")
    if not (np.isfinite(funding.rate).all() and (funding.ts_ms.diff().dropna() > 0).all()):
        raise ValueError(f"Invalid funding series for {venue}")
    return funding


def funding_factors(times, funding):
    t = funding.ts_ms.to_numpy()
    r = 10_000 * funding.rate.to_numpy()
    age = 9 * 3_600_000
    direct = asof(t, r, times, BAR_MS, age)
    changes = asof(t, r - lag(r), times, BAR_MS, age)
    recent = asof(t, rolling(r, 3, "sum"), times, BAR_MS, age)
    return np.column_stack([direct, changes, recent])


def flow_factors(venue, bars):
    if venue == "bn":
        with np.load(RESEARCH / "minute.npz") as data:
            v, buy, c = (data[name] for name in ("v", "buy", "c"))
        np.testing.assert_allclose(v.sum(1), bars[:, 5])
        np.testing.assert_allclose(buy.sum(1), bars[:, 7])
        np.testing.assert_array_equal(c[:, -1], bars[:, 4])
        valid = (v > 0).all(1) & (buy >= 0).all(1) & (buy <= v).all(1)
    else:
        with chdir(RESEARCH):
            v, buy, _, _, _, valid, _ = okxdata(bars)
    volume = np.where(valid, v.sum(1), np.nan)
    delta = np.where(valid, (2 * buy - v).sum(1), np.nan)
    columns = []
    for size in (1, 3, 12, 48, D):
        normalized = rolling(delta, size, "sum") / rolling(volume, size, "sum")
        columns.append(normalized)
    early = (2 * buy[:, :3] - v[:, :3]).sum(1) / v[:, :3].sum(1)
    late = (2 * buy[:, 3:] - v[:, 3:]).sum(1) / v[:, 3:].sum(1)
    columns.append(np.where(valid, late - early, np.nan))

    # Regress the prior day of 5-minute returns on signed flow, with an intercept.
    # The current price shock is out of sample for its local regression.
    x = columns[0]
    y = roc(bars[:, 4], 1)
    mx, my = (lag(rolling(z, D)) for z in (x, y))
    cov = lag(rolling(x * y, D)) - mx * my
    var = lag(rolling(x * x, D)) - mx ** 2
    beta = cov / np.maximum(var, 1e-5)
    surprise = y - (my + beta * (x - mx))
    imbalance = columns[2]
    move = roc(bars[:, 4], 12)
    residuals = np.column_stack([
        beta, surprise, rolling(surprise, 3), rolling(surprise, 12),
        imbalance * move, imbalance - lag(imbalance, 12),
    ])
    flow = np.column_stack(columns)
    return flow, residuals


def depth_factors(micro):
    depth = pd.read_csv(RESEARCH / "depth.csv")
    depth = depth.where((depth.sec0 <= 90) & (depth.sec1 <= 295), np.nan, axis=0)
    close = []
    for bid, ask in [(micro.bid, micro.ask), (micro.bid1, micro.ask1)]:
        tilt = lag(((bid - ask) / (bid + ask)).to_numpy())
        close.extend([tilt, tilt - lag(tilt, 3)])
    near_open = (depth.bid0 - depth.ask0) / (depth.bid0 + depth.ask0)
    near_close = (depth.bid1 - depth.ask1) / (depth.bid1 + depth.ask1)
    close += [lag((near_close - near_open).to_numpy()),
              lag(np.log((depth.bid1 + depth.ask1) / (depth.bid0 + depth.ask0)).to_numpy())]
    return np.column_stack(close)


def matrices(venue, bars):
    times = bars[:, 0].astype("int64") + BAR_MS
    linear, price, trend, volatility = price_factors(bars)
    micro = pd.read_csv(RESEARCH / "micro.csv") if venue == "bn" else None
    oi_daily, oi = oi_factors(venue, times, micro)
    funding = funding_factors(times, funding_data(venue))
    flow, residuals = flow_factors(venue, bars)
    absorption = np.column_stack([price, flow, residuals])
    positions = np.column_stack([absorption, oi])
    predictors = dict(linear=linear, price=price, daily_oi=np.column_stack([price, oi_daily]),
                      flow=np.column_stack([price, flow]), absorption=absorption,
                      positions=positions, funding=np.column_stack([positions, funding]))
    if venue == "bn":
        predictors["depth"] = np.column_stack([positions, depth_factors(micro)])
    eligible = np.isfinite(np.column_stack([flow, residuals])).all(1)
    return predictors, trend, volatility, eligible
