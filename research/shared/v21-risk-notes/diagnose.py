"""Read-only BTC stop proximity on frozen V21 candidates. No stop fills inferred."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
OLD = HERE.parent/"v21-consensus"
sys.path.insert(0,str(OLD))
from market6 import inputs, read, venue_data, STEP

DISTANCES = (50,100,200,300,500,1000)


def level_hits(side, entry, high, low, volume):
    """Compare exact fractions in integer cents, including a touch on either boundary."""
    active = volume>0
    assert side in (-1,1) and active.any()
    ref = round(entry*100)
    price = low[active].min() if side==1 else high[active].max()
    adverse = side*(ref-round(price*100))
    return [adverse*10000>=d*ref for d in DISTANCES]


def path_matrix(group,bars):
    times = bars.t.to_numpy()
    hi,lo,qty = (bars[k].to_numpy() for k in ("hlv"))
    prices = bars[["o","h","l","c"]].to_numpy()*100
    np.testing.assert_allclose(prices,np.rint(prices),rtol=0,atol=1e-6)
    hits = []
    for r in group.itertuples():
        a,b = times.searchsorted([r.entry_ms,r.exit_ms])
        assert r.side==r.consensus and r.entry_ms==r.t+STEP
        assert times[a]==r.entry_ms and times[b-1]+STEP==r.exit_ms
        assert r.entry==bars.o.iat[a] and r.exit==bars.c.iat[b-1]
        assert (b-a)*STEP==r.hours*3600000-STEP
        flags = level_hits(r.side,r.entry,hi[a:b],lo[a:b],qty[a:b])
        # Independent per-candle check using floating-point price boundaries.
        boundary = r.entry*(1-r.side*np.asarray(DISTANCES)/10000)
        candle = (lo if r.side==1 else hi)[a:b]
        touched = (r.side*(candle[:,None]-boundary)<=1e-8)&(qty[a:b,None]>0)
        np.testing.assert_array_equal(flags,touched.any(axis=0))
        assert flags==sorted(flags,reverse=True)
        hits.append(flags)
    return np.array(hits,dtype=bool)


def run(out):
    inputs()
    subprocess.run(["sha256sum","--quiet","-c","SHA256SUMS"],cwd=OLD,check=True)
    t = read(OLD/"results/trades.csv.gz")
    s = t[(t.period=="main")&t.window.isin(["open","day"])&(t.group=="agree")]
    assert s.status.eq("fill").all() and not s.duplicated(["venue","t","hours"]).any()
    summaries,levels = [],[]
    for venue,(bars,_) in venue_data("main").items():
        for hours,n in ((8,195),(24,92)):
            g = s[(s.venue==venue)&(s.hours==hours)].sort_values("t")
            y = g.funded.to_numpy()
            assert len(y)==n and np.isfinite(y).all() and not (y==0).any()
            w,l = y[y>0].mean(),-y[y<0].mean()
            rate = (y>0).mean()
            be = l/(w+l)
            np.testing.assert_allclose((rate-be)*(w+l),y.mean(),atol=1e-9)
            label = dict(venue=venue,minutes=hours*60-5,trades=n)
            summaries.append(dict(**label,win_bp=w,loss_bp=l,net_win_rate=rate,breakeven=be,
                edge_pp=100*(rate-be),avg_net_bp=y.mean(),ex_top3=np.sort(y)[:-3].mean(),
                avg_cost_bp=(g.gross-g.net).mean(),stress_bp=g.stress_funded.mean()))
            for d,hit in zip(DISTANCES,path_matrix(g,bars).T,strict=True):
                levels.append(dict(**label,stop_distance_bp=d,touches=hit.sum(),
                    touch_rate=hit.mean(),expiry_wins=(y>0).sum(),
                    touched_then_net_win=(hit&(y>0)).sum(),
                    touched_then_net_loss_ge_1pct=(hit&(y<=-100)).sum()))
    out.mkdir(parents=True)
    pd.DataFrame(summaries).to_csv(out/"economics.csv",index=False)
    pd.DataFrame(levels).to_csv(out/"touches.csv",index=False)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--output",type=Path,required=True)
    run(cli.parse_args().output)
