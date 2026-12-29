"""Causal taker imbalance features with one full five-minute bar of latency."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"supervised"))
from core import features


def add(bars, buy):
    base = features(bars)
    if not isinstance(buy,pd.Series) or not buy.index.equals(bars.index):
        raise ValueError("Taker buy time series must align exactly with the candles")
    volume = bars.volume
    valid = buy.notna()
    if not np.isfinite(buy[valid]).all() or (buy[valid]<0).any() or (buy[valid]>volume[valid]+1e-8).any():
        raise ValueError("Invalid buy-side BTC volume")
    # Row i's own flow is not consumed, even if an archive already knows it.
    # An invalid five-minute total makes all windows containing it invalid.
    numerator = (2*buy-volume).where(valid).shift(1)
    denominator = volume.where(valid).shift(1)
    causal_close = bars.close.shift(1)
    ratio = {n: numerator.rolling(n).sum()/denominator.rolling(n).sum() for n in (3,6,12,36)}
    pressure = {f"taker_net_{n*5}m":ratio[n] for n in ratio}
    pressure.update(taker_change_15m_60m=ratio[3]-ratio[12],
                    taker_change_30m_180m=ratio[6]-ratio[36],
                    taker_price_response_15m=ratio[3]*causal_close.pct_change(3,fill_method=None)*10000,
                    taker_price_response_60m=ratio[12]*causal_close.pct_change(12,fill_method=None)*10000)
    return base.join(pd.DataFrame(pressure,index=bars.index).round(6))


if __name__=="__main__":
    from core import archive
    for venue in ("bn","okx"):
        bars=archive(venue,800)
        buy=bars.volume*.45
        buy.iloc[420]=np.nan
        full=add(bars,buy)
        assert full.shape[1]==59
        assert full.iloc[420,-8:].notna().all() and full.iloc[421,-8:].isna().all()
        assert full.iloc[456,-8:].isna().any() and full.iloc[457,-8:].notna().all()
        for size in (289,401,420,421,430,456,457,777):
            pd.testing.assert_frame_equal(add(bars.iloc[:size],buy.iloc[:size]),full.iloc[:size],check_exact=True)
    print("Eight taker features verified at both venues on eight causal prefixes")
