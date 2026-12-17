"""Post-hoc diagnostics. These labels never enter training or the simulated alerts."""
from pathlib import Path
import argparse
from modules import features, ev
from score import events as original, pairing, ledger
import pandas as pd
import numpy as np


def bjt(ts):
    return pd.to_datetime(ts, unit="ms", utc=True).dt.tz_convert("Asia/Shanghai").dt.strftime("%Y-%m-%d %H:%M")


def run(source, dest):
    alerts = pd.read_csv(source/"alerts.csv")
    events = pd.read_csv(source/"events.csv")
    trace = pd.read_csv(source/"decisions.csv.gz")
    details, filtered = [], []
    for venue in ("bn","okx"):
        bars = features.load(venue)
        market = trace[trace.venue==venue]
        frozen = original(bars)
        for key in ("P","A"):
            a = alerts[(alerts.venue==venue)&(alerts.method==key)]
            known = events[(events.venue==venue)&(events.method==key)]
            check = ledger(bars,a.i,a.side)
            matched = pairing(bars,frozen[frozen.e.isin(known.i)],check)
            np.testing.assert_array_equal(matched.hit,known.hit)
            avail = set(market.i)
            rows = []
            for r in matched.itertuples():
                candidates = ev.eligible(r.e,r.first,r.d,bars)
                valid = sum(i in avail for i in candidates)
                reason = r.reason if valid else ("boundary" if len(candidates) else "no_window")
                rows.append(dict(venue=venue,method=key,end_i=r.e,ts_ms=r.t,side=r.d,
                    move_bp=r.move,windows=valid,reason=reason,lead_min=r.hitLead))
            q = pd.DataFrame(rows)
            q.insert(2,"end_bjt",bjt(q.ts_ms))
            details.append(q)
        base = alerts[(alerts.venue==venue)&(alerts.method=="P")]
        vetoed = market[market.veto][["venue","i","D","F","direction","pressure","sent_A"]]
        selected = base.merge(vetoed,on=["venue","i"],validate="one_to_one")
        selected.insert(0,"alert_bjt",bjt(selected.ts_ms))
        filtered.append(selected[["venue","alert_bjt","i","side","D","F","direction","pressure",
                                  "sent_A","correct","net_bp","hit","event_i"]])
    dest.mkdir(exist_ok=False)
    df = pd.concat(details,ignore_index=True)
    counts = df.groupby(["venue","method","side","reason"],as_index=False).size()
    for name,data in (("reasons",counts),("events",df),("veto",pd.concat(filtered))):
        data.to_csv(dest/(name+".csv"),index=False,lineterminator="\n",float_format="%.12g")
    print(counts.groupby(["venue","method","reason"])["size"].sum().unstack(fill_value=0).to_string())


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("source",type=Path)
    parser.add_argument("dest",type=Path)
    args=parser.parse_args()
    run(args.source,args.dest)
