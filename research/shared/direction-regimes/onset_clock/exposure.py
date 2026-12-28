"""RG19 post-result measurement audit. No fitting, scoring, filtering or revision of a prior signal."""
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd
from premium.evidence import wave_clock, START as OTHER_EPOCH
from .audit_lock import inputs, rebuild
from .audit_wave import denominator, PRIMARY, RECENT
from .features import candidate, matrix, CLOCKS, COLUMNS
from .quotes import FIELDS
from .source import M, DAY, START, SPANS, ROOT, PARENT, check, load, save, dump
from .tape import check_files


def intersects(t, changes, left, right):
    """Both ends are inclusive. Verify search against explicit minute sets."""
    check((changes[1:]>changes[:-1]).all() and left<=right,"bad intersection inputs")
    test = changes.searchsorted(t+left*M)<changes.searchsorted(t+right*M,side="right")
    if right-left<100:
        possible = (changes[:,None]-M*np.arange(left,right+1)).ravel()
        np.testing.assert_array_equal(test,np.isin(t,possible))
    else:
        # Merge sorted timestamps via a linear scan in pandas, independently of searchsorted.
        check(np.all(np.diff(t)>0),"strict order")
        frame = pd.merge_asof(pd.DataFrame({"t":t+right*M}),pd.DataFrame({"x":changes}),
                              left_on="t",right_on="x",direction="backward")
        np.testing.assert_array_equal(test,frame.x.to_numpy()>=t+left*M)
    return test


def replacement(folder, p):
    meta = pd.read_csv(folder/"days.csv").set_index(["day","kind"]).sort_index()
    diff = pd.read_csv(folder/"changed.csv")
    check(len(meta)==114 and meta.index.is_unique and (meta.n_bars==1440).all(),"38 full days")
    pins = pd.read_csv(ROOT/"exposure-files.csv")
    pd.testing.assert_frame_equal(meta[["group","pair"]],
                                  pins.set_index(["day","kind"])[["group","pair"]].sort_index())
    totals = pd.read_csv(ROOT/"market/totals.csv")
    totals.index = pd.to_datetime(totals.utc,unit="ms",utc=True).dt.strftime("%Y-%m-%d")
    whole = meta.xs("trades",level="kind")
    check(set(totals.index[totals.difference.ne(0)])==set(whole.index[whole.group.eq("outlier")]),
          "coverage of all daily count differences")
    np.testing.assert_array_equal(whole.records,totals.loc[whole.index,"raw"])
    np.testing.assert_array_equal(meta.xs("1m",level="kind").records,totals.loc[whole.index,"minutes"])
    check(not meta.xs("1m",level="kind").mismatch.any(),"monthly vs daily bars")
    delta = diff.assign(n=diff.raw_trades-diff.kline_trades).groupby("day").n
    np.testing.assert_array_equal(delta.sum().reindex(whole.index,fill_value=0),whole.count_difference)
    np.testing.assert_array_equal(delta.size().reindex(whole.index,fill_value=0),whole.mismatch)
    old = pd.read_csv(PARENT/"spot/mismatch/daily/days.csv").set_index(["day","kind"])
    common = meta.index.intersection(old.index)
    check(len(common)>0 and len(common)%3==0,"RG08 intersection")
    for a,b in [("mismatch","mismatches"),("ohlc","ohlc"),("volume","qty"),
                ("buy","taker"),("records","records")]:
        np.testing.assert_array_equal(meta.loc[common,a],old.loc[common,b])
    bad = diff["at"].to_numpy()
    check((np.diff(bad)>0).all() and (bad%M==0).all(),"minute stamps")
    check((pd.to_datetime(diff["at"],utc=True,unit="ms").dt.strftime("%Y-%m-%d")==diff.day).all(),
          "date alignment")
    j = (bad-START)//M
    av = diff[["raw_"+k for k in FIELDS]].to_numpy()
    base = diff[["kline_"+k for k in FIELDS]].to_numpy()
    np.testing.assert_array_equal(base,p[j])
    check((av!=base).any(1).all(),"all listed changes")
    good = av[:,6]>0
    check((av[~good]==0).all() and (base[~good,4:]==0).all(),"zero-volume convention")
    check((av[good,:5]>0).all() and (av[good,5]>=0).all() and
          (av[good,5]<=av[good,4]).all(),"reconstruction complete")
    changed = bad[good]
    flags = (av!=base)[good]
    by_field = {k:int(flags[:,i].sum()) for i,k in enumerate(FIELDS)}
    # All local price windows were checked independently. Their joint discrepancy set must agree.
    q = pd.read_csv(ROOT/"market/quality.csv.gz")
    t = q.t.to_numpy()
    covered = np.unique(t[:,None]+np.arange(37)*M)
    local = pd.read_csv(ROOT/"market/mismatches.csv")
    pd.testing.assert_frame_equal(diff.loc[diff["at"].isin(covered),local.columns].reset_index(drop=True),local)
    np.testing.assert_array_equal(np.isin(t[:,None]+np.arange(37)*M,bad).sum(1),q.mismatches)
    details = dict(days=len(meta)//3,old_days_checked=len(common)//3,unique_minutes=1440*len(meta)//3,
                   quotes_covered=len(covered),raw_bar_disagreements=len(diff),substitutions=int(good.sum()),
                   both_empty=int((~good).sum()),only_raw_traded=int((base[good,6]==0).sum()),
                   price_differences_on_active_raw=int(flags[:,:4].any(1).sum()),changed_fields=by_field)
    alt = np.array(p,copy=True)
    alt[j[good]] = av[good]
    return alt,bad,changed,details


