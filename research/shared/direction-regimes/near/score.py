"""Joint, same-list and separate-list analysis, with receipt-time funding and event costs."""
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd
from near.archive import HERE,check
from near.inputs import TEST,END,DAY,LAGS,csv
from near.predict import protect
from near.policies import contexts,groups
from spot.judgment import marks,totals,wave_responses
from spot.prints.effects import side_terms

SIDES=[('all',0),('long',1),('short',-1)]
MONTHS=['2026-%02d'%i for i in range(6,12)]


def bootstrap(t,outcomes,seed):
    """Pair UTC weeks, preserving the number of empty weeks and reselecting the best baseline."""
    week=7*DAY
    n=(END-TEST+week-1)//week
    check(pd.Timestamp(TEST,unit='ms').weekday()==0,'week origin')
    names=list(outcomes)
    bucket=(t-TEST)//week
    good=np.stack([np.bincount(bucket,weights=outcomes[k],minlength=n) for k in names],axis=1)
    all_n=np.bincount(bucket,minlength=n)
    check(all_n.sum()==len(t) and len(all_n)==n,'bootstrap denominator')
    rng=np.random.default_rng(seed)
    take=rng.multinomial(n,[1/n]*n,size=20000)
    total=take@all_n
    ok=total>0
    draws=(take[ok]@good)/total[ok,None]
    rates=good.sum(0)/len(t)
    main=names.index('N')
    results=[]
    for baseline in ['C','best']:
        pool=[names.index('C')] if baseline=='C' else [i for i in range(len(names)) if i!=main]
        leader=max(rates[pool])
        diff=draws[:,main]-draws[:,pool].max(axis=1)
        lo,hi=np.quantile(diff,[.00625,.99375])
        results.append(dict(baseline=baseline,leading='|'.join(names[i] for i in pool if rates[i]==leader),
                            n=len(t),delta=rates[main]-leader,low=lo,high=hi,
                            week_blocks=n,empty_weeks=(all_n==0).sum(),empty_draws=(~ok).sum()))
    return results


def judge(summary,intervals):
    pre=summary[(summary.scope=='primary')&(summary.reference=='any')&(summary.model=='N')]
    c=intervals[intervals.baseline=='C']
    verdict={}
    for clock in ('hour','offset'):
        rates=pre[pre.clock==clock]
        main=rates[(rates.side=='all')&(rates.lag==180)].iloc[0]
        diff=intervals[intervals.clock==clock]
        criteria=dict(count=bool(main.sent>=120),sides=bool((rates[rates.side!='all'].n>=40).all()),
                      rate=bool((rates.rate>=.70).all()),
                      primary_bounds=bool((diff[diff.lag==180].low>0).all()),
                      stress=bool((diff[diff.lag==360].delta>0).all()))
        if clock=='hour':
            criteria['transfer']=bool((c[c.clock=='quarter'].delta>0).all())
        verdict[clock]=dict(checks=criteria,passed=all(criteria.values()),rate=float(main.rate),
                            count=int(main.sent),per_month=float(main.sent/6))
    return verdict


def read_quotes(f,all_q):
    q={}
    for lag in LAGS:
        frame=all_q[all_q.lag==lag].set_index('t').loc[f.t].reset_index()
        check(frame.t.equals(f.t),'quote order')
        q[lag]=frame
    return q


