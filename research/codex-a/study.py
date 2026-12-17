"""A01 historical comparison. No network, order APIs or in-place changes to the archives."""
import argparse
import gzip
from pathlib import Path
from modules import build, ev, D, DAYS, HERE
from combine import combine, RULES
import numpy as np
import pandas as pd


def divide(a, b):
    return np.divide(a, b, out=np.full(len(b), np.nan), where=b > 0)


def boot(alerts, events, weights):
    def sample(frame, values):
        day = frame.i.to_numpy() // D - DAYS[0]
        return weights @ np.bincount(day, weights=np.asarray(values, float), minlength=90)
    n = sample(alerts, np.ones(len(alerts)))
    hits = sample(alerts, alerts.hit)
    event_count = sample(events, np.ones(len(events)))
    return dict(recall=divide(sample(events, events.hit), event_count),
                unmatched=n-hits, unmatched_rate=divide(n-hits, n),
                direction=divide(sample(alerts, alerts.correct), n),
                net_bp=divide(sample(alerts, alerts.net_bp), n))


def metrics(a, e):
    # Time windows are by fold, with all event leads inside the same fold.
    count, n, h = len(a), len(e), int(a.hit.sum())
    assert h == e.hit.sum()
    return dict(alerts=count, events=n, hits=h, recall=h/n if n else np.nan,
                unmatched=count-h, unmatched_rate=(count-h)/count if count else np.nan,
                correct=int(a.correct.sum()), accuracy=a.correct.mean(),
                delayed_accuracy=a.delayed_correct.mean(), gross_bp=a.gross_bp.mean(),
                net_bp=a.net_bp.mean(), stress_bp=a.stress_bp.mean(),
                nonoverlap=int(a.nonoverlap.sum()),
                nonoverlap_bp=a.loc[a.nonoverlap, "net_bp"].mean())