def eligibility(p,s):
    got,stats = candidate(p,s)
    i,k,audit = inputs(p,s)
    check(audit==stats,"independent clock summary")
    np.testing.assert_array_equal(got.i,i)
    np.testing.assert_array_equal(got.t,START+i*M)
    np.testing.assert_array_equal(got[list(CLOCKS)],k)
    return got,stats


def changed_features(base,alt,p,other,s,changed,dest):
    ix = np.intersect1d(base.i,alt.i,assume_unique=True)
    ix = ix[intersects(START+ix*M,changed,-61,0)]
    if not len(ix):
        fields = np.zeros((0,len(COLUMNS)),bool)
    else:
        x,y = [rebuild(z,s,ix) for z in (p,other)]
        fields = x!=y
        # Compute the same features via cumulative amounts and trailing windows.
        a,b = [matrix(z,s,ix) for z in (p,other)]
        np.testing.assert_allclose(x,a,rtol=1e-12,atol=1e-12)
        np.testing.assert_allclose(y,b,rtol=1e-12,atol=1e-12)
        np.testing.assert_array_equal(fields,a!=b)
    data = pd.DataFrame(fields.astype(int),columns=COLUMNS)
    data.insert(0,"t",START+ix*M)
    save(data,dest/"features.csv")
    return data.t.to_numpy()[fields.any(1)]


def compare_sets(a,b):
    return dict(original=len(a),alternative=len(b),lost=len(np.setdiff1d(a,b)),added=len(np.setdiff1d(b,a)))


def test_sets(base,alt,bad,changed,features,dest):
    states = pd.read_csv(ROOT/"locked/states.csv.gz")
    sends = pd.read_csv(ROOT/"locked/selected.csv")
    rows,detail,history = [],[],[]
    def records(window,k,reason,t,other,indirect):
        prev = intersects(t,bad,-61,0)
        measure = intersects(t,changed,-61,0)
        target = intersects(t,bad,0,36)
        event = np.isin(t,changed)
        row = dict(window=window,clock=k,stage=reason,n=len(t),input_window=prev.sum(),
                   active_change=measure.sum(),trigger=event.sum(),quote_window=target.sum())
        if k!="H":
            lost = ~np.isin(t,other)
            # Count differences on the common eligible set separately from newly excluded rows.
            change = ~lost & np.isin(t,features)
            # A score may enter future comparisons for 120 days; direction/rank effects are unknown.
            prior = intersects(t,indirect,-120*1440,-1) if len(indirect) else np.zeros(len(t),bool)
            row.update(eligibility_lost=lost.sum(),feature_changed=change.sum(),
                       prior_pool_exposure=prior.sum())
            check(not ((lost|change)&~measure).any(),"unexpected direct effect")
        rows.append(row)

    for window,(lo,hi) in SPANS.items():
        for k in CLOCKS:
            def filt(frame):
                return frame.loc[frame[k] & frame.t.ge(lo) & (frame.t+37*M<=hi),"t"].to_numpy()
            a,b = filt(base),filt(alt)
            f = states[(states.window==window)&(states.clock==k)].sort_values("t")
            np.testing.assert_array_equal(f.t,a)
            detail.append(dict(window=window,clock=k,**compare_sets(a,b)))
            # Changes in historical rank inputs may be outside this particular reporting interval.
            all_a,all_b = [v.loc[v[k],"t"].to_numpy() for v in (base,alt)]
            indirect = np.union1d(np.setxor1d(all_a,all_b),np.intersect1d(features,all_a))
            # Use a direct lookback here. Materializing an expanded 120-day set is unnecessary.
            records(window,k,"all",a,b,indirect)
            for reason,g in f.groupby("reason"):
                t = g.t.to_numpy()
                if reason=="send":
                    np.testing.assert_array_equal(t,np.sort(sends.loc[
                        (sends.clock==k)&(sends.window==window),"t"]))
                records(window,k,reason,t,b,indirect)
            for t in np.setxor1d(a,b):
                history.append(dict(window=window,clock=k,t=t,change="lost" if t in a else "added"))
        control = sends.loc[(sends.window==window)&(sends.clock=="H"),"t"].to_numpy()
        records(window,"H","send",control,None,None)
    summary = pd.DataFrame(rows)
    check(summary.loc[summary.stage.eq("send"),"n"].sum()==len(sends),"all issued")
    check(summary.loc[summary.stage.eq("all"),"n"].sum()==len(states),"all candidates")
    save(summary,dest/"overlap.csv")
    save(pd.DataFrame(detail),dest/"eligibility.csv")
    save(pd.DataFrame(history,columns=["window","clock","t","change"]),dest/"clock_deltas.csv")


