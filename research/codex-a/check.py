"""Independent checks for A01. The matcher is the original V18 implementation."""
from itertools import product
from pathlib import Path
import argparse
from modules import B, HERE, DAYS, D, features
from combine import combine, cooldown, RULES
from score import events as v18_events, ledger as v18_ledger, pairing as v18_pairing
import numpy as np
import pandas as pd


def guard():
    # All possible signals, including ties, on bars far enough apart to avoid suppression.
    toy = pd.DataFrame(product((-1,0,1),repeat=5),columns=["P","B","D","E","F"])
    toy["i"] = toy.index*7
    t = combine(toy)
    for r in t.itertuples():
        extra = r.E if r.E==r.D==r.F else 0
        wanted = r.P or extra
        if r.P and (r.D==r.F==-r.P or extra==-r.P):
            wanted = 0
        assert r.sent_A==wanted
    np.testing.assert_array_equal(cooldown(np.array([90,91,96,97]),np.array([1,1,-1,-1])),[1,0,0,-1])
    # Future inputs cannot alter past outputs, including the alert immediately before a split.
    later=toy.copy()
    later.loc[100:,["P","B","D","E","F"]]=0
    pd.testing.assert_frame_equal(t.iloc[:100],combine(later).iloc[:100])


def original_tape(venue, trace):
    frozen = pd.read_csv(B/"results/alerts.csv")
    for code, method, scope in [("P","R15_Price","year_last90"),("B","flow_event","micro")]:
        raw = frozen.query("venue==@venue and method==@method and scope==@scope")
        assert list(zip(raw.i,raw.side))==list(zip(trace.loc[trace[code]!=0,"i"],trace.loc[trace[code]!=0,code]))
    prev=pd.read_csv(HERE/"legacy.csv").query("venue==@venue")
    for key in ("V15","V17"):
        expected=prev[(prev.model==key)&prev.i.isin(trace.i)]
        assert list(zip(expected.i,expected.side))==list(zip(trace.loc[trace[key]!=0,"i"],trace.loc[trace[key]!=0,key]))
    if venue=="bn":
        v16=prev[prev.model=="V16"]
        idx=np.searchsorted(v16.i.to_numpy(),trace.i,side="right")-1
        assert (idx>=0).all()
        np.testing.assert_array_equal(v16.side.to_numpy()[idx],trace.V16)
    else:
        assert trace.V16.isna().all()


def verify(path):
    guard()
    def read(name):
        return pd.read_csv(path/(name+".csv"))
    traces = pd.read_csv(path/"decisions.csv.gz")
    folds, alerts, events, stats = [read(n) for n in ("folds","alerts","events","summary")]
    assert (folds.train_end<folds.cal_start).all() and (folds.cal_end<folds.test_start).all()
    assert (folds.test_end<(folds.fold+30)*D).all()
    assert len(traces)==2*25884 and not traces.duplicated(["venue","i"]).any()
    assert len(folds)==6 and len(stats)==60
    for venue in ("bn","okx"):
        bars=features.load(venue)
        x=traces[traces.venue==venue].copy()
        assert (x.i+12<(x.fold+30)*D).all()
        original_tape(venue,x)
        np.testing.assert_array_equal(x.D,np.sign(x.direction-.5))
        np.testing.assert_array_equal(x.F,np.sign(x.pressure-.5))
        np.testing.assert_array_equal(x.E,np.where(x[["up","down"]].max(axis=1)>=x.cut,np.sign(x.up-x.down),0))
        old=v18_events(bars)
        old=old[(old.e-275*D)%(30*D)>=12].copy()
        prior=-10
        for r in x.itertuples():
            proposed=r.P
            if proposed and r.D==r.F==-proposed:
                proposed=0
            elif not proposed and r.D==r.F==r.E:
                proposed=r.E
            if proposed and r.i>prior+6:
                prior=r.i
            else:
                proposed=0
            assert proposed==r.sent_A
        for key in (*RULES,"V15","V17"):
            a=alerts[(alerts.venue==venue)&(alerts.method==key)]
            e=events[(events.venue==venue)&(events.method==key)]
            signal=x[key if key in ("V15","V17") else "sent_"+key]
            np.testing.assert_array_equal(a.i,x.i[signal!=0])
            np.testing.assert_array_equal(a.side,signal[signal!=0])
            if key in RULES:
                assert (a.i.diff().dropna()>6).all()
            raw=v18_ledger(bars,a.i,a.side)
            refs=v18_pairing(bars,old,raw)
            np.testing.assert_array_equal(e.i,refs.e)
            np.testing.assert_array_equal(e.side,refs.d)
            np.testing.assert_array_equal(refs.hit,e.hit)
            np.testing.assert_allclose(refs.hitLead,e.lead_min,equal_nan=True)
            np.testing.assert_array_equal(a.hit,raw.hit)
            np.testing.assert_array_equal(a.correct,raw.right)
            np.testing.assert_array_equal(a.delayed_correct,raw.delayedRight)
            np.testing.assert_array_equal(a.ts_ms,raw.t)
            np.testing.assert_allclose(a.entry,raw.entry)
            np.testing.assert_allclose(a.exit,raw.end)
            assert (a[a.nonoverlap].i.diff().dropna()>=11).all()
            for slip,col in [(2,"net_bp"),(5,"stress_bp")]:
                cost=(5+slip)*(a.entry+a.exit) + (5*slip/10000)*a.side*(a.entry-a.exit)
                net=(10000*a.side*(a.exit-a.entry)-cost)/a.entry
                np.testing.assert_allclose(net,a[col],atol=1e-8,rtol=1e-8)
            for side in (0,1,-1):
                row=stats.query("venue==@venue and method==@key and side==@side").iloc[0]
                sub=a if not side else a[a.side==side]
                group=e if not side else e[e.side==side]
                assert row.alerts==len(sub) and row.events==len(group)
                assert row.hits==sub.hit.sum()==group.hit.sum()
                assert row.unmatched==len(sub)-row.hits
                np.testing.assert_allclose(row.net_bp,sub.net_bp.mean(),atol=1e-8)
        control=stats.query('venue==@venue and method=="P"').set_index("side")
        candidate=stats.query('venue==@venue and method=="A"').set_index("side")
        p,a=control.loc[0],candidate.loc[0]
        ok=(a.hits>p.hits and a.unmatched<=p.unmatched and a.unmatched_rate<=p.unmatched_rate
            and a.net_bp>0 and (candidate.hits>=control.hits).all())
        assert read("gates").set_index("venue").loc[venue,"passed"] == ok
        print(venue,"pass validation, candidate eligible:",ok)
    print("Verified",len(traces),"decisions,",len(alerts),"alert rows,",len(events),"event rows")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("results",type=Path,nargs="?",default=HERE/"results")
    verify(p.parse_args().results)
