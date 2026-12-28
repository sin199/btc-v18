"""Independent latency replay, using sorted active seconds and a direct one-event fee calculation."""
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd
from .audit_market import lookup_table, times, ensure

HERE = Path(__file__).resolve().parent
OFFSETS = np.arange(60,391)


def quotes(cache):
    by_minute = {}
    for day,minutes in lookup_table(times()).items():
        with np.load(cache/(day+".npz"),allow_pickle=False) as z:
            units = z["x"][:,:2].copy().reshape(-1,60,2)
        by_minute.update(zip(sorted(minutes),units,strict=True))
    references = {}
    for t in times():
        path = np.concatenate([by_minute[t+k*60000] for k in range(37)])
        active = np.flatnonzero(path[:,0])
        each = []
        for offset in (OFFSETS,OFFSETS+1800):
            a,b = np.searchsorted(active,[offset,offset+10])
            seen = a<b
            frame = np.zeros((331,2),dtype=np.int64)
            frame[seen] = path[active[a[seen]]]
            each.append(frame.T)
        references[t] = np.vstack(each)
    return references


def money(data,sign,terms):
    start,x,stop,y = data.transpose(1,0,2)
    ok = (x!=0)&(y!=0)
    direction = sign[:,None]
    hit = np.sign(y-x)==direction
    pay = np.zeros_like(x,float)
    hourly = np.zeros_like(x,float)
    event = np.zeros_like(ok)
    cal = np.zeros_like(ok)
    tie = np.zeros_like(ok)
    # Match the few potential terms directly within each alert's union of elapsed intervals.
    boundary,when,fee = terms
    for i in range(len(x)):
        if not ok[i].any():
            continue
        first = start[i,ok[i]].min()
        last = stop[i,ok[i]].max()
        for j in np.flatnonzero((boundary>=first-1000)&(boundary<=last+1000)):
            charged = ok[i]&(start[i]<when[j])&(stop[i]>=when[j])
            alternate = ok[i]&(start[i]<boundary[j])&(stop[i]>=boundary[j])
            event[i] |= charged
            cal[i] |= alternate
            pay[i,charged] += fee[j]*sign[i]*100
            hourly[i,alternate] += fee[j]*sign[i]*100
            tie[i] |= ok[i]&((start[i]==when[j])|(stop[i]==when[j]))
    gross = direction*(y-x)
    scalar = 10000/np.where(ok,x,np.nan)
    after = (gross-pay-(x+y)*.0007)*scalar
    high = (gross-pay-(x+y)*.0015)*scalar
    return dict(right=hit&ok,flat=ok&(x==y),missing=~ok,priced=ok,
                funded=event,event_tied=tie,time_changed=event!=cal,positive=after>0,stress_positive=high>0,
                gross_bp=gross*scalar,funding_bp=pay*scalar,net_bp=after,stress_bp=high,
                boundary_net_bp=(gross-hourly-(x+y)*.0007)*scalar)


