"""V23 条件入场复核。每一行仍对应预警 T，最迟使用 T+5 收盘。"""
import numpy as np
import pandas as pd


def build(bars: pd.DataFrame, side: int) -> pd.DataFrame:
    """用固定预警方向计算 23 项特征，正向表示有利于该侧。

    输入每根五分钟线的 t 为 UTC 收盘毫秒。bp 距离均以 T 收盘价为分母。
    首 12 行无完整一小时变化，末行无等待柱，均保留原索引并置为 NaN。
    """
    if not np.isscalar(side) or isinstance(side, (bool, np.bool_)) or side not in (-1, 1):
        raise ValueError("Expected one fixed long or short side")
    t = bars.t.to_numpy()
    if len(t) and (t[0] % 300_000 or (np.diff(t) != 300_000).any()):
        raise ValueError("Expected continuous five-minute close times")
    tape = bars[["open", "high", "low", "close", "volume"]].astype(float)
    o, h, l, c, v = (tape[k] for k in tape)
    if (not np.isfinite(tape.to_numpy()).all() or (l <= 0).any() or (v <= 0).any()
            or (l > np.minimum(o, c)).any() or (h < np.maximum(o, c)).any()):
        raise ValueError("Expected valid OHLC and positive volume")

    # All references, including the structural invalidation level, end at T.
    ret = np.log(c).diff()*1e4
    f = {f"move_{n*5}m_bp": side*(c/c.shift(n)-1)*1e4 for n in (1, 3, 6, 12)}
    for n in (3, 12):
        high, low = h.rolling(n).max(), l.rolling(n).min()
        f[f"position_{5*n}m"] = side*(2*c-high-low)/(high-low).clip(lower=1e-8)
        f[f"rms_{5*n}m_bp"] = np.sqrt(ret.pow(2).rolling(n).mean().clip(lower=0))
    f["efficiency_60m"] = side*ret.rolling(12).sum()/ret.abs().rolling(12).sum().clip(lower=1e-8)
    mean_volume = v.rolling(12).mean()
    f["log_volume_15m_vs_60m"] = np.log(v.rolling(3).mean()/mean_volume)
    top, bottom = h.rolling(3).max(), l.rolling(3).min()
    edge, opposite = (bottom, top) if side == 1 else (top, bottom)
    # Same rounding and clipping order as supervised/core.py::stop_price.
    risk = (side*(1-edge/c)*1e4).clip(15, 45)
    stop = c*(1-side*risk/1e4)
    f["initial_risk_bp"] = risk

    # Exactly one forward shift. At row i this is the candle [T, T+5).
    wo, wh, wl, wc, wv = (tape[k].shift(-1) for k in tape)
    best, worst = (wh, wl) if side == 1 else (wl, wh)
    for name, price in (("open", wo), ("best", best), ("worst", worst), ("close", wc)):
        f[f"wait_{name}_bp"] = side*(price-c)/c*1e4
    width = (wh-wl).clip(lower=1e-8)
    f["wait_body"] = side*(wc-wo)/width
    f["wait_position"] = side*(2*wc-wh-wl)/width
    f["wait_move_in_rms"] = f["wait_close_bp"]/f["rms_60m_bp"].clip(lower=1.)
    f["wait_log_volume_vs_60m"] = np.log(wv/mean_volume)
    f["wait_log_volume_vs_5m"] = np.log(wv/v)
    f["wait_stop_margin_r"] = side*(worst-stop)/(c-stop).abs()
    f["wait_band_margin_bp"] = 15-f["wait_close_bp"].abs()
    f["wait_breakout_15m_bp"] = side*(wc-opposite)/c*1e4
    result = pd.DataFrame(f, index=bars.index).round(6)
    result.iloc[:12] = np.nan
    result.iloc[-1:] = np.nan
    return result


if __name__ == "__main__":
    # A prefix of n completed candles has n-1 fully observable waiting candles.
    rng = np.random.default_rng(23)
    close = 50000 + rng.normal(size=360).cumsum()*25
    opening = np.r_[close[0], close[:-1]]
    sample = pd.DataFrame(dict(t=np.arange(1, 361)*300_000, open=opening,
                               high=np.maximum(opening, close)+10,
                               low=np.minimum(opening, close)-10,
                               close=close, volume=rng.uniform(1, 100, size=len(close))))
    for s in (-1, 1):
        full = build(sample, s)
        assert full.shape == (360, 23) and np.isfinite(full.iloc[12:-1]).all().all()
        for n in (1, 12, 13, 14, 51, 288, 359):
            prefix = build(sample.iloc[:n], s)
            assert prefix.iloc[-1].isna().all()
            pd.testing.assert_frame_equal(prefix.iloc[:-1], full.iloc[:n-1], check_exact=True)
    print("PASS T+5 prefix checks for both sides")
