"""Frozen post-lock evaluation. Entries are public prints, not simulated fills in an account."""
from hashlib import sha256
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from inputs import PACK
from tape.source import ROOT, HERE, TEST, STOP, calls
from tape.windows import seconds
from tape.prices import compute_quotes, minute_quotes, differences, waits

MODELS = ('F','C','G','follow','fade','up','down')
SIDES = [('all',0),('long',1),('short',-1)]
LATE = (150,330)


def export(rows,out,name):
    table=rows if isinstance(rows,pd.DataFrame) else pd.DataFrame(rows)
    table.to_csv(out/name,index=False,float_format='%.12g',
                 compression=PACK if name.endswith('.gz') else None)
    return table


def correctness(direction,entry,end):
    return (entry>0)&(end>0)&(direction*(end-entry)>0)


def measures(o,s):
    start=o.entry.values
    end=o.end.values
    sign=(s!=0)
    right=correctness(s,start,end)
    full=o.full.eq(1).values & sign
    first=o.hit_sec.values
    side=o.side.values
    pre=o.pre_sec.values>=0
    ok=full & ~pre
    good=ok&(first>=300)
    early=good & (s*side>0) & right
    bad=good & (s*side>0) & ~right
    empty=ok & (first<0)
    instant=ok&(first>=0)&(first<300)
    ambiguous=good&(side==0)
    wrong=good&(s*side<0)
    assert ((~full).astype(int)+early+bad+empty+instant+ambiguous+wrong+(full&pre)==1).all()
    r=end/np.maximum(start,1)
    has=sign&o.valid.eq(1).values&np.isfinite(o.carry_bp.values)
    gross=np.where(has,1e4*(r-1)*s,np.nan)
    paid=np.where(has,o.carry_bp.values*s,np.nan)
    point=gross-paid-7*(1+r)
    stress=gross-paid-15*(1+r)
    return dict(right=right,unscored=~sign,missing=o.valid.eq(0).values,flat=(start==end)&(start>0),
                early=early,unknown=~full,pre=full&pre,too_fast=instant,untouched=empty,
                ambiguous=ambiguous,opposite=wrong,lost=bad,priced=has,positive=point>0,
                gross_bp=gross,funding_bp=paid,net_bp=point,stress_bp=stress)


def metrics(obs,mask):
    d={'n':int(mask.sum())}
    for col,x in obs.items():
        if col.endswith('_bp'):
            v=x[mask & np.isfinite(x)]
            d[col]=np.mean(v) if len(v) else np.nan
        else:
            d[col]=int(np.sum(x[mask]))
    d['rate']=d['right']/d['n'] if d['n'] else np.nan
    return d


def cover(times,directions,waves,lag,shift):
    hit=waves.touch.values+shift*1000
    at=times[directions!=0]+lag*1000
    assert np.all(np.diff(at)>=3_600_000)
    j=np.searchsorted(at,hit-300000,side='right')-1
    pred=np.zeros(len(hit),int)
    if len(at):
        keep=(j>=0)&(at[j]>=hit-1_800_000)
        pred[keep]=directions[directions!=0][j[keep]]
    return pred


def retained(table,o,old):
    """Costs belong to full 30-minute windows. The fixed-end contrast is directional only."""
    use=table.screen.eq(1).values
    t=table.t.values[use]
    s=table.direction.values[use]
    result=pd.DataFrame(dict(t=t,s=s))
    rows=[]
    for lag in (120,300):
        x=o[lag]
        y=o[lag+30]
        r=old[lag]
        cases={'original':(r.entry,r.end),'same_time':(x.entry,x.end),
               'later_start':(y.entry,r.end),'both_later':(y.entry,y.end)}
        hits={k:correctness(s,a.values[use],b.values[use]) for k,(a,b) in cases.items()}
        for name,v in hits.items():
            result[f'{name}_{lag}']=v.astype(int)
        for side,key in SIDES:
            m=(s==key) if key else np.ones(len(t),bool)
            for a,b in [('original','same_time'),('original','later_start'),('later_start','both_later'),
                        ('original','both_later'),('same_time','both_later')]:
                before,after=hits[a][m],hits[b][m]
                rows.append(dict(lag=lag,side=side,before=a,after=b,n=int(m.sum()),old=before.sum(),
                            new=after.sum(),gained=(~before&after).sum(),lost=(before&~after).sum(),
                            both=(before&after).sum(),neither=(~before&~after).sum(),
                            delta=after.mean()-before.mean()))
    assert result.original_120.sum()==425 and result.original_300.sum()==427
    assert (result.original_120*result.original_300).sum()==364
    return result,pd.DataFrame(rows)


