"""Compare event weighting and taker features using paired trading rules."""
import argparse
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from flow_features import add
from pressure import archive_buy, recent_buy

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"early-event"))
from study import load_head, load_market, load, trade_result, targets, events, select, scores, probability, digest, SYMBOL, H
from core import STEP


def model_scores(bars, buy, start, venue):
    folder = HERE/"frozen"
    checks = json.loads((folder/"lock.json").read_text())
    if any(digest(folder/f)!=h for f,h in checks.items()):
        raise ValueError("Frozen model checksum failed")
    x = add(bars.iloc[:-H],buy.iloc[:-H]).iloc[start:]
    valid = np.isfinite(x).all(axis=1).to_numpy()
    original, prior = load(venue), load_head(venue)
    data, cuts = {}, {}
    data["V23"],_,_ = scores(original,x[original["features"]].to_numpy())
    cuts["V23"] = original["cuts"]
    data["early_event"] = probability(prior["direction_head"],x[prior["features"]].to_numpy())[:,[2,0]]
    cuts["early_event"] = prior["cuts"]
    for name in ("weighted","weighted_flow"):
        model = json.loads((folder/f"{venue}-{name}.json").read_text())
        if model["venue"]!=venue or model["direction_head"]["classes"]!=[-1,0,1]:
            raise ValueError("Wrong venue or label order")
        chosen = valid if name=="weighted_flow" else np.ones(len(x),bool)
        matrix = x.loc[chosen,model["features"]].to_numpy()
        result = np.zeros((len(x),2))
        if len(matrix):
            assert np.isfinite(matrix).all()
            result[chosen] = probability(model["direction_head"],matrix)[:,[2,0]]
        data[name],cuts[name] = result,model["cuts"]
    return x.index.to_numpy(),valid,data,cuts


def staggered_quota(raw, times):
    """Release one daily alert slot at each eight-hour boundary, causally."""
    sent = np.zeros(len(times),dtype=int)
    day,used,last = -1,0,-6
    for i in np.flatnonzero(raw):
        current, intra = divmod(int(times[i])-STEP,86400000)
        if current!=day:
            day,used=current,0
        cap = 1+intra//28800000
        if used<cap and i-last>=6:
            sent[i] = raw[i]
            used,last = used+1,i
    return sent


def calendars(times, inverse, scores_by_name, cuts, support, names, paced=False):
    sides,raw = {},{}
    for name in names:
        values = np.where(support[:,None],scores_by_name[name],0.)
        sent,_ = select(values,cuts[name],times)
        ratio = values/np.asarray(cuts[name])
        raw[name] = np.where(ratio.max(axis=1)>=1,np.sign(ratio[:,0]-ratio[:,1]),0)
        if paced:
            sent = staggered_quota(raw[name],times)
        sides[name] = sent
        if name.startswith("weighted"):
            sides["reverse_"+name] = np.where(sent!=0,np.where(inverse==0,sent,inverse),0)
    return sides,raw


def one_market(venue, new_data, flow_folder):
    period = "recent" if new_data else "archive"
    bars,funds,start = load_market(venue,new_data)
    buy = recent_buy(bars,venue,flow_folder) if new_data else archive_buy(bars,venue)
    idx, flow, ranking, cuts = model_scores(bars,buy,start,venue)
    times = bars.t.iloc[idx].to_numpy()
    inverse = -np.sign((bars.close-bars.close.shift(12)).iloc[idx].to_numpy()).astype(int)
    y = targets(bars)
    relative = y["next"][idx]-idx
    next_event = y["next"][idx]
    window = (relative>=3)&(relative<=9)&(events(bars)[idx]==0)
    viable = y["classes"][idx]!=0
    summary,detail = [],[]
    for scope in ("full","flow_common","paced"):
        support = flow if scope=="flow_common" else np.ones(len(idx),bool)
        names = ["V23","early_event","weighted"]
        if scope=="flow_common":
            names.append("weighted_flow")
        elif scope=="paced":
            names = ["weighted"]
        sides,raw = calendars(times,inverse,ranking,cuts,support,names,paced=scope=="paced")
        for name,calls in sides.items():
            rows=[]
            for j in np.flatnonzero(calls):
                i,s = int(idx[j]),int(calls[j])
                t = int(times[j])
                event = int(bars.t.iat[next_event[j]]) if window[j] else None
                x = y["path"][s]
                rows.append(dict(venue=venue,period=period,scope=scope,model=name,t=t,side=s,
                                 event=event,lead_min=5*relative[j] if event else None,
                                 hit=int(y["classes"][i])==s,fill=bool(x["valid"][i]),target=bool(x["win"][i]),
                                 why=str(x["why"][i]),**trade_result(bars,x,i,t,s,funds)))
            f = pd.DataFrame(rows,columns=["venue","period","scope","model","t","side","event","lead_min",
                                           "hit","fill","target","why","gross_bp","funding_bp","net_bp","stress_bp",
                                           "exit_t","exit_price","exit_reason"])
            good = f.loc[f.hit.astype(bool)].sort_values("t").drop_duplicates("event",keep="first")
            crossed = set(next_event[viable & (raw[name]!=0)]) if name in raw else None
            summary.append(dict(venue=venue,period=period,scope=scope,model=name,opportunities=len(idx),
                                supported=int(support.sum()),flow_valid=int(flow.sum()),flow_rate=flow.mean(),
                                events=len(set(next_event[window & support])),viable_events=len(set(next_event[viable & support])),
                                viable_crossed=len(crossed) if crossed is not None else None,
                                viable_sent=len(set(next_event[viable & (calls!=0)])),alerts=len(f),
                                filled=int(f.fill.sum()),target=int(f.target.sum()),caught=len(good),
                                median_lead=good.lead_min.median(),net_bp=f.net_bp.mean(),stress_bp=f.stress_bp.mean()))
            detail.extend(rows)
    return summary,detail


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=HERE/"results")
    parser.add_argument("--flow",type=Path,default=HERE/"flow-inputs")
    args = parser.parse_args()
    rows,details = [],[]
    for source in (None,HERE.parent/"joint-target"/"inputs"):
        for venue in SYMBOL:
            summary,detail = one_market(venue,source,args.flow)
            rows.extend(summary)
            details.extend(detail)
    totals,ledger = pd.DataFrame(rows),pd.DataFrame(details)
    for k in ("exit_t","event","lead_min"):
        ledger[k] = ledger[k].astype("Int64")
    for _,g in ledger.groupby(["period","venue","scope"]):
        for name in ("weighted","weighted_flow"):
            np.testing.assert_array_equal(g[g.model==name].t,g[g.model=="reverse_"+name].t)
    args.output.mkdir(exist_ok=True,parents=True)
    totals.to_csv(args.output/"summary.csv",index=False,float_format="%.8f")
    ledger.to_csv(args.output/"calls.csv",index=False,float_format="%.8f")
    print(totals.round(4).to_string(index=False))


if __name__=="__main__":
    main()
