"""Offline W08 preflight. Only archived Price scores enter the decision clock."""
import argparse
from collections import defaultdict
from pathlib import Path
import struct
import sys

import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import maximum_bipartite_matching

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/"notice-audit"))
from audit import START, N, STEP, checked, source, windows, audit

BAR_SECONDS = STEP//1000
DEADLINE = 90
SCENARIOS = (0, 15, 89, 90)
POLICIES = ("Price", "BySide", "Open")


def send(eligible, policy):
    last = {}
    sent = {}
    for i, side in eligible.items():
        key = side if policy == "BySide" else 0
        if policy == "Open" or i-last.get(key, -100) > 6:
            sent[i] = side
            last[key] = i
    return sent


def price_grid(scores, venue):
    frame = scores[(scores.k==venue) & scores.test].sort_values("i")
    assert frame.i.is_unique and frame.i.between(START,N-13).all()
    valid = set(frame.i)
    eligible = {}
    for r in frame.itertuples():
        assert 0<=r.PriceUp<=1 and 0<=r.PriceDn<=1 and 0<=r.PriceCut<=1
        if max(r.PriceUp,r.PriceDn)>=r.PriceCut and r.PriceUp!=r.PriceDn:
            eligible[r.i] = 1 if r.PriceUp>r.PriceDn else -1
    return valid, eligible


def rematch(events, sent):
    """First unused same-side reminder per event, chronologically."""
    rows, used = [], set()
    for end, side, first, candidates in events:
        i = next((j for j in candidates if sent.get(j)==side and j not in used),None)
        if i is not None:
            used.add(i)
        rows.append(dict(e=end, side=side, first=first, i=i,
                         lead_s=(first-i)*BAR_SECONDS if i is not None else np.nan))
    return pd.DataFrame(rows)


def ledger(bars, sent, matched):
    lead = matched.dropna(subset=["i"]).set_index("i").lead_s.to_dict()
    rows = []
    last = {}
    for i,s in sent.items():
        x,y = bars[i+2][1],bars[i+12][4]
        buy,sell = (x,y) if s>0 else (y,x)
        net = (sell*.9998*.9995-buy*1.0002*1.0005)/x*1e4
        rows.append(dict(i=i,t_ms=int(bars[i][0])+STEP,side=s,lead_s=lead.get(i,np.nan),
                         flip_30m=i-last.get(-s,-100)<=6, correct=s*(y-x)>0,net_bp=net))
        last[s] = i
    return pd.DataFrame(rows)


