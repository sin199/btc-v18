"""Audit all RG04 outcomes from independently decoded daily seconds and original monthly ZIPs."""
from bisect import bisect_left
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from tape.rebuild import original, seconds, market, quote, verify_fit, TEST0, STEP, ROOT

DELAY=(120,150,300,330)
CONTROLS=('C','G','follow','fade','up','down')


def touch(x,ref):
    up=(ref*1002+999)//1000
    down=(ref*998)//1000
    above=np.where((x[:,2]>=up)&(x[:,7]>0))[0]
    below=np.where((x[:,3]<=down)&(x[:,7]>0))[0]
    u=int(above[0]) if len(above) else len(x)
    d=int(below[0]) if len(below) else len(x)
    return (-1,0) if u==d==len(x) else (min(u,d),int(d>u)-int(u>d))


def check_window(x,t,d,prior,money):
    a,p=quote(x,d)
    b,q=quote(x,d+1800)
    ok=int(min(p,q)>0)
    complete=int(ok and min(x[:d+1800,0])>=0)
    first=touch(x[:d],prior[t-60000])[0]
    at,side=touch(x[d:d+1800],p) if complete else (-1,0)
    event=((t+d*1000)//STEP+1)*STEP
    n=int(event<=t+(d+1800)*1000)
    bp=money[event]*1e6/p if n and p else (0. if p else np.nan)
    return dict(t=t,lag=d,entry=p,end=q,entry_ms=a,end_ms=b,wait_ms=a-t-d*1000 if p else -1,
            exit_wait_ms=b-t-(d+1800)*1000 if q else -1,valid=ok,full=complete,
            pre_sec=first,hit_sec=at,side=side,events=n,carry_bp=bp)


def equal(frame,calc,idx):
    assert len(frame)==len(calc)
    left=frame.set_index(idx).sort_index()
    right=calc.set_index(idx).sort_index()
    assert left.index.equals(right.index) and left.index.is_unique
    assert set(left.columns)==set(right.columns)
    for col in left.columns:
        np.testing.assert_allclose(left[col].to_numpy(float),right[col].to_numpy(float),
                                   rtol=2e-10,atol=1e-9,err_msg=col)


def inspect_prices(folder,index,tapes,prior,op,money):
    rows=[]
    mismatches=[]
    counts=[]
    waits=[]
    for d in DELAY:
        data=[check_window(tapes[t],int(t),d,prior,money) for t in index]
        rows.extend(data)
        for ref in ('entry','end'):
            wait='wait_ms' if ref=='entry' else 'exit_wait_ms'
            times=sorted(r[wait] for r in data if r[wait]>=0)
            waits.append(dict(lag=d,ref=wait,n=len(data),available=len(times),
                        median_ms=np.median(times),p95_ms=np.percentile(times,95),
                        max_ms=max(times),under1s=sum(v<1000 for v in times)))
            if d not in (120,300):
                continue
            invalid,maxabs,n=0,0,0
            for rec in data:
                t=rec['t']
                old=op.get(t+d*1000+(1800000 if ref=='end' else 0),0)
                new=rec[ref]
                if not new or not old:
                    invalid+=1
                else:
                    maxabs=max(maxabs,abs(old-new))
                if not new or old!=new:
                    mismatches.append(dict(t=t,lag=d,phase=ref,minute=old,first=new))
                    n+=1
            counts.append(dict(lag=d,phase=ref,n=len(index),changed=n,incomplete=invalid,
                               max_abs_cents=maxabs))
    q=pd.DataFrame(rows)
    equal(pd.read_csv(folder/'quotes.csv.gz'),q,['t','lag'])
    equal(pd.read_csv(folder/'waits.csv'),pd.DataFrame(waits),['lag','ref'])
    equal(pd.read_csv(folder/'minute_check.csv'),pd.DataFrame(counts),['lag','phase'])
    actual=pd.read_csv(folder/'minute_gaps.csv')
    if mismatches:
        equal(actual,pd.DataFrame(mismatches),['t','lag','phase'])
    else:
        assert actual.empty
    return q.set_index(['t','lag']).to_dict('index'),len(mismatches)


def check_changes(folder,o,op,signal):
    rows=[]
    for t,raw in signal[signal.screen==1].iterrows():
        s=int(raw.direction)
        one=dict(t=t,s=s)
        for d in (120,300):
            a,b=op.get(t+d*1000,0),op.get(t+(d+1800)*1000,0)
            first=o[t,d]
            moved=o[t,d+30]
            for w,p,q in [('original',a,b),('same_time',first['entry'],first['end']),
                        ('later_start',moved['entry'],b),('both_later',moved['entry'],moved['end'])]:
                one[f'{w}_{d}']=int(min(p,q)>0 and (q-p)*s>0)
        rows.append(one)
    flags=pd.DataFrame(rows)
    equal(pd.read_csv(folder/'screen.csv'),flags,['t'])
    x=pd.read_csv(folder/'transitions.csv')
    assert len(x)==30 and x.set_index(['lag','side','before','after']).index.is_unique
    for r in x.itertuples():
        base=flags if r.side=='all' else flags[flags.s==(1 if r.side=='long' else -1)]
        first=base[r.before+'_'+str(r.lag)]
        last=base[r.after+'_'+str(r.lag)]
        diff=last-first
        assert (r.old,r.new,r.n,r.lost,r.gained)==(first.sum(),last.sum(),len(base),(diff<0).sum(),(diff>0).sum())
        assert (r.both,r.neither)==((first*last).sum(),((first+last)==0).sum())
        assert abs(diff.mean()-r.delta)<1e-10
    return len(x)


def check_call(x,sign):
    a,b=x['entry'],x['end']
    right=int(x['valid'] and sign*(b-a)>0)
    cost=bool(sign and x['valid'] and np.isfinite(x['carry_bp']))
    raw=sign*(b-a)*1e4/a if cost else np.nan
    paid=sign*x['carry_bp'] if cost else np.nan
    charge=(a+b)/a if cost else np.nan
    net=raw-paid-7*charge
    if not sign or not x['full']:
        flag='unknown'
    elif x['pre_sec']!=-1:
        flag='pre'
    elif x['hit_sec']==-1:
        flag='untouched'
    elif x['hit_sec']<300:
        flag='too_fast'
    elif not x['side']:
        flag='ambiguous'
    elif x['side']!=sign:
        flag='opposite'
    elif not right:
        flag='lost'
    else:
        flag='early'
    out=dict(right=right,unscored=int(sign==0),missing=1-x['valid'],flat=int(a==b and b>0),
             priced=int(cost),positive=int(net>0),gross_bp=raw,funding_bp=paid,net_bp=net,
             stress_bp=raw-paid-15*charge)
    for lab in ('unknown','pre','untouched','too_fast','ambiguous','opposite','early','lost'):
        out[lab]=int(flag==lab)
    return out


def check_methods(folder,signals,decisions,obs):
    all_checks=[]
    rec=[]
    times=pd.read_csv(ROOT/'observed/primary_waves.csv.gz')
    for sample in ('screen36','test24'):
        if sample=='screen36':
            data=signals.loc[signals.screen==1,['direction']].rename(columns={'direction':'D'})
            waves=times
            delays=DELAY
        else:
            data=np.sign(decisions[['F',*CONTROLS]])
            waves=times[times.touch>=TEST0]
            delays=(150,330)
        for k in data:
            item=data[k].astype(int)
            for t,s in item.items():
                e={d:check_call(obs[t,d],s) for d in delays}
                for d in delays:
                    all_checks.append(dict(t=t,sample=sample,key=k,lag=d,sign=s,
                        both_late=e[150]['right']*e[330]['right'],
                        early_both_late=e[150]['early']*e[330]['early'],**e[d]))
            available=item[item!=0]
            ranks=list(available.index)
            for d in delays:
                for shift in (0,59):
                    out=[]
                    for hit in waves.touch:
                        j=bisect_left(ranks,hit+(shift-d-1800)*1000)
                        out.append(int(available.at[ranks[j]]) if j<len(ranks) and
                                   ranks[j]<=hit+(shift-d-300)*1000 else 0)
                    match=np.array(out)*waves.side.values
                    for label,side in [('all',0),('long',1),('short',-1)]:
                        y=match[waves.side.values==side] if side else match
                        rec.append(dict(sample=sample,key=k,lag=d,shift=shift,market=label,
                                  n=len(y),aligned=(y==1).sum(),opposite=(y==-1).sum(),miss=(y==0).sum()))
    equal(pd.read_csv(folder/'recall.csv'),pd.DataFrame(rec),['sample','key','lag','shift','market'])
    x=pd.DataFrame(all_checks)
    cols=['t','sample','key','lag','sign','right','early','net_bp']
    equal(pd.read_csv(folder/'ledger.csv.gz'),x[cols],['t','sample','key','lag'])
    return x,len(rec)


def check_tables(folder,x):
    group=['sample','key','lag']
    x=x.copy()
    counts=[k for k in x.columns if k not in group+['t','sign']]
    agg={k:'mean' if k.endswith('_bp') else 'sum' for k in counts}
    def group_stats(data,group_cols):
        models=data.groupby(group_cols)
        y=models.agg(agg)
        y['n']=models.size()
        y['rate']=models.right.mean()
        return y.reset_index()
    all_sides=x.assign(side='all')
    parts=x.loc[x.sign!=0].copy()
    parts['side']=np.where(parts.sign==1,'long','short')
    report=group_stats(pd.concat([all_sides,parts]),group+['side'])
    expected=pd.read_csv(folder/'summary.csv')
    def complete(frame,dimension):
        # Keep zero rows for empty months and permanently one-sided controls too.
        idx=group+[dimension]
        out=frame.set_index(idx)
        targets=[]
        for sample,key,lag in out.index.droplevel(-1).unique():
            if dimension=='side':
                categories=['all','long','short']
            else:
                start='2024-12' if sample=='test24' else '2023-12'
                categories=pd.period_range(start,'2026-11',freq='M').astype(str)
            targets.extend((sample,key,lag,c) for c in categories)
        out=out.reindex(pd.MultiIndex.from_tuples(targets,names=idx))
        for k in out.columns:
            if k!='rate' and not k.endswith('_bp'):
                out[k]=out[k].fillna(0)
        return out.reset_index()
    report=complete(report,'side')
    equal(expected,report,group+['side'])
    x['month']=pd.to_datetime(x.t,unit='ms',utc=True).dt.strftime('%Y-%m')
    x['long']=x.sign.eq(1)
    x['short']=x.sign.eq(-1)
    agg.update(long='sum',short='sum')
    monthly=complete(group_stats(x,group+['month']),'month')
    equal(pd.read_csv(folder/'monthly.csv'),monthly,group+['month'])
    matches=[]
    for d in (150,330):
        test=x[(x.lag==d)&(x['sample']=='test24')]
        rights=test.pivot(index='t',columns='key',values='right')
        signs=test.pivot(index='t',columns='key',values='sign')
        for k in CONTROLS:
            for label,s in [('all',0),('long',1),('short',-1)]:
                use=signs.F.eq(s) if s else signs.F.notna()
                gap=(rights.F-rights[k])[use]
                matches.append(dict(control=k,lag=d,side=label,n=int(use.sum()),
                      same=signs.F[use].eq(signs[k][use]).sum(),candidate=rights.F[use].sum(),
                      baseline=rights[k][use].sum(),gained=gap.eq(1).sum(),lost=gap.eq(-1).sum()))
    equal(pd.read_csv(folder/'paired.csv'),pd.DataFrame(matches),['control','lag','side'])
    return monthly,len(report),len(matches)


def intervals(folder,monthly):
    ix=np.random.Generator(np.random.PCG64(26122605)).choice(24,size=(10000,24))
    data=monthly[monthly['sample']=='test24']
    expected=pd.read_csv(folder/'intervals.csv')
    assert len(expected)==6
    for d in (150,330):
        scores={}
        for k in ['F',*CONTROLS]:
            block=data[(data.key==k)&(data.lag==d)].sort_values('month')
            n=block.n.values
            h=block.right.values
            assert len(h)==24
            scores[k]=np.r_[h.sum()/n.sum(),h[ix].sum(axis=1)/n[ix].sum(axis=1)]
        best=np.maximum.reduce([scores[k] for k in CONTROLS])
        winner=max(CONTROLS,key=lambda k:scores[k][0])
        for k in ('C','best','G'):
            row=expected[(expected.lag==d)&(expected.versus==k)].iloc[0]
            gap=scores['F']-(best if k=='best' else scores[k])
            assert row.leader==(winner if k=='best' else k)
            assert row.primary==int(d==150 and k!='G')
            np.testing.assert_allclose([row.delta,row.low,row.high],
               [gap[0],*np.percentile(gap[1:],[1.25,98.75])],rtol=1e-10,atol=1e-11)
    return len(expected)


def run(folder,raw,locked,result,target):
    signals=original()
    paths=seconds(folder,locked,signals.index)
    prior,op,money=market(raw,signals.index)
    fit,decisions=verify_fit(locked,signals,paths,prior)
    obs,missing=inspect_prices(result,signals.index,paths,prior,op,money)
    changes=check_changes(result,obs,op,signals)
    checks,rec=check_methods(result,signals,decisions,obs)
    monthly,summary,pairs=check_tables(result,checks)
    bands=intervals(result,monthly)
    report=dict(training=fit,windows=len(paths),second_cells=sum(map(len,paths.values())),
            price_rows=len(obs),price_discrepancies=missing,changes=changes,recall_rows=rec,
            individual_rows=len(checks),monthly_rows=len(monthly),summaries=summary,
            comparisons=pairs,intervals=bands)
    with target.open('x') as f:
        json.dump(report,f,allow_nan=False,indent=2,sort_keys=True)
        f.write('\n')
    print(report)


if __name__=='__main__':
    assert __debug__
    run(*map(Path,sys.argv[1:]))