def replay(venue, bars, events, frame, key, tables):
    signal = frame[key] if key in ("V15","V17") else frame["sent_"+key]
    picks = frame.loc[signal!=0, ["fold","i","V16"]].copy()
    picks["side"] = signal[signal!=0].to_numpy(dtype=int)
    a = ev.ledger(venue, bars, picks)
    a["stress_bp"] = ev.fills(bars, a.i.to_numpy(), a.side.to_numpy(), 5, 5, 5)[3]
    # Funding is excluded from both comparisons. Do not silently impute missing settlements.
    a = a.drop(columns=["funding_bp","net_funding_bp","crosses_funding"])
    e = ev.match(events, a, bars)
    e["fold"] = 275 + (e.i//D-275)//30*30
    e["ts_ms"] = (bars[e.i.to_numpy(),0]+300000).astype("int64")
    tags = dict(venue=venue, method=key)
    tables["alerts"].append(a.assign(**tags))
    tables["events"].append(e.assign(**tags))
    for side in (0,1,-1):
        picks = a if not side else a[a.side==side]
        subset = e if not side else e[e.side==side]
        tables["summary"].append(dict(**tags, side=side, **metrics(picks,subset)))
        for fold in DAYS:
            aa, ee = picks[picks.fold==fold], subset[subset.fold==fold]
            tables["periods"].append(dict(**tags,side=side,fold=fold,**metrics(aa,ee)))
    if venue=="bn":
        for label, val in (("agree",1),("neutral",0),("opposed",-1)):
            g = a[a.side*a.V16==val]
            tables["trend"].append(dict(**tags, trend=label, alerts=len(g),hits=int(g.hit.sum()),
                                        correct=int(g.correct.sum()),accuracy=g.correct.mean(),
                                        delayed_accuracy=g.delayed_correct.mean(),net_bp=g.net_bp.mean()))
    return a,e


def contrast(venue, trace, pairs, tables):
    baseline = pairs["P"][1]
    for name, (_,e) in pairs.items():
        np.testing.assert_array_equal(baseline.i, e.i)
        for side in (0,1,-1):
            idx = (e.side==side) if side else np.ones(len(e),bool)
            p, s = baseline.hit[idx], e.hit[idx]
            tables["overlap"].append(dict(venue=venue, method=name,side=side,both=(p&s).sum(),
                added=(s&~p).sum(), lost=(p&~s).sum(), neither=(~s&~p).sum()))
    weights = ev.bootstrap_weights(90)
    for side in (0,1,-1):
        estimates = {}
        for name in ("P","A"):
            a,e = pairs[name]
            if side:
                a,e = a[a.side==side], e[e.side==side]
            estimates[name] = boot(a,e,weights)
        for m in estimates["A"]:
            difference = estimates["A"][m] - estimates["P"][m]
            lo,hi = ev.bounds(difference)
            tables["paired"].append(dict(venue=venue,side=side,metric=m,valid=np.isfinite(difference).sum(),
                                        delta_low=lo,delta_high=hi))
    for key in RULES:
        raw = trace["raw_"+key]
        sent = trace["sent_"+key]
        conflicts = trace.conflict_EDF if key in ("A","P+EDF") else trace.conflict_B if key=="P+B" else None
        tables["issuance"].append(dict(venue=venue, method=key,
            conflict=int(conflicts.sum()) if conflicts is not None else 0,
            veto_without_conflict=int((trace.veto&~trace.conflict_EDF).sum()) if key=="A" else 0,
            merged_candidates=int((raw!=0).sum()),cooldown=int(((raw!=0)&(sent==0)).sum()),
            issued=int((sent!=0).sum()),same_P=int(((sent!=0)&(sent==trace.P)).sum()),
            extra=int(((sent!=0)&(trace.P==0)).sum()),removed_P=int(((sent==0)&(trace.P!=0)).sum())))
    for row in baseline.itertuples():
        if not row.hit:
            continue
        z = trace.loc[trace.i==row.alert_i].iloc[0]
        if z.sent_A:
            why="retained"
        elif z.conflict_EDF:
            why="conflict"
        elif z.veto:
            why="veto"
        else:
            why="cooldown"
        match = pairs["A"][1].loc[row.Index]
        tables["baseline_hits"].append(dict(venue=venue, event_i=row.i, side=row.side, p_alert_i=row.alert_i,
            decision=why, recovered=bool(match.hit), a_alert_i=match.alert_i))


def publish(tables, path):
    path.mkdir(parents=True, exist_ok=False)
    for key, rows in tables.items():
        df = pd.concat(rows,ignore_index=True) if isinstance(rows[0],pd.DataFrame) else pd.DataFrame(rows)
        data = df.to_csv(index=False, float_format="%.15g", lineterminator="\n").encode()
        if key=="decisions":
            with (path/"decisions.csv.gz").open("wb") as raw:
                with gzip.GzipFile(filename="",fileobj=raw,mode="wb",mtime=0) as fh:
                    fh.write(data)
        else:
            (path/(key+".csv")).write_bytes(data)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,required=True)
    opts = parser.parse_args()
    if opts.output.exists():
        parser.error("choose a new output directory")
    tables = {k:[] for k in ("summary","periods","folds","decisions","alerts","events",
                             "trend","overlap","paired","issuance","baseline_hits","gates")}
    for venue in ("bn","okx"):
        bars, events, inputs, folds = build(venue)
        trace = combine(inputs)
        tables["decisions"].append(trace)
        tables["folds"].extend(folds)
        pairs = {k:replay(venue,bars,events,trace,k,tables) for k in (*RULES,"V15","V17")}
        contrast(venue,trace,pairs,tables)
        sub = pd.DataFrame(tables["summary"])
        report = sub[(sub.venue==venue)&(sub.side==0)].set_index("method")
        print(venue,report[["alerts","hits","unmatched","accuracy","net_bp"]].round(4).to_string(),flush=True)
        a,p = report.loc["A"], report.loc["P"]
        tests = dict(more_hits=a.hits>p.hits, count_ok=a.unmatched<=p.unmatched,
                     rate_ok=a.unmatched_rate<=p.unmatched_rate, profitable=a.net_bp>0)
        for label,side in [("up",1),("down",-1)]:
            group = sub[(sub.venue==venue)&(sub.side==side)].set_index("method")
            tests[label+"_ok"] = group.loc["A","hits"]>=group.loc["P","hits"]
        tables["gates"].append(dict(venue=venue,**tests,passed=all(tests.values())))
    publish(tables, opts.output)


if __name__=="__main__":
    main()