def summarize(venue, policy, a, e):
    for delay in SCENARIOS:
        for sign in (0,1,-1):
            part = a if sign==0 else a[a.side==sign]
            n_events = len(e) if sign==0 else (e.side==sign).sum()
            active = part if delay<DEADLINE else part.iloc[:0]
            seconds = active.lead_s-delay
            n, hits, early = len(active),seconds.notna().sum(),(seconds>=600).sum()
            daily = np.bincount((active.i-START)//288,minlength=90)
            yield dict(venue=venue,policy=policy,delay_s=delay,side=sign,
                sent=n,expired=len(part)-n,events=n_events,hits=hits,early=early,
                five_to_ten=((seconds>=300)&(seconds<600)).sum(),
                early_f1=2*early/(n+n_events),unmatched=n-hits,
                unmatched_rate=(n-hits)/n if n else np.nan,
                flips=active.flip_30m.sum(),daily_mean=daily.mean(),daily_peak=daily.max(),
                accuracy=active.correct.mean(),net_bp=active.net_bp.mean())


def ceiling(edges):
    """Ex post upper bound without repeating an alert or an event."""
    rows = [r for r,choices in enumerate(edges) for _ in choices]
    cols = [i-START for choices in edges for i in choices]
    graph = csr_matrix((np.ones(len(cols)), (rows,cols)), shape=(len(edges),N-START))
    pairing = maximum_bipartite_matching(graph,perm_type="column")
    assert len(pairing)==len(edges)
    return int((pairing>=0).sum())


def headroom(venue, events, valid, raw, sent, matches, delay):
    graphs = defaultdict(list)
    rows = []
    for (end, side, first, window), original in zip(events,matches.itertuples(),strict=True):
        slots = [i for i in window if (first-i)*BAR_SECONDS-delay>=600]
        ready = [i for i in slots if i in valid]
        above = [i for i in ready if i in raw]
        same = [i for i in above if raw[i]==side]
        actual = [i for i in above if i in sent]
        graphs["sent_any_side"].append(actual)
        graphs["eligible_original_side"].append(same)
        graphs["eligible_any_side"].append(above)
        graphs["all_ready_any_side"].append(ready)
        hit = original.lead_s-delay>=600
        if hit:
            reason = "early"
        elif not slots:
            reason = "no_window"
        elif not ready:
            reason = "missing"
        elif not above:
            reason = "below_or_tie"
        elif not same:
            reason = "opposite_only"
        elif not any(i in sent for i in same):
            reason = "cooldown"
        else:
            reason = "used"
        rows.append(dict(venue=venue,delay_s=delay,e=end,side=side,first=first,
                         eligible=len(above),same_side=len(same),reason=reason))
    counts = pd.Series([r["reason"] for r in rows]).value_counts()
    bounds = {label:ceiling(edges) for label,edges in graphs.items()}
    early = int(counts.get("early",0))
    assert early<=min(bounds.values()) and bounds["eligible_any_side"]<=bounds["all_ready_any_side"]
    record = dict(venue=venue,delay_s=delay,events=len(events),early=early,**bounds)
    for name in ("no_window","missing","below_or_tie","opposite_only","cooldown","used"):
        record[name] = counts.get(name,0)
    return rows,record


def paired(venue, reports, candidate="BySide"):
    rng = np.random.default_rng(190708)
    draws = ((rng.integers(90,size=(10000,13,1))+np.arange(7))%90).reshape(10000,-1)[:,:90]

    def sampled(ids):
        return np.bincount((ids-START)//288,minlength=90)[draws].sum(1)

    def scores(log):
        a,e = log
        events = e[e.lead_s>=615]
        n = sampled(a.i)+sampled(e.e)
        return 2*sampled(events.e)/np.where(n,n,np.nan)

    a,e = reports["Price"]
    x,y = reports[candidate]
    assert e.e.equals(y.e)
    diffs = scores((x,y))-scores((a,e))
    lo,hi = np.nanquantile(diffs,[.0125,.9875])
    old, new = e.lead_s>=615,y.lead_s>=615
    false_old,false_new = a.lead_s.isna(),x.lead_s.isna()
    criteria = dict(more_early=new.sum()>old.sum(),retain_hits=y.i.count()>=e.i.count(),
                    false_count=false_new.sum()<=false_old.sum(),
                    false_rate=false_new.mean()<=false_old.mean(),budget=len(x)<=1.05*len(a),
                    significant=lo>0 and np.isfinite(diffs).sum()>=9900)
    return dict(venue=venue,added=(~x.i.isin(a.i)).sum(),lost=(~a.i.isin(x.i)).sum(),
                gained_early=(new&~old).sum(),lost_early=(old&~new).sum(),
                delta_unmatched=false_new.sum()-false_old.sum(),
                delta=2*new.sum()/(len(x)+len(y))-2*old.sum()/(len(a)+len(e)),
                lo=lo,hi=hi,valid=np.isfinite(diffs).sum(),**criteria,
                alert_pass=all(criteria.values()),positive=x.net_bp.mean()>0)


def run(dest):
    if not __debug__:
        raise RuntimeError("Enable assertions")
    scores = pd.read_csv(checked("ref/scores.csv"),float_precision="round_trip")
    calls,refs = source("alerts"),source("events")
    table = defaultdict(list)
    for venue,file,width in (("bn","binance.bin",10),("okx","okx.bin",9)):
        bars = list(struct.iter_unpack(f"<{width}d",checked(file).read_bytes()))
        assert len(bars)==N and all(row[0]==1765843200000+i*STEP for i,row in enumerate(bars))
        events = list(windows(bars))
        valid,raw = price_grid(scores,venue)
        reports = {}
        for method in POLICIES:
            sent = send(raw,method)
            matched = rematch(events,sent)
            a = ledger(bars,sent,matched)
            if method=="Price":
                def select(seq):
                    return [r for r in seq if r["k"]==venue and r["method"]=="Price"]
                archived = select(calls)
                assert list(sent.items())==[(int(r["i"]),int(r["s"])) for r in archived]
                total,detail = audit(bars,events,archived,select(refs),dict(venue=venue,method=method))
                assert abs(total["net_bp"]-a.net_bp.mean())<1e-8
                assert matched.i.fillna(-1).tolist()==[r["hit"] if r["hit"] is not None else -1 for r in detail]
                for delay in (0,15,89):
                    rows,limits = headroom(venue,events,valid,raw,sent,matched,delay)
                    table["reasons"].extend(rows)
                    table["bounds"].append(limits)
            reports[method] = a,matched
            table["alerts"].append(a.assign(venue=venue,policy=method))
            table["events"].append(matched.assign(venue=venue,policy=method))
            table["summary"].extend(summarize(venue,method,a,matched))
        table["tests"].append(paired(venue,reports))
    dest.mkdir(exist_ok=False,parents=True)
    for label,rows in table.items():
        out = pd.concat(rows,ignore_index=True) if isinstance(rows[0],pd.DataFrame) else pd.DataFrame(rows)
        out.to_csv(dest/(label+".csv"),index=False)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    run(parser.parse_args().output)
