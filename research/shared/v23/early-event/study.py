"""Evaluate executable lead on market-defined event IDs."""
import argparse
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from targets import events, targets

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"supervised"))
from core import H, SYMBOL, digest, features, probability, scores, select
from predict import load
sys.path.insert(0,str(HERE.parent/"joint-target"))
from evaluate import load_market, trade_result

NAMES = ("V23","event_head","reverse_on_head")


def load_head(venue):
    frozen = HERE/"frozen"
    hashes = json.loads((frozen/"lock.json").read_text())
    if set(hashes)!={"bn.json","okx.json","calibration.csv"}:
        raise ValueError("Unexpected model manifest")
    if any(digest(frozen/p)!=h for p,h in hashes.items()):
        raise ValueError("Frozen files changed")
    model = json.loads((frozen/f"{venue}.json").read_text())
    if model["venue"]!=venue or model["direction_head"]["classes"]!=[-1,0,1]:
        raise ValueError("Wrong market or labels")
    return model


def policy(bars, start, original, head):
    x = features(bars.iloc[:-H]).iloc[start:]
    if list(x)!=original["features"] or list(x)!=head["features"]:
        raise ValueError("Frozen feature mismatch")
    idx = x.index.to_numpy()
    values = x.to_numpy()
    t = bars.t.iloc[idx].to_numpy()
    old,_,_ = scores(original,values)
    new = probability(head["direction_head"],values)[:,[2,0]]
    base, _ = select(old,original["cuts"],t)
    alternative, _ = select(new,head["cuts"],t)
    reverse = -np.sign((bars.close-bars.close.shift(12)).iloc[idx].to_numpy()).astype(int)
    reverse = np.where(reverse==0,alternative,reverse)
    chosen = dict(V23=base,event_head=alternative,reverse_on_head=np.where(alternative!=0,reverse,0))
    raw = {}
    for name, values, cuts in (("V23",old,original["cuts"]),("event_head",new,head["cuts"])):
        rel = values/np.asarray(cuts)
        sign = np.sign(rel[:,0]-rel[:,1]).astype(int)
        raw[name] = np.where(rel.max(axis=1)>=1,sign,0)
    return idx,chosen,raw


def replay(venue, folder):
    period = "recent" if folder else "archive"
    bars, cash, start = load_market(venue,folder)
    idx, calendars, raw = policy(bars,start,load(venue),load_head(venue))
    event = events(bars)
    y = targets(bars)
    next_event = y["next"]
    execution = y["path"]
    slots = idx[(event[idx]==0) & (next_event[idx]-idx>=3) & (next_event[idx]-idx<=9)]
    opportunities = np.unique(next_event[slots])
    viable = set(next_event[slots[y["classes"][slots]!=0]])
    population = [dict(venue=venue,period=period,event=int(bars.t.iat[e]),side=int(event[e]),
                       at_least_one_viable=bool(e in viable)) for e in opportunities]
    viable_index = y["classes"][idx]!=0
    for name in ("V23","event_head"):
        # Count passage through the gate only after outcomes mature.
        threshold = set(next_event[idx[viable_index & (raw[name]!=0)]])
        matching = set(next_event[idx[viable_index & (raw[name]==y["classes"][idx])]])
        sent_any = set(next_event[idx[viable_index & (calendars[name]!=0)]])
        for e,row in zip(opportunities,population,strict=True):
            row[name+"_viable_crossed"] = e in threshold
            row[name+"_viable_crossed_right"] = e in matching
            row[name+"_viable_sent"] = e in sent_any
    detail = []
    for name, chosen in calendars.items():
        for i,s in zip(idx[chosen!=0],chosen[chosen!=0],strict=True):
            i,s = int(i),int(s)
            t = int(bars.t.iat[i])
            nearest = int(next_event[i])
            window = bool(3<=nearest-i<=9 and event[i]==0)
            stamp = int(bars.t.iat[nearest]) if window else None
            event_side = int(event[nearest]) if window else 0
            side = execution[s]
            hit = int(y["classes"][i])==s
            if hit:
                assert window and event_side==s and side["valid"][i] and side["win"][i]
            detail.append(dict(venue=venue,period=period,model=name,t=t,side=s,event=stamp,
                               event_side=event_side,lead_min=(nearest-i)*5 if window else None,
                               fill=bool(side["valid"][i]),target=bool(side["win"][i]),
                               early35=bool(execution["direction"][i]==s),event_direction=window and event_side==s,
                               event_hit=hit,viable_at_alert=bool(y["classes"][i]!=0),
                               opening=float(bars.open.iat[i+2]),reference=float(bars.close.iat[i]),
                               stop=float(side["stop"][i]),why=str(side["why"][i]),
                               **trade_result(bars,side,i,t,s,cash)))
    return detail,population


