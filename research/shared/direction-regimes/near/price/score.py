"""Locked RG13 comparisons. Keep no-calls, displaced alerts and unavailable prices visible."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from near.archive import check
from near.inputs import csv
from near.predict import protect
from near.price.inputs import ROOT,TEST,END,BLOCKS
from near.jitter import measure,matrix,DELAY
from spot.judgment import marks,totals,wave_responses
from spot.prints.effects import side_terms

MONTHS=pd.period_range('2023-12','2026-05',freq='M').astype(str).to_numpy()
BASIC=['trend15','fade15','trend1','fade1','up','down']
MAIN=['P','J','Q']
LAGS=[180,360]
EARLIER=[120,300]
SIDES=[('all',0),('long',1),('short',-1)]


def methods(f):
    p=f.P_act.eq(1).to_numpy()
    q=f.Q_act.eq(1).to_numpy()
    a=np.sign(f.P.to_numpy()).astype(int)
    j=f.renew.to_numpy(int)
    check(np.all(p|q) and (a!=0).all() and (j!=0).all(),'unlocked rows')
    check((a[q]==j[q]).all() and f.untouched[q].eq(1).all(),'confirmation')
    one=np.ones(len(f),int)
    past=f.move15.to_numpy(int)
    first=f.move1.to_numpy(int)
    result={'P':(p,a),'J':(p,j),'Q':(q,a)}
    for k,s in zip(BASIC,[past,-past,first,-first,one,-one],strict=True):
        result[k]=(p,s)
    return result


def distortions(f,obs):
    """Measure the contribution of changed directions separately from changed clocks."""
    p=f.P_act.eq(1).to_numpy()
    q=f.Q_act.eq(1).to_numpy()
    update=f.renew.to_numpy(int)
    old=np.sign(f.P.to_numpy())
    regions={'P_inter_Q':p&q,'P_only':p&~q,'Q_only':~p&q,
             'to_long':p&(update==1)&(old==-1),'to_short':p&(update==-1)&(old==1)}
    for reason in sorted(f.loc[p&~q,'Q_reason'].unique()):
        regions['skipped_'+reason]=p&f.Q_reason.eq(reason).to_numpy()
    for name,use in regions.items():
        for d in LAGS:
            base=obs['P',d,'any']['right']
            new=obs['J',d,'any']['right']
            yield dict(region=name,lag=d,n=int(use.sum()),p_right=int(base[use].sum()),
                       j_right=int(new[use].sum()),saved=int((use&~base&new).sum()),
                       lost=int((use&base&~new).sum()),p_early=int(obs['P',d,'any']['early'][use].sum()),
                       p_net_bp=totals(obs['P',d,'any'],use)['net_bp'])


def intervals(monthly):
    # Joint draws preserve the paired month across all arms, including different lists.
    rng=np.random.default_rng(27122613)
    W=rng.multinomial(len(MONTHS),[1/len(MONTHS)]*len(MONTHS),size=20000)
    results=[]
    for lag in LAGS:
        use=monthly[(monthly.lag==lag)&(monthly.side=='all')]
        r=use.pivot(index='month',columns='model',values='right').loc[MONTHS,MAIN+BASIC].to_numpy()
        n=use.pivot(index='month',columns='model',values='n').loc[MONTHS,MAIN+BASIC].to_numpy()
        check((n.sum(0)>0).all() and (n[:,[0]]==n[:,[1,3,4,5,6,7,8]]).all(),'clock pairing')
        counts=W@n
        score=np.divide(W@r,counts,out=np.full(counts.shape,np.nan),where=counts>0)
        rate=r.sum(0)/n.sum(0)
        for model,base in [('P',BASIC),('J',['P']),('Q',['P'])]:
            i=MAIN.index(model)
            ids=[(MAIN+BASIC).index(k) for k in base]
            best=rate[ids].max()
            diff=score[:,i]-score[:,ids].max(axis=1)
            good=np.isfinite(diff)
            lo,hi=np.quantile(diff[good],[1/120,119/120])
            results.append(dict(model=model,lag=lag,
                           baseline='|'.join(k for k,j in zip(base,ids,strict=True) if rate[j]==best),
                           rate=rate[i],strongest=best,delta=rate[i]-best,low=lo,high=hi,
                           draws=len(diff),empty=int(sum(~good)),months=len(MONTHS)))
    return pd.DataFrame(results)


def decisions(summary,test):
    res={}
    for name in MAIN:
        h=summary[(summary.model==name)&(summary.reference=='any')&summary.lag.isin(LAGS)]
        sub=test[test.model==name].set_index('lag')
        obj=dict(count=bool((h[h.side=='all'].n>=600).all()),
                 directions=bool((h[h.side!='all'].n>=100).all()),
                 accuracy=bool(len(h)==6 and (h.rate>=.70).all()),
                 main=bool(sub.loc[180,'low']>0),slower=bool(sub.loc[360,'delta']>0))
        res[name]=dict(passed=all(obj.values()),criteria=obj)
    return res


def timings(f,arms,movement,out):
    t,a,b=matrix(movement)
    check(np.array_equal(t,f.t),'delay keys')
    rows,trace,stats=[],[],[]
    for model in MAIN:
        use,s=arms[model]
        for typ,r,hit,valid in measure(t[use],a[use],b[use],s[use]):
            ids=dict(model=model,path=typ)
            rows.append(r.assign(**ids))
            trace.append(pd.DataFrame(dict(**ids,lag=DELAY,n=len(r),right=hit.sum(0),missing=(~valid).sum(0))))
            for side,z in SIDES:
                sub=(r.side==z).to_numpy() if z else np.ones(len(r),bool)
                sums=r.loc[sub].drop(columns=['t','side']).sum().to_dict()
                stats.append(dict(**ids,side=side,n=int(sum(sub)),**sums,rate=hit[sub].mean(),
                             incomplete=int(sum(r.missing[sub]>0)),min_right=hit[sub].sum(0).min(),
                             max_right=hit[sub].sum(0).max()))
    csv(pd.concat(rows,ignore_index=True),out/'timing_rows.csv.gz')
    csv(pd.concat(trace,ignore_index=True),out/'timing_trace.csv.gz')
    csv(pd.DataFrame(stats),out/'timing.csv')


def analyze(f,quotes,waves):
    arms=methods(f)
    t=f.t.to_numpy()
    m=pd.to_datetime(t,unit='ms',utc=True).strftime('%Y-%m').to_numpy()
    block=f.block.to_numpy()
    check((t>=TEST).all() and (t<END).all() and np.all(np.diff(t)>0),'clock chronology')
    q={lag:quotes.loc[quotes.lag==lag].reset_index(drop=True) for lag in LAGS+EARLIER}
    check(all(np.array_equal(t,v.t) for v in q.values()),'time alignment')
    summary,months,folds,recall,ledger=[],[],[],[],[]
    obs={}
    for k,(use,s) in arms.items():
        check(np.all(np.diff(t[use])>=3600000),'overlapping alerts')
        delays=LAGS+EARLIER if k=='P' else LAGS
        for d in delays:
            obs[k,d,'any']=marks(s,q[d])
            obs[k,d,'side']=side_terms(q[d],s)
        for d in delays:
            base=dict(model=k,lag=d)
            alt={180:360,360:180,120:300,300:120}[d]
            for ref in ('any','side'):
                cells=obs[k,d,ref]
                cells['dual']=cells['right']&obs[k,alt,ref]['right']
                for name,z in SIDES:
                    sub=use&(s==z) if z else use
                    info=dict(**base,side=name)
                    summary.append(dict(**info,reference=ref,**totals(cells,sub)))
                    if ref=='any':
                        for period in MONTHS:
                            months.append(dict(**info,month=period,**totals(cells,sub&(m==period))))
                        for start in BLOCKS[:-1]:
                            folds.append(dict(**info,block=start,**totals(cells,sub&(block==start))))
            for delta in (0,59):
                signal=wave_responses(t,s,use,d,waves,delta)
                market=waves.side.to_numpy()
                for name,z in SIDES:
                    matched=signal*market
                    if z:
                        matched=matched[market==z]
                    recall.append(dict(**base,event_shift=delta,market=name,waves=len(matched),
                                     aligned=int(sum(matched>0)),opposite=int(sum(matched<0)),miss=int(sum(matched==0))))
            a=obs[k,d,'any']
            b=obs[k,d,'side']
            row=pd.DataFrame(dict(**base,t=t,direction=s,entry_cents=q[d].entry,end_cents=q[d].end,
                               right=a['right']*1,early=a['early']*1,net_bp=a['net_bp'],stress_bp=a['stress_bp'],
                               side_right=b['right']*1,side_net_bp=b['net_bp'],dual=a['dual']*1))
            ledger.append(row[use])
    return {'summary':pd.DataFrame(summary),'monthly':pd.DataFrame(months),'folds':pd.DataFrame(folds),
            'recall':pd.DataFrame(recall),'ledger':pd.concat(ledger,ignore_index=True),
            'changes':pd.DataFrame(distortions(f,obs))}


def run(out):
    protect('PRICE_LOCK','PRICE_MARKET')
    out.mkdir()
    f=pd.read_csv(ROOT/'locked/selected.csv')
    folder=ROOT/'market'
    q=pd.read_csv(folder/'quotes.csv.gz',float_precision='round_trip')
    w=pd.read_csv(folder/'waves.csv')
    tables=analyze(f,q,w)
    tables['intervals']=intervals(tables['monthly'])
    for key,table in tables.items():
        csv(table,out/(key+'.csv'+('.gz' if key in ['ledger','monthly'] else '')))
    res=decisions(tables['summary'],tables['intervals'])
    (out/'decision.json').write_text(json.dumps(res,indent=2,sort_keys=True)+'\n')
    timings(f,methods(f),pd.read_csv(folder/'all_seconds.csv.gz'),out)
    print(tables['intervals'].to_string(index=False))
    print(res)


if __name__=='__main__':
    run(Path(sys.argv[1]))