def evaluate(table,pred,q,waves):
    summary,by_month,paired,recall=[],[],[],[]
    test=table.t.ge(TEST).values
    screen=table.screen.eq(1).values
    ledgers=[]
    for name,ids,keys,lags in [('screen36',screen,['D'],(120,150,300,330)),
                               ('test24',test,MODELS,LATE)]:
        subset=table.loc[ids]
        if name=='test24':
            np.testing.assert_array_equal(subset.t,pred.t)
            cohort=waves[waves.touch>=TEST]
            models={k:np.sign(pred[k].values) for k in keys}
            np.testing.assert_array_equal(pred.G,subset.G)
            months=pd.period_range('2024-12','2026-11',freq='M').astype(str)
        else:
            cohort=waves
            models={'D':subset.direction.values}
            months=pd.period_range('2023-12','2026-11',freq='M').astype(str)
        t=subset.t.values
        assert len(t)==(665 if name=='test24' else 737)
        month=pd.to_datetime(t,unit='ms',utc=True).strftime('%Y-%m').values
        detail={}
        for k,s in models.items():
            parts={lag:measures(q[lag].loc[ids],s) for lag in lags}
            double=parts[150]['right']&parts[330]['right']
            ahead=parts[150]['early']&parts[330]['early']
            for d,res in parts.items():
                res.update(both_late=double,early_both_late=ahead)
                detail[k,d]=res
                for label,z in SIDES:
                    sel=(s==z) if z else np.ones(len(t),bool)
                    summary.append(dict(sample=name,key=k,lag=d,side=label,**metrics(res,sel)))
                for m in months:
                    w=(month==m)
                    by_month.append(dict(sample=name,key=k,lag=d,month=m,long=int(((s>0)&w).sum()),
                                    short=int(((s<0)&w).sum()),**metrics(res,w)))
                for shift in (0,59):
                    labels=cover(t,s,cohort,d,shift)
                    for label,z in SIDES:
                        side=cohort.side.values
                        w=(side==z) if z else np.ones(len(cohort),bool)
                        hits=labels[w]*side[w]
                        recall.append(dict(sample=name,key=k,lag=d,shift=shift,market=label,n=len(hits),
                                    aligned=(hits>0).sum(),opposite=(hits<0).sum(),miss=(hits==0).sum()))
                ledgers.append(pd.DataFrame(dict(t=t,sample=name,key=k,lag=d,sign=s,
                        right=res['right'].astype(int),early=res['early'].astype(int),net_bp=res['net_bp'])))
        if name=='test24':
            for k in keys[1:]:
                for d in lags:
                    for label,z in SIDES:
                        m=models['F']==z if z else np.ones(len(t),bool)
                        new=detail['F',d]['right'][m]
                        old=detail[k,d]['right'][m]
                        paired.append(dict(control=k,lag=d,side=label,n=int(m.sum()),
                                    same=(models['F'][m]==models[k][m]).sum(),candidate=new.sum(),
                                    baseline=old.sum(),gained=(new&~old).sum(),lost=(old&~new).sum()))
    return summary,by_month,paired,recall,pd.concat(ledgers,ignore_index=True)


def intervals(by_month):
    monthly=by_month[by_month['sample']=='test24']
    rows=[]
    draw=np.random.default_rng(26122605).integers(0,24,size=(10000,24))
    weights=np.vstack([np.ones(24,dtype=int),np.array([np.bincount(row,minlength=24) for row in draw])])
    for d in LATE:
        g=monthly[monthly.lag==d]
        rates={}
        for k in MODELS:
            block=g[g.key==k].sort_values('month')
            assert len(block)==24 and block.n.sum()==665
            rates[k]=(weights@block.right.values)/(weights@block.n.values)
        rivals=list(MODELS[1:])
        best=np.max([rates[k] for k in rivals],axis=0)
        strongest=max(rivals,key=lambda k:rates[k][0])
        for k,value in [('C',rates['C']),('best',best),('G',rates['G'])]:
            delta=rates['F']-value
            a,b=np.quantile(delta[1:],[.0125,.9875])
            rows.append(dict(lag=d,versus=k,leader=strongest if k=='best' else k,
                         primary=int(k!='G' and d==150),delta=delta[0],low=a,high=b))
    return rows


def run(folder,raw,locked,out):
    pins=(ROOT/'TAPE_LOCK.sha256').read_text().splitlines()
    for line in pins:
        digest,path=line.split()
        assert sha256((locked/Path(path).name).read_bytes()).hexdigest()==digest
    table=calls()
    inputs=pd.read_csv(locked/'inputs.csv')
    pred=pd.read_csv(locked/'calls.csv')
    np.testing.assert_array_equal(inputs.t,table.t)
    data=seconds(folder,locked/'archives.csv',table)
    q=compute_quotes(raw,data,inputs)
    old=minute_quotes(table)
    out.mkdir()
    quotes=pd.concat(list(q.values()),ignore_index=True)
    export(quotes,out,'quotes.csv.gz')
    export(waits(q),out,'waits.csv')
    stats,gaps=differences(table.t.values,q,old)
    export(stats,out,'minute_check.csv')
    export(gaps,out,'minute_gaps.csv')
    flags,changes=retained(table,q,old)
    export(flags,out,'screen.csv')
    export(changes,out,'transitions.csv')
    waves=pd.read_csv(ROOT/'observed/primary_waves.csv.gz')
    assert len(waves)==15897 and waves.touch.lt(STOP).all()
    summary,monthly,paired,coverage,ledger=evaluate(table,pred,q,waves)
    a=export(summary,out,'summary.csv')
    b=export(monthly,out,'monthly.csv')
    export(paired,out,'paired.csv')
    export(coverage,out,'recall.csv')
    export(ledger,out,'ledger.csv.gz')
    effects=export(intervals(b),out,'intervals.csv')
    print(a.loc[a.side.eq('all'),['sample','key','lag','n','right','rate','net_bp','early']])
    print(effects.to_string(index=False))


if __name__=='__main__':
    assert __debug__
    run(*map(Path,sys.argv[1:]))