def training(p,other,base,alt,bad,changed,features,dest):
    rows = []
    for r in pd.read_csv(ROOT/"locked/training.csv").itertuples():
        def complete(frame,source):
            i = frame.loc[(frame.t>=r.lo)&(frame.t+37*M<=r.cutoff),"i"].to_numpy()
            return i[(source[i[:,None]+np.arange(37),4]>0).all(1)]
        a,b = complete(base,p),complete(alt,other)
        check(len(a)==r.n and START+a[0]*M==r.first and START+a[-1]*M==r.last, "training boundaries")
        def target(source,idx):
            vote = sum(np.sign(source[idx+delay+30,0]-source[idx+delay,0]) for delay in (3,6))
            return np.where(abs(vote)==2,vote//2,0)
        label = target(p,a)
        check((label==1).sum()==r.long and (label==-1).sum()==r.short,"training labels")
        common = np.intersect1d(a,b)
        changes = target(p,common)!=target(other,common)
        t = START+a*M
        rows.append(dict(block=r.block,**compare_sets(a,b),input_window=intersects(t,bad,-61,0).sum(),
                         active_change=intersects(t,changed,-61,0).sum(),
                         label_window=intersects(t,bad,0,36).sum(),
                         feature_changes_common=np.isin(START+common*M,features).sum(),
                         label_changes_common=changes.sum()))
    save(pd.DataFrame(rows),dest/"training.csv")


def reference(p,other,dest):
    source = pd.read_csv(PARENT/"premium/market/waves.csv.gz")
    rows,events = [],[]
    for window,(lo,hi) in SPANS.items():
        def paired(data):
            result = denominator(data,PRIMARY if window=="primary" else RECENT)
            # The other implementation indexes its input from July, this array begins in December.
            delta = START-OTHER_EPOCH
            second = wave_clock(data,lo-delta,hi-delta)
            second[["anchor","touch"]] += delta
            pd.testing.assert_frame_equal(result,second,check_exact=True)
            return result
        a,b = paired(p),paired(other)
        pd.testing.assert_frame_equal(a,source.loc[source.window.eq(window),a.columns].reset_index(drop=True))
        for name,sign in [("all",0),("long",1),("short",-1)]:
            def subset(f):
                return f if sign==0 else f[f.side==sign]
            pre,post = subset(a),subset(b)
            before,after = [set(f.itertuples(index=False,name=None)) for f in (pre,post)]
            old,new = [{(s,t) for _,s,t in q} for q in (before,after)]
            rows.append(dict(window=window,side=name,original=len(before),alternative=len(after),
                             lost_full=len(before-after),added_full=len(after-before),
                             lost_side_touch=len(old-new),added_side_touch=len(new-old)))
            if not sign:
                for anchor,side,touch in sorted(before^after):
                    events.append([window,anchor,side,touch,"lost" if (anchor,side,touch) in before else "added"])
    save(pd.DataFrame(rows),dest/"waves.csv")
    save(pd.DataFrame(events,columns=["window","anchor","side","touch","change"]),dest/"wave_deltas.csv")


def run(folder,reconstructed,dest):
    check_files("DESIGN","LOCK","MEASURE","MARKET","RESULTS")
    p,s = load(folder,"perp.npy"),load(folder,"spot.npy")
    alt,bad,changed,info = replacement(reconstructed,p)
    a,stats = eligibility(p,s)
    check(stats==json.loads((ROOT/"locked/models.json").read_text())["candidate"],"original opportunities")
    b,alt_stats = eligibility(alt,s)
    dest.mkdir(parents=True,exist_ok=False)
    features = changed_features(a,b,p,alt,s,changed,dest)
    info.update(original=stats,alternative=alt_stats,common_changed_inputs=len(features))
    test_sets(a,b,bad,changed,features,dest)
    training(p,alt,a,b,bad,changed,features,dest)
    reference(p,alt,dest)
    dump(info,dest/"audit.json")
    print(info)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
