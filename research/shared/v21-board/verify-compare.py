"""Check the Binance signal lists, executions and expiry totals without the exporter."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parents[1]
LEGACY = RESEARCH/"codex-b/versions"
BAR = 300_000
SLOT = 96*BAR
START = 1789603200000  # 2026-09-17 UTC, first signal candle opens here.
END = START+90*288*BAR
ORIGIN = END-365*288*BAR
VERSIONS = {"V15":"V15","V16":"V16","V17":"V17.1"}
COUNTS = {"V15":993,"V16":7,"V17":831,"V21":11}


def read(path):
    return pd.read_csv(path,float_precision="round_trip")


def check_lists(rows):
    # Legacy decisions are impulses at confirmation closes, never persistent states.
    grid = read(LEGACY/"results/decisions.csv.gz")
    grid = grid[grid.venue=="bn"].set_index("i")
    np.testing.assert_array_equal(grid.index,np.arange((START-ORIGIN)//BAR,(END-ORIGIN)//BAR-12))
    active = grid.live16.fillna(0)
    np.testing.assert_array_equal(grid.V16,active.where(active!=active.shift(fill_value=0),0))
    reviewed = grid["V17.1"]!=0
    np.testing.assert_array_equal(grid.loc[reviewed,"V17.1"],grid.V15.shift(1)[reviewed])
    legacy = read(LEGACY/"results/alerts.csv.gz")
    for key,name in VERSIONS.items():
        issued = grid.loc[grid[name]!=0,name]
        calls = legacy[(legacy.venue=="bn")&(legacy.method==name)].sort_values("i")
        np.testing.assert_array_equal(calls.i,issued.index)
        np.testing.assert_array_equal(calls.s,issued)
        np.testing.assert_array_equal(calls.ts_ms,ORIGIN+(issued.index+1)*BAR)
        actual = rows[rows.version==key]
        np.testing.assert_array_equal(actual[["t","side"]],calls[["ts_ms","s"]])
        for minute,suffix in [(30,"30"),(60,"")]:
            cols = ["entry",f"m{minute}.exit",f"m{minute}.gross",f"m{minute}.net"]
            saved = ["entry","finish"+suffix,"gross"+suffix,"funded"+suffix]
            np.testing.assert_allclose(actual[cols],calls[saved],atol=1e-8,rtol=0)

    # Reconstruct R10 000 on the full R9 clock, including its final unpaired slot.
    grid = read(HERE.parent/"v21-repeat/results/grid.csv.gz")
    g = grid[(grid.period=="main")&(grid["shift"]==0)].sort_values("t")
    assert g.t.diff().dropna().eq(SLOT).all() and g.t.iat[-1]==END-SLOT
    side = g.bn_trend.where(g.bn_trend==g.by_trend,0)
    chosen = (side!=0)&(side==g.bn_tilt)&(side==g.by_tilt)
    episode = side.ne(side.shift()).cumsum()
    main = g.t%(3*SLOT)!=0
    earlier = chosen.groupby([episode,main]).cumsum()-chosen.astype(int)
    selected = main & chosen & (earlier>0) & (g.t>START) & (g.t+12*BAR<=END)
    expected = np.column_stack([g.t[selected],side[selected]])
    clock = read(HERE.parent/"v21-clock/results/opportunities.csv.gz")
    use = (clock.period=="main")&(clock.window=="open")&(clock.t>START)&clock.s000
    np.testing.assert_array_equal(clock.loc[use,["t","side"]],expected)
    np.testing.assert_array_equal(rows.loc[rows.version=="V21",["t","side"]],expected)


def check_prices(rows):
    bars = np.fromfile(RESEARCH/"binance.bin",dtype="<f8").reshape(-1,10)
    np.testing.assert_array_equal(bars[:,0],np.arange(ORIGIN,END,BAR))
    rates = read(LEGACY.parent/"data/bn-funding.csv")
    final = read(LEGACY/"last-funding.csv")
    rates = pd.concat([rates,final[final.venue=="bn"]])
    times = ((rates.ts_ms+SLOT//2)//SLOT)*SLOT
    assert (times-rates.ts_ms).abs().max()<=1000
    assert times.diff().dropna().eq(SLOT).all() and times.iat[-1]==END
    cash = pd.Series((rates.rate*rates.mark).to_numpy(),index=times)
    assert np.isfinite(cash).all()
    t,s = rows.t.to_numpy(),rows.side.to_numpy()
    assert ((t%BAR==0)&(t>START)&(t+12*BAR<=END)).all()
    opened = t+BAR
    entry = bars[(opened-ORIGIN)//BAR,1]
    np.testing.assert_array_equal(rows.entry,entry)
    # At most one settlement falls in (entry, expiry], including the final 00:00.
    due = (opened//SLOT+1)*SLOT
    for minute in (30,60):
        expires = t+minute*60_000
        price = bars[(expires-ORIGIN)//BAR-1,4]
        gross = s*10000*(price-entry)/entry
        funding = -s*10000*np.where(due<=expires,cash.loc[due].to_numpy(),0)/entry
        ratio = price/entry
        slip = 2*(1+ratio)
        fee = 5*(1+ratio+s*.0002*(1-ratio))
        net = gross-slip-fee+funding
        base = f"m{minute}."
        np.testing.assert_array_equal(rows[base+"exit"],price)
        for key,values in (("gross",gross),("funding",funding),("net",net)):
            np.testing.assert_allclose(rows[base+key],values,rtol=0,atol=1e-8)
        for v,count in COUNTS.items():
            mask = rows.version.eq(v).to_numpy()
            assert mask.sum()==count
            observed = rows.loc[mask,base+"net"]
            np.testing.assert_allclose([observed.sum(),observed.mean(),(observed>0).sum()],
                                       [net[mask].sum(),net[mask].mean(),(net[mask]>0).sum()],
                                       atol=1e-7,rtol=0)
            print(v,minute,"min",count,"signals",int((gross[mask]>0).sum()),"gross wins",
                  int((net[mask]>0).sum()),"net wins",round(net[mask].mean(),6),"mean net bp")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    data = json.loads((HERE/"public/compare.json").read_text(encoding="utf-8"))
    assert isinstance(data,list) and len(data)==sum(COUNTS.values())
    assert all(type(r["t"]) is int and type(r["side"]) is int for r in data)
    rows = pd.json_normalize(data).sort_values(["t","version"])
    assert not rows.duplicated(["version","t"]).any() and rows.side.isin([-1,1]).all()
    check_lists(rows)
    check_prices(rows)
    print("PASS",len(rows),"Binance signals and",2*len(rows),"expiries")
