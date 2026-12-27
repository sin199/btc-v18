"""Common direction, cost and recall accounting, including all missing/zero observations."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from .files import check, require_files, HERE, WINDOWS, LAGS, MIN, csv, dump
from spot.judgment import marks, totals, wave_responses
from spot.prints.effects import side_terms

PRIMARY=[180,360]
SIMPLE=['up','down','trend15','fade15','trend1','fade1','press','contra']
MAIN=['P','F','C_at_P','R','P_at_R','V','M','L']
SIDES={'all':0,'long':1,'short':-1}


def calendar(win):
    a,b=WINDOWS[win]
    return pd.period_range(pd.Timestamp(a,unit='ms'),pd.Timestamp(b-1,unit='ms'),freq='M').astype(str)


def signals(f):
    # One column per policy, without dropping zero votes from the denominator.
    p=np.sign(f.P.to_numpy())
    d=np.sign(f.D.to_numpy())
    c=np.sign(f.C.to_numpy())
    r=f.R_act.eq(1).to_numpy()
    base=f.P_act.eq(1).to_numpy()
    arms={'P':(base,p), 'F':(base,np.where(d==0,p,d)), 'C_at_P':(base,np.where(c==0,p,c)),
          'R':(r,d),'P_at_R':(r,p),'V':(f.V_act.eq(1).to_numpy(),p),
          'M':(f.M_act.eq(1).to_numpy(),c),'L':(f.L_act.eq(1).to_numpy(),np.sign(f.L.to_numpy()))}
    up=np.ones(len(f),int)
    paths=[up,-up]
    for col in ['move15','move1','b']:
        s=f[col].to_numpy()
        paths.extend([s,-s])
    for clock,mask in [('P',base),('R',r)]:
        for k,s in zip(SIMPLE,paths,strict=True):
            arms[clock+'_'+k]=(mask,s)
    return arms


def individual(source,method,mask,direction,q,lag,window):
    sub=q[lag].loc[mask].reset_index(drop=True)
    t=sub.t.to_numpy()
    s=direction[mask]
    check((np.diff(t)>=60*MIN).all() and np.isin(s,[0,1,-1]).all(),method+' order')
    a=marks(s,sub)
    b=side_terms(sub,s)
    pair=marks(s,q[180].loc[mask].reset_index(drop=True))['right']&marks(
        s,q[360].loc[mask].reset_index(drop=True))['right']
    # Both always refers to the same primary pair, never to 210 or 390 taken instead.
    a.update(both=pair,ref_jump=(sub.gap_start+sub.gap_end).to_numpy()>0,
             path_jump=sub.gap_path.to_numpy()>0)
    for name in ['right','missing','priced','net_bp','stress_bp','positive','gap_reference']:
        a['aggressive_'+name]=b[name]
    led=pd.DataFrame(dict(t=t,window=window,model=method,lag=lag,direction=s,origin=source[mask],
                          entry=sub.entry.to_numpy(),end=sub.end.to_numpy(),
                          pre_sec=sub.pre_sec.to_numpy(),hit_sec=sub.hit_sec.to_numpy(),
                          first_side=sub.side.to_numpy(),**a))
    return led,a


def wave_tables(win,model,lag,t,s,waves):
    for shift in [0,59]:
        found=wave_responses(t,s,np.ones(len(t),bool),lag,waves,shift)
        side=waves.side.to_numpy()
        for label,y in SIDES.items():
            m=side==y if y else side!=0
            a=int((m&(found==side)).sum())
            b=int((m&(found==-side)).sum())
            lost=int((m&(found==0)).sum())
            check(a+b+lost==m.sum(),'wave accounting')
            yield dict(window=win,model=model,lag=lag,edge_s=shift,side=label,waves=int(m.sum()),
                       same=a,opposite=b,miss=lost,recall=a/m.sum() if m.any() else np.nan)


def summaries(calls,quotes,waves,methods,include,delays):
    """Include empty months and both sides, and never turn a missing quote into a win."""
    summary=[]
    months=[]
    recall=[]
    ledgers=[]
    for win,f in calls.groupby('window',sort=False):
        f=f.sort_values('t').reset_index(drop=True)
        stamps=f.t.to_numpy()
        check(len(np.unique(stamps))==len(stamps),'duplicate times')
        w=waves[waves.window==win].sort_values('touch').reset_index(drop=True)
        q={}
        for lag in delays:
            use=quotes[(quotes.lag==lag)&quotes.t.isin(stamps)].sort_values('t').reset_index(drop=True)
            check(np.array_equal(use.t,stamps),'unpriced '+win)
            q[lag]=use
        cal=calendar(win)
        origin=f.source.to_numpy() if 'source' in f else np.full(len(f),'local',dtype=object)
        for name,(mask,direction) in methods(f).items():
            ts=stamps[mask]
            s=direction[mask]
            dates=pd.to_datetime(ts,unit='ms').to_period('M').astype(str).to_numpy()
            check(np.isin(dates,cal).all(),'misattributed month')
            for lag in delays:
                led,a=individual(origin,name,mask,direction,q,lag,win)
                if name in include:
                    ledgers.append(led)
                for label,y in SIDES.items():
                    select=s==y if y else np.ones(len(ts),bool)
                    summary.append(dict(window=win,model=name,lag=lag,side=label,**totals(a,select)))
                for m in cal:
                    active=dates==m
                    row=dict(window=win,model=name,lag=lag,month=m,n=int(active.sum()))
                    for k in ['right','early','both','priced','positive','missing']:
                        row[k]=int((a[k]&active).sum())
                    for lab,y in [('long',1),('short',-1)]:
                        side=active&(s==y)
                        row[lab]=int(side.sum())
                        row[lab+'_right']=int((side&a['right']).sum())
                    row['net_sum_bp']=np.nansum(a['net_bp'][active])
                    months.append(row)
                recall.extend(wave_tables(win,name,lag,ts,s,w))
    return (pd.DataFrame(summary),pd.DataFrame(months),pd.DataFrame(recall),
            pd.concat(ledgers,ignore_index=True))


def by_fold(monthly):
    a=monthly.copy()
    m=pd.PeriodIndex(a.month,freq='M')
    a['block']=(m-(m.month%6)).astype(str)
    ag=a.drop(columns='month').groupby(['window','block','model','lag'],sort=True).sum().reset_index()
    ag['rate']=ag.right/ag.n.replace(0,np.nan)
    return ag


def bootstrap(monthly,pairs,seed):
    """Draw paired calendar months. Re-select the strongest baseline on each draw."""
    cal=calendar('primary')
    rng=np.random.default_rng(seed)
    w=rng.multinomial(len(cal),np.full(len(cal),1/len(cal)),size=20000)
    rows=[]
    alpha=.05/(2*len(pairs))
    for lag in PRIMARY:
        f=monthly[(monthly.window=='primary')&(monthly.lag==lag)]
        rates={}
        scores={}
        for model,g in f.groupby('model'):
            g=g.set_index('month').loc[cal]
            n=g.n.to_numpy()
            wins=g.right.to_numpy()
            denom=w@n
            check((denom>0).all(),model+' missing bootstrap')
            rates[model]=(w@wins)/denom
            scores[model]=wins.sum()/n.sum()
        for method,opponents in pairs:
            best=max(opponents,key=lambda x:scores[x])
            delta=scores[method]-scores[best]
            draws=rates[method]-np.maximum.reduce([rates[k] for k in opponents])
            lo,hi=np.quantile(draws,[alpha,1-alpha])
            rows.append(dict(lag=lag,model=method,against=opponents[0] if len(opponents)==1 else 'best',
                             winner=best,delta=delta,low=lo,high=hi,level=1-2*alpha,draws=len(draws)))
    return pd.DataFrame(rows)


def gates(summary,intervals):
    results={}
    for name in ['F','R']:
        part=summary[(summary.window=='primary')&(summary.model==name)&summary.lag.isin(PRIMARY)]
        diff=intervals[intervals.model==name]
        check(len(part)==6 and len(diff)==4,'comparison set')
        evidence=dict(target_count=bool((part.n>=np.where(part.side=='all',600,100)).all()),
                      side_and_total_70=bool((10*part.right>=7*part.n).all()),
                      intervals_clear_zero=bool((diff[diff.lag==180].low>0).all()),
                      slower_both_positive=bool((diff[diff.lag==360].delta>0).all()))
        results[name]=dict(**evidence,passed=all(evidence.values()))
    return results


def write_tables(out,summary,monthly,recall,led,intervals):
    for name,f in [('summary.csv',summary),('months.csv.gz',monthly),('folds.csv',by_fold(monthly)),
                   ('recall.csv',recall),('ledger.csv.gz',led),('intervals.csv',intervals)]:
        csv(f,out/name)


def run(out):
    require_files('SCORING','MARKET','LOCK')
    out.mkdir()
    f=pd.read_csv(HERE/'locked/selected.csv')
    q=pd.read_csv(HERE/'market/quotes.csv.gz',float_precision='round_trip')
    w=pd.read_csv(HERE/'market/waves.csv.gz')
    pairs=[('F',['P']),('F',['P_'+s for s in SIMPLE]),('R',['P']),('R',['R_'+s for s in SIMPLE])]
    a,m,r,l=summaries(f,q,w,signals,MAIN,LAGS)
    ci=bootstrap(m,pairs,27122614)
    results=gates(a,ci)
    write_tables(out,a,m,r,l,ci)
    dump(results,out/'decision.json')
    print(a[(a.window=='primary')&a.lag.isin(PRIMARY)&a.model.isin(MAIN)&a.side.eq('all')][
        ['model','lag','n','right','both','early','net_bp']].to_string(index=False))
    print(ci.to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
