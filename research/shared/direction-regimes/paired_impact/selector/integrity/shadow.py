"""Separate sensitivity copy. No fitting, no ranking or changing any prior issuance or price."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from onset_clock.exposure import intersects
from onset_clock.audit_lock import rebuild
from onset_clock.audit_wave import denominator,PRIMARY,RECENT as LATEST
from premium.evidence import wave_clock,START as EXTERNAL
from ...base import START,M,T0,DAY,CUT,RECENT,END,inputs,save,dump,check,panel
from ...coverage import waves
from ...stagger.lock import derive,CLOCKS
from ...stagger.audit_lock import reconstruct,conditions
from ...independent import verify_files
from ..choose import HOME,PRIOR
from ..waves import match


def opportunities(p,s):
    df = derive(p,s)
    pts,ages = reconstruct(*conditions(p,s))
    for c in CLOCKS:
        i = pts[c]
        valid = START+i*M>=T0-120*DAY
        r = df[df.clock==c]
        check(np.array_equal(i[valid],r.i.to_numpy()) and
              np.array_equal(ages[c][valid],r.distance.to_numpy()),"independent triggers")
    cut = np.where(df.t<RECENT,RECENT,END)
    return df[(df.t>=T0)&(df.t+37*M<=cut)].assign(window=lambda z:panel(z.t))


def independent_wave(p):
    parts = []
    for name,span,span0,span1 in [("primary",PRIMARY,T0,RECENT),("recent",LATEST,RECENT,END)]:
        first = denominator(p,span)
        adjust = START-EXTERNAL
        other = wave_clock(p,span0-adjust,span1-adjust)
        other[["anchor","touch"]] += adjust
        pd.testing.assert_frame_equal(first,other,check_exact=True)
        parts.append(first.loc[first.touch>=CUT].assign(window=name))
    return pd.concat(parts,ignore_index=True)


def clocks(p,alt,s,roster,bad,changed,dest):
    f,g = opportunities(p,s),opportunities(alt,s)
    baseline = pd.read_csv(PRIOR/"locked/state.csv.gz")
    cols = ["t","clock","distance","window"]
    pd.testing.assert_frame_equal(baseline[cols],f[cols].reset_index(drop=True),check_exact=True)
    by_t = {}
    stats,exposures = [],[]
    for (w,c),z in f.groupby(["window","clock"]):
        later = g[(g.clock==c)&(g.window==w)]
        a,b = z.t.to_numpy(),later.t.to_numpy()
        common = np.intersect1d(a,b)
        affected = common[intersects(common,changed,-61,0)]
        ix = (affected-START)//M
        moved = np.zeros(0,int)
        different_f = np.zeros(0,int)
        if len(ix):
            feature = rebuild(p,s,ix)
            updated = rebuild(alt,s,ix)
            moved = affected[(np.abs(feature-updated)>1e-10).any(1)]
            different_f = affected[np.abs(feature[:,2]-updated[:,2])>1e-10]
        before = z.set_index("t").distance
        after = later.set_index("t").distance
        age_change = common[(before.loc[common]!=after.loc[common]).to_numpy()]
        obs = {"added":np.setdiff1d(b,a),"removed":np.setdiff1d(a,b),"age":age_change,
               "changed_inputs":moved,"changed_price_return":different_f}
        stats.append(dict(window=w,clock=c,reference=len(a),alternative=len(b),**{k:len(v) for k,v in obs.items()}))
        for label,values in obs.items():
            for t in values:
                by_t.setdefault((w,c,int(t)),set()).add(label)
        if w=="warm":
            continue
        r = roster[(roster.window==w)&(roster.clock==c)]
        for method in "MF":
            ts = r.loc[r["take_"+method],"t"].to_numpy()
            check(np.isin(ts,a).all(),"wrong trigger history")
            spans = dict(input_discrepancy=(-65,0),price_path=(0,36),fast_entry=(3,3),
                         slow_entry=(6,6),fast_end=(33,33),slow_end=(36,36))
            counts = {label:int(intersects(ts,bad,l,h).sum()) for label,(l,h) in spans.items()}
            exposures.append(dict(window=w,clock=c,selector=method,n=len(ts),**counts,
                 still_eligible=np.isin(ts,b).sum(),changed_inputs=np.isin(ts,moved).sum(),
                 changed_price_return=np.isin(ts,different_f).sum()))
    events = [(*k,",".join(sorted(v))) for k,v in sorted(by_t.items())]
    save(pd.DataFrame(stats),dest/"clock_counts.csv")
    save(pd.DataFrame(events,columns=["window","clock","t","what"]),dest/"clock_deltas.csv")
    save(pd.DataFrame(exposures),dest/"exposures.csv")


def reference(p,alt,roster,dest):
    a,b = independent_wave(p),independent_wave(alt)
    fields = ["anchor","side","touch","window"]
    pd.testing.assert_frame_equal(a[fields],waves()[fields],check_exact=True)
    diffs = a.merge(b,on=fields,how="outer",indicator=True)
    save(diffs[diffs._merge!="both"].sort_values("touch",ignore_index=True),dest/"wave_changes.csv")
    report = pd.read_csv(HOME/"waves/counts.csv")
    baseline = report[report.group=="all"].set_index(["window","clock","method","lag","edge"])
    rows = []
    for (w,c),r in roster.groupby(["window","clock"]):
        for m in ["FF","MM"]:
            used = r[r["take_"+m[0]]]
            for lag in [180,360]:
                for edge in [0,59]:
                    result = {}
                    for label,f in [("old",a),("copy",b)]:
                        frame = f[f.window==w]
                        t,d = match(frame.touch.to_numpy(),used.t.to_numpy(),used[m[1]].to_numpy(),lag,edge)
                        result.update({label+"_total":len(t),label+"_aligned":int((frame.side==d).sum()),
                                       label+"_opposite":int((frame.side==-d).sum()),label+"_absent":int((t<0).sum())})
                    check(all(result["old_"+key]==baseline.loc[(w,c,m,lag,edge),key]
                              for key in ("total","aligned","opposite","absent")),"old waves")
                    rows.append(dict(window=w,clock=c,method=m,lag=lag,edge=edge,**result))
    save(pd.DataFrame(rows),dest/"wave_counts.csv")


def run(folder,combined,dest):
    verify_files(HOME,"CHOICES")
    verify_files(HOME,"CHECKS")
    p,s = inputs(folder)
    alt = np.array(p,copy=True)
    z = pd.read_csv(combined/"discrepancies.csv").sort_values("at")
    stamp = z["at"].to_numpy()
    i = (stamp-START)//M
    raw = z.filter(regex="^raw_").to_numpy()
    recorded = z.filter(regex="^kline_").to_numpy()
    check(np.array_equal(p[i],recorded) and (np.diff(stamp)>0).all(),"minute values")
    take = (raw[:,6]>0)&(raw[:,:4]>0).all(1)&(raw[:,4]>0)
    alt[i[take]] = raw[take]
    roster = pd.read_csv(HOME/"locked/roster.csv")
    dest.mkdir(exist_ok=False,parents=True)
    clocks(p,alt,s,roster,stamp,stamp[take],dest)
    reference(p,alt,roster,dest)
    check(np.array_equal(p[i],recorded) and not np.shares_memory(p,alt),"immutable market")
    dump(dict(different=len(i),copy_only=int(take.sum()),skipped_empty=int((~take).sum()),
              rank_recomputed=False,model_refitted=False,original_values_intact=True),dest/"proof.json")


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