def earliest(group):
    return group.sort_values("t",kind="stable").drop_duplicates("event",keep="first")


def summarize(calls, population):
    summary,leads = [],[]
    for (period,venue), group in calls.groupby(["period","venue"],sort=False):
        universe = population.query("period==@period and venue==@venue")
        event_n = len(universe)
        assert event_n>0
        captured = {}
        for name in NAMES:
            f = group[group.model==name]
            good = earliest(f[f.event_hit])
            time_only = earliest(f[f.event.notna()])
            captured[name] = good.set_index("event")["lead_min"]
            summary.append(dict(period=period,venue=venue,model=name,alerts=len(f),events=event_n,
                                viable_events=int(universe.at_least_one_viable.sum()),time_events=len(time_only),
                                directions=int(f.event_direction.sum()),fill=int(f.fill.sum()),target=int(f.target.sum()),
                                joint35=int((f.early35 & f.target).sum()),tested_hits=int(f.event_hit.sum()),
                                caught=len(good),caught_up=int((good.side==1).sum()),caught_down=int((good.side==-1).sum()),
                                first_alert_caught=int(time_only.event_hit.sum()),
                                max_if_side_known=len(earliest(f[f.viable_at_alert])),
                                precision=len(good)/len(f),
                                recall=len(good)/event_n,median_lead=good.lead_min.median(),
                                net_bp=f.net_bp.mean(),stress_bp=f.stress_bp.mean()))
        for event in sorted(set(captured["V23"].index)|set(captured["event_head"].index)):
            old = captured["V23"].get(event,np.nan)
            new = captured["event_head"].get(event,np.nan)
            leads.append(dict(period=period,venue=venue,event=int(event),old_lead=old,new_lead=new,
                              extra_minutes=new-old))
        np.testing.assert_array_equal(group[group.model=="event_head"].t,group[group.model=="reverse_on_head"].t)
    return pd.DataFrame(summary),pd.DataFrame(leads)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,default=HERE/"results")
    args=p.parse_args()
    detail,population=[],[]
    for inputs in (None,HERE.parent/"joint-target"/"inputs"):
        for venue in SYMBOL:
            rows,episode=replay(venue,inputs)
            detail.extend(rows)
            population.extend(episode)
    ledger,universe=pd.DataFrame(detail),pd.DataFrame(population)
    for name in ("event","lead_min","exit_t"):
        ledger[name]=ledger[name].astype("Int64")
    summary,leads=summarize(ledger,universe)
    flags = [c for c in universe.columns if c not in ("venue","period","event","side")]
    diagnostic=universe.groupby(["period","venue"],sort=False)[flags].sum().reset_index()
    args.output.mkdir(parents=True,exist_ok=True)
    for n,x in (("calls",ledger),("events",universe),("summary",summary),("leads",leads),("diagnostic",diagnostic)):
        x.to_csv(args.output/f"{n}.csv",index=False,float_format="%.8f")
    print(summary.round(4).to_string(index=False))


if __name__=="__main__":
    main()