def verify(cache,results,timing,dest):
    sent = pd.read_csv(HERE/"locked/selected.csv")
    ref = quotes(cache)
    fees = pd.read_csv(HERE/"settlements.csv",float_precision="round_trip")
    terms = (fees.boundary.values,fees.event_ms.values,(fees.mark*fees.rate).values)
    clock = pd.read_csv(timing/"grid.csv.gz")
    report = pd.read_csv(timing/"summary.csv").set_index(["window","method","group"])
    log = pd.read_csv(timing/"stability.csv.gz").set_index(["method","t"])
    cross = pd.read_csv(timing/"switch.csv")
    main = pd.read_csv(results/"summary.csv")
    main = main[(main["mode"]=="first") & (main.used==1)]
    max_difference = 0.
    assessments = 0
    for (w,clock_id),cohort in sent.groupby(["window","clock"]):
        entries = np.stack([ref[t] for t in cohort.t])
        val = money(entries,cohort.direction.values,terms)
        assessments += val["right"].size
        for name,d in [("all",0),("long",1),("short",-1)]:
            choose = cohort.direction.values==d if d else np.ones(len(cohort),bool)
            pick = lambda frame:frame[(frame.window==w)&(frame.method==clock_id)&(frame.group==name)]
            g = pick(clock).sort_values("lag")
            ensure(len(g)==331 and (g.lag.values==OFFSETS).all() and g.n.eq(sum(choose)).all()
                   and (g.after_decision.values==OFFSETS-60).all(),(w,clock_id,name))
            for col,v in val.items():
                if col.endswith("_bp"):
                    avg = np.nansum(v[choose],axis=0)/val["priced"][choose].sum(axis=0)
                    err = np.nanmax(abs(avg-g[col].values))
                    max_difference = max(max_difference,float(err))
                    np.testing.assert_allclose(avg,g[col].values,atol=1e-8,rtol=0)
                else:
                    np.testing.assert_array_equal(v[choose].sum(axis=0),g[col].values,err_msg=col)
            verified = pick(main).sort_values("lag")
            fields = ["n",*val]
            np.testing.assert_allclose(g[g.lag.isin([180,210,270,360,390])][fields].values,
                                       verified[fields].values,atol=1e-8,rtol=0)
            pred = val["right"][choose]
            jitter = pred[:,120:301]
            n = jitter.sum(1)
            ends = jitter[:,0]&jitter[:,-1]
            row = report.loc[(w,clock_id,name)]
            actual = dict(n=len(n),right_immediate=pred[:,0].sum(),right_180=pred[:,120].sum(),
                          right_360=pred[:,300].sum(),right_390=pred[:,-1].sum(),
                          min_right=pred.sum(0).min(),max_right=pred.sum(0).max(),always=(n==181).sum(),
                          never=(n==0).sum(),mixed=((n>0)&(n<181)).sum(),both_endpoints=ends.sum(),
                          interior_error=(ends&(n!=181)).sum())
            ensure(all(row[k]==v for k,v in actual.items()),(w,clock_id,name,"ranges"))
            if name=="all":
                view = log.loc[clock_id].loc[cohort.t]
                np.testing.assert_array_equal(view.n_right.values,n)
                np.testing.assert_array_equal(view.interior_error.values,ends&(n<181))
                np.testing.assert_array_equal(view.both_endpoints.values,ends)
                np.testing.assert_array_equal(view.direction.values,cohort.direction.values)
                for col in ["missing","flat"]:
                    np.testing.assert_array_equal(view[col].values,val[col][:,120:301].sum(1))
                misses = [next((s for s,hit in enumerate(v,180) if not hit),-1) for v in jitter]
                np.testing.assert_array_equal(view.first_nonhit.values,misses)
                budget = 600 if w=="primary" else 120
                ensure(row.min_required==budget*.7 and row.can_retain_budget==(len(n)>=budget),
                       (clock_id,"budget"))
                if len(n)>=budget:
                    np.testing.assert_allclose(row.upper_if_drop,min(1,pred.sum(0).max()/budget))
            part = pick(cross)
            ensure(len(part)==8 and not part.duplicated(["from_lag","entry_lag","end_lag"]).any(),"switch")
            for line in part.itertuples():
                before = pred[:,line.from_lag-60]
                a = entries[choose,1,line.entry_lag-60]
                b = entries[choose,3,line.end_lag-1860]
                late = (np.sign(b-a)==cohort.direction.values[choose])&(a!=0)&(b!=0)
                ensure((line.right,line.lost,line.gained,line.n,line.unpriced)==
                       (sum(late),sum(before&~late),sum(~before&late),len(late),sum((a==0)|(b==0))),"clock legs")
    ensure(len(report)==24 and len(cross)==192 and len(clock)==24*331 and len(log)==len(sent),"tables")
    checks = dict(unique_alerts=len(sent),lag_count=331,alert_lag_pairs=assessments,summary_rows=len(clock),
                  switched_leg_rows=len(cross),max_mean_bp_error=max_difference,main_lags_verified=5)
    with dest.open("x") as f:
        json.dump(checks,f,sort_keys=True,indent=2)
        f.write("\n")
    print(checks)


if __name__=="__main__":
    verify(*map(Path,sys.argv[1:]))
