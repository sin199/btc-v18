"""Independently audit W07 pulses, cooldown effects, costs and cross-venue overlap."""
import argparse
from collections import Counter, deque
from math import isclose
from pathlib import Path
import subprocess

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
PHASES = ("main","earlier","extra")
KEYS = ("bn","okx")
METHODS = ("Neutral","Rising","LowerCut")


def read(name):
    return pd.read_csv(HERE/"results"/name,float_precision="round_trip")


def audit_grid(data):
    rows = []
    for (venue,phase),g in data.groupby(["venue","phase"]):
        last = dict.fromkeys(METHODS,-100)
        history = deque(maxlen=3)
        impacts = Counter()
        segment = None
        for r in g.itertuples():
            if r.seg!=segment:
                segment = r.seg
                history.clear()
            history.append(r)
            additional = False
            if len(history)==3:
                a,b,c = history
                additional = (a.i==c.i-2 and b.i==c.i-1 and a.choice==b.choice==c.choice!=0
                              and a.score<b.score<c.score and .75*c.cut<=c.score<c.cut)
            assert additional == r.rising_extra
            original = r.choice!=0 and r.score>=r.cut
            relaxed = r.choice!=0 and r.score>=r.lower
            for name,allowed in zip(METHODS,(original,original or additional,relaxed)):
                assert allowed == getattr(r,name+"_eligible")
                sent = r.choice if allowed and r.i-last[name]>6 else 0
                assert sent == getattr(r,name)
                if sent:
                    last[name] = r.i
            if r.Neutral and not r.Rising:
                assert last["Rising"]<r.i<=last["Rising"]+6
                cause = g.loc[g.i==last["Rising"]].iloc[0]
                impacts["original_alerts_suppressed"] += 1
                impacts["blocked_by_below_cut"] += int(cause.rising_extra)
                impacts["blocked_by_over_cut"] += int(cause.score>=cause.cut)
        rows.append(dict(venue=venue,phase=phase,n=len(g),**{k:impacts[k] for k in (
            "original_alerts_suppressed","blocked_by_below_cut","blocked_by_over_cut")}))
    return pd.DataFrame(rows)


def audit_logs(data, alerts, events):
    summaries = read("summary.csv").query("side=='all'").set_index(["venue","phase","method"])
    for key,e in events.groupby(["venue","phase","method"]):
        venue,phase,name = key
        a = alerts.query("venue==@venue and phase==@phase and method==@name").set_index("i")
        g = data.query("venue==@venue and phase==@phase")
        assert a.index.is_unique and e.e.is_unique
        assert dict(a.s)==dict(g.loc[g[name]!=0,["i",name]].to_numpy())
        used = e[e.hit].set_index("i")
        assert used.index.is_unique and set(used.index)==set(a.index[a.hit])
        assert (used.d==a.loc[used.index,"s"]).all() and (used.e==a.loc[used.index,"event"]).all()
        assert (used["first"]>used.index).all() and (used.e>=used.index+2).all()
        assert (used.early==((used["first"]-used.index)>=2)).all()
        costs = []
        for i,row in a.iterrows():
            buy,sell = (row.entry,row.finish) if row.s==1 else (row.finish,row.entry)
            v = 10000*(sell*.9998*.9995-buy*1.0002*1.0005)/row.entry
            assert isclose(row.net_bp,v,abs_tol=1e-7)
            costs.append(v)
        report = summaries.loc[key]
        assert (report.n,report.events,report.hits,report.early,report.unmatched)==(
            len(a),len(e),int(e.hit.sum()),int(e.early.sum()),int((~a.hit).sum()))
        assert isclose(report.early_f1,2*e.early.sum()/(len(a)+len(e)),abs_tol=1e-12)
        if costs:
            assert isclose(report.net_bp,float(np.mean(costs)),abs_tol=1e-7)


def event_overlap(events, changes):
    records = []
    for phase in PHASES:
        rows = changes.query("method=='Rising' and phase==@phase")
        for kind, z in (("extra_early",rows[rows.early & ~rows.early_ref]),
                        ("lost_early",rows[~rows.early & rows.early_ref])):
            binance = z[z.venue=="bn"].sort_values("e")
            okx = z[z.venue=="okx"].sort_values("e")
            rest = list(okx[["e","d"]].itertuples(index=False,name=None))
            matched = 0
            for row in binance.itertuples():
                pair = next((b for b in rest if b[1]==row.d and abs(b[0]-row.e)<=2),None)
                if pair is not None:
                    rest.remove(pair)
                    matched += 1
            records.append(dict(phase=phase,kind=kind,bn=len(binance),okx=len(okx),
                                same_side_within_10min=matched))
        for venue in KEYS:
            z = rows[rows.venue==venue]
            orig = events.query("venue==@venue and phase==@phase and method=='Neutral'")
            assert len(orig)==len(z) and orig.early.sum()==z.early_ref.sum()
            assert z.base_reason.notna().all()
    return pd.DataFrame(records)


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    dest = p.parse_args().output
    assert __debug__
    subprocess.run(["sha256sum","--quiet","-c","SHA256SUMS"],cwd=HERE,check=True)
    data, alerts, events = (read(file+".csv.gz") for file in ("decisions","alerts","events"))
    impacts = audit_grid(data)
    audit_logs(data,alerts,events)
    overlap = event_overlap(events,read("event_changes.csv"))
    dest.mkdir(parents=True,exist_ok=False)
    impacts.to_csv(dest/"cooldown.csv",index=False)
    overlap.to_csv(dest/"overlap.csv",index=False)
    print(len(data),"decision rows,",len(alerts),"alerts,",len(events),"event records checked")
