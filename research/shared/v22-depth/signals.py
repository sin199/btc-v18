"""V22-10 offline forecasts. All timestamps are UTC milliseconds."""
from hashlib import sha256
import json
from math import isfinite, pi, sqrt
from pathlib import Path

import numpy as np
from scipy.special import expit

HOUR = 3_600_000
BAR = 300_000
MODEL_HASH = "c19c007c55dbdb6ed5cfbf5074ca7fd411aaa1c665678e97a2fcc71aff340d9f"


def _load():
    data = Path(__file__).with_name("model.json").read_bytes()
    if sha256(data).hexdigest() != MODEL_HASH:
        raise ValueError("V22-09 model digest mismatch")
    model = json.loads(data)
    return tuple(np.asarray(model[k]) for k in ("mu", "sd", "coef"))


_MU, _SD, _COEF = _load()


def _window(t, bars):
    """Accept only the already-filtered confirmed OKX bars for this hour."""
    if t % HOUR or len(bars) < 274 or any(t - i * BAR not in bars for i in range(1, 13)):
        raise ValueError("expected an hourly cut, 274 valid bars and a complete final hour")
    rows = []
    for stamp in sorted(bars):
        row = bars[stamp]
        if (stamp % BAR or not t - 24 * HOUR <= stamp < t
                or len(row) != 9 or row[0] != str(stamp) or row[-1] != "1"):
            raise ValueError("invalid candle time or confirmation")
        rows.append(row[1:8])
    data = np.asarray(rows, dtype=float)
    o, h, low, c = data[:, :4].T
    if (not np.isfinite(data).all() or np.any(data <= 0)
            or np.any(low > np.minimum(o, c)) or np.any(h < np.maximum(o, c))):
        raise ValueError("invalid OHLC or volume")
    return data


def _baseline(t, day):
    """V22-09 design, standardization and first logit, with no retraining."""
    last = day[-12:]
    squares = (1e4 * np.log(day[:, 3] / day[:, 0])) ** 2
    short, long = squares[-12:].mean(), squares.mean()
    v = max(1., np.sqrt(3 * (short + long)))
    ret, pos = [], []
    for n in (1, 3, 6, 12):
        w = last[-n:]
        high, low, c = w[:, 1].max(), w[:, 2].min(), w[-1, 3]
        ret.append(1e4 * np.log(c / w[0, 0]) / v)
        pos.append((2*c - high - low) / (high - low) if high > low else 0.)
    length = abs(last[:, 3] - last[:, 0]).sum()
    efficiency = (last[-1, 3] - last[0, 0]) / length if length else 0.
    avg = day[:, 5].mean()
    angle = 2 * np.pi * (t // HOUR % 24) / 24
    x = np.array([*ret, *pos, np.log(v), .5 * np.log(max(short, 1) / max(long, 1)),
                  np.log(last[-1, 5] / avg), np.log(last[:, 5].mean() / avg),
                  efficiency, np.sin(angle), np.cos(angle)])
    if not np.isfinite(x).all():
        raise ValueError("nonfinite candle features")
    z = np.column_stack([np.ones(1), np.clip((x[None, :] - _MU) / _SD, -5, 5)])
    logit = float((z @ _COEF.T)[0, 0])
    regime = "TREND" if abs(efficiency) >= .30 else "RANGE"
    regime += "_EXPAND" if short >= long else "_CONTRACT"
    return logit, float(v), regime


def _number(value):
    """Unavailable auxiliary observations never remove a forecast."""
    try:
        value = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return value if isfinite(value) else None


def _change(end, start):
    end, start = _number(end), _number(start)
    if start is None or end is None or start <= 0 or end <= 0:
        return None
    return _number(1e4 * (end / start - 1))


def predict(t, bars, early, late):
    """Return the unconditional pair, B's optional signal and descriptive data."""
    first, second = _number(early.get("depth")), _number(late.get("depth"))
    if any(x is None or abs(x) > 1 for x in (first, second)):
        raise ValueError("both normalized depth observations are required")
    delta = second - first
    logit, v, regime = _baseline(t, _window(t, bars))
    pa, pb = float(expit(logit)), float(expit(logit + .1 * delta))
    a, b = (1 if p >= .5 else -1 for p in (pa, pb))
    alarm = sqrt(2 / pi) * v >= 14
    signal = b if alarm and max(pb, 1 - pb) >= .55 else 0
    return dict(pa=pa, pb=pb, a=a, b=b, alarm=alarm, signal=signal,
                regime=regime, v=v, delta=delta, flow=_number(late.get("flow")),
                basis=_change(late.get("mid"), late.get("index")),
                oi_return=_change(late.get("oi"), early.get("oi")),
                mid_return=_change(late.get("mid"), early.get("mid")))