def breakdown(clock,scope,spec,f,q,waves):
    selected,arms=spec
    t=f.t.to_numpy()
    check((np.diff(t[selected])>=3600000).all(),'cooldown')
    month=pd.to_datetime(t,unit='ms',utc=True).strftime('%Y-%m').to_numpy()
    summary,monthly,recall,detail,flip,intervals=[],[],[],[],[],[]
    outcomes={d:{} for d in LAGS}
    for arm,s in arms.items():
        refs={'any':{d:marks(s,q[d]) for d in LAGS},'side':{d:side_terms(q[d],s) for d in LAGS}}
        for lag in LAGS:
            data=refs['any'][lag]
            outcomes[lag][arm]=data['right'][selected]
            header=dict(clock=clock,scope=scope,model=arm,lag=lag)
            for ref,measured in refs.items():
                obs=measured[lag].copy()
                obs['dual']=measured[180]['right'] & measured[360]['right']
                if ref=='any':
                    obs['both_early']=measured[180]['early']&measured[360]['early']
                for name,direction in SIDES:
                    keep=selected & ((s==direction) if direction else True)
                    stats=totals(obs,keep)
                    sent=int(np.count_nonzero(keep & (s!=0)))
                    summary.append(dict(**header,reference=ref,side=name,**stats,sent=sent,
                                        on_sent=stats['right']/sent if sent else np.nan))
            for delay in (0,59):
                signal=wave_responses(t,s,selected,lag,waves,delay)
                market=waves.side.to_numpy()
                for kind,z in SIDES:
                    part=market*signal
                    if z:
                        part=part[market==z]
                    recall.append(dict(**header,event_shift=delay,market=kind,waves=len(part),
                                       aligned=(part>0).sum(),opposite=(part<0).sum(),miss=(part==0).sum()))
            for m in MONTHS:
                keep=selected & (month==m)
                monthly.append(dict(**header,month=m,n=int(keep.sum()),sent=int(np.count_nonzero(s[keep])),
                                    long=int((s[keep]>0).sum()),short=int((s[keep]<0).sum()),
                                    right=int(data['right'][keep].sum()),early=int(data['early'][keep].sum()),
                                    dual=int((refs['any'][180]['right']&refs['any'][360]['right'])[keep].sum())))
            if selected.any():
                detail.append(pd.DataFrame(dict(**header,t=t[selected],direction=s[selected],
                              entry_cents=q[lag].entry.to_numpy()[selected],
                              end_cents=q[lag].end.to_numpy()[selected],
                              right=data['right'][selected].astype(int),
                              early=data['early'][selected].astype(int),
                              net_bp=data['net_bp'][selected],
                              side_right=refs['side'][lag]['right'][selected].astype(int))))
    if scope=='primary':
        for lag in LAGS:
            targets=outcomes[lag]
            for base in arms:
                if base=='N':
                    continue
                b=arms[base][selected]
                n=arms['N'][selected]
                for key,z in SIDES:
                    switched=(b!=n)&((n==z) if z else True)
                    a=targets[base]
                    r=targets['N']
                    flip.append(dict(clock=clock,lag=lag,baseline=base,to_side=key,
                                     changed=switched.sum(),saved=(switched&r&~a).sum(),
                                     lost=(switched&~r&a).sum(),unresolved=(switched&~r&~a).sum()))
            seed=27122611 if clock=='offset' else 27122610
            for item in bootstrap(t[selected],targets,seed):
                intervals.append(dict(clock=clock,lag=lag,**item))
    return summary,monthly,recall,detail,flip,intervals


def run(out):
    protect('PREDICTIONS','PRICES')
    out.mkdir()
    quotes=pd.read_csv(HERE/'market/anchors.csv.gz',float_precision='round_trip')
    waves=pd.read_csv(HERE/'market/waves.csv')
    bins=[[] for _ in range(6)]
    for clock,f in contexts():
        q=read_quotes(f,quotes)
        for key,select,arms in groups(clock,f):
            block=breakdown(clock,key,(select,arms),f,q,waves)
            for dest,records in zip(bins,block,strict=True):
                dest.extend(records)
    totals_table,monthly,recall,ledger,flips,intervals=bins
    summary=pd.DataFrame(totals_table)
    bounds=pd.DataFrame(intervals)
    for name,frame in [('summary.csv',summary),('monthly.csv.gz',pd.DataFrame(monthly)),
                       ('recall.csv.gz',pd.DataFrame(recall)),('ledger.csv.gz',pd.concat(ledger,ignore_index=True)),
                       ('flips.csv',pd.DataFrame(flips)),('intervals.csv',bounds)]:
        csv(frame,out/name)
    verdict=judge(summary,bounds)
    (out/'verdict.json').write_text(json.dumps(verdict,indent=2,sort_keys=True)+'\n')
    print(verdict)


if __name__=='__main__':
    run(Path(sys.argv[1]))
