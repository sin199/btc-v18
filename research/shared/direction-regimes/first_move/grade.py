"""Compare first direction and endpoint on previously fixed times, including all silence."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from premium.files import csv,dump,check,require_files
from premium.pace.parent import legacy
from premium.grade import calendar
from spot.judgment import marks,wave_responses
from .train import ROOT,OLD,DIRECTIONS,verify

METHODS=['O','E','J']
CONTROLS=DIRECTIONS[3:]
SIDES={'all':0,'long':1,'short':-1}
DELAYS=[180,360]
KEY=['window','panel','model','lag']
FLAGS=['same','opposite','none','tie','no_entry','abstain','right','flat','missing',
       'first_last','recover','reverse','both_first','both_end','early','priced','positive']
BP=['gross_bp','funding_bp','net_bp','stress_bp']


def measure(q,s):
    core=marks(s,q)
    valid=(q.entry.values>0)&(s!=0)
    touched=q.hit_sec.values>=0
    rel=q.side.values*s
    direct=valid&touched&(rel>0)
    wrong=valid&touched&(rel<0)
    strict_loss=core['priced']&(s*(q.end.values-q.entry.values)<0)
    result=q[['t','lag','entry','end','side','pre_sec','hit_sec']].rename(columns={'side':'first_side'}).copy()
    for name in ['right','early','flat','missing','abstain','priced','positive',*BP]:
        result[name]=core[name]
    values=dict(direction=s,same=direct,opposite=wrong,none=valid&~touched,
                tie=valid&touched&(rel==0),no_entry=(s!=0)&(q.entry.values<=0),
                first_last=direct&core['right'],recover=wrong&core['right'],reverse=direct&strict_loss)
    result=result.assign(**values)
    check(result[['same','opposite','none','tie','no_entry','abstain']].sum(axis=1).eq(1).all(),'partition')
    return result


def build():
    votes=pd.read_csv(ROOT/'locked/votes.csv.gz')
    _,h=legacy()
    p=pd.read_csv(OLD/'premium/market/quotes.csv.gz',float_precision='round_trip')
    frames=[]
    for panel,prices in [('H',h),('P',p)]:
        refs=votes[votes.panel==panel].sort_values('t').reset_index(drop=True)
        for lag in DELAYS:
            q=prices[(prices.lag==lag)&prices.t.isin(refs.t)].sort_values('t').reset_index(drop=True)
            check(q.t.equals(refs.t),'price alignment')
            check(q.valid.eq((q.entry>0)&(q.end>0)).all(),'valid flag')
            for name in DIRECTIONS:
                g=measure(q,refs[name].values)
                g.insert(0,'model',name)
                g.insert(0,'panel',panel)
                g.insert(0,'window',refs.window.values)
                frames.append(g)
    a=pd.concat(frames,ignore_index=True)
    by=a.groupby(['panel','model','t'])
    check(by.size().eq(2).all() and by.direction.nunique().eq(1).all(),'aligned delays')
    a['both_first']=by.same.transform('all')
    a['both_end']=by.right.transform('all')
    a['month']=pd.to_datetime(a.t,unit='ms').dt.strftime('%Y-%m')
    return a


def summarize(g):
    s={k:int(g[k].sum()) for k in FLAGS}
    for k in BP:
        s[k]=g[k].mean()
    s['n']=len(g)
    s['resolved']=s['same']+s['opposite']
    for stem,num,d in [('first_rate','same','n'),('first_if_resolved','same','resolved'),
                       ('end_rate','right','n'),('early_rate','early','n')]:
        s[stem]=s[num]/s[d] if s[d] else np.nan
    return s


def group_metrics(a,w):
    stats=[]
    months=[]
    coverage=[]
    contributions=[]
    for k,g in a.groupby(KEY,sort=True):
        ids=dict(zip(KEY,k,strict=True))
        g=g.sort_values('t')
        for label,side in SIDES.items():
            z=g if not side else g[g.direction==side]
            if not z.empty:
                stats.append(dict(**ids,side=label,**summarize(z)))
        for month in calendar(ids['window']):
            z=g[g.month==month]
            r=dict(**ids,month=month,**summarize(z))
            for tag,d in [('long',1),('short',-1)]:
                b=z[z.direction==d]
                for col in ['n','same','opposite','right','early']:
                    r[tag+'_'+col]=len(b) if col=='n' else int(b[col].sum())
            months.append(r)
        if ids['model'] in METHODS:
            categories={'resolved':g.same|g.opposite,'untouched':g.none,'other':g.no_entry|g.tie|g.abstain}
            check(sum(i.sum() for i in categories.values())==len(g),'endpoint breakdown')
            for name,mask in categories.items():
                z=g.loc[mask]
                r=summarize(z)
                contributions.append(dict(**ids,path=name,**r,
                           above_half=r['right']-r['n']/2,share_delta=(r['right']-r['n']/2)/len(g)))
        waves=w[w.window==ids['window']].sort_values('touch')
        for position in [0,59]:
            response=wave_responses(g.t.values,g.direction.values,np.ones(len(g),bool),ids['lag'],waves,position)
            truth=waves.side.values
            for label,d in SIDES.items():
                use=truth==d if d else truth!=0
                same=int((use&(response==truth)).sum())
                opp=int((use&(response==-truth)).sum())
                silent=int((use&(response==0)).sum())
                check(same+opp+silent==use.sum(),'all waves')
                coverage.append(dict(**ids,edge_s=position,side=label,waves=int(use.sum()),
                                    same=same,opposite=opp,miss=silent,recall=same/use.sum()))
    return list(map(pd.DataFrame,[stats,months,coverage,contributions]))


def changes(a):
    flips=[]
    for (w,p,d),g in a.groupby(['window','panel','lag']):
        j=g[g.model=='J'].set_index('t').sort_index()
        for ctrl in ['O','E']:
            old=g[g.model==ctrl].set_index('t').sort_index()
            check(j.index.equals(old.index),'pairs')
            different=j.direction!=old.direction
            for key in ['same','right','early','both_first','both_end']:
                gain=~old[key]&j[key]
                loss=old[key]&~j[key]
                check(not ((gain|loss)&~different).any(),'unchanged points')
                flips.append(dict(window=w,panel=p,lag=d,against=ctrl,metric=key,n=len(j),changed=different.sum(),
                             gained=gain.sum(),lost=loss.sum(),neutral=(different&~(gain|loss)).sum(),
                             delta=(j[key].sum()-old[key].sum())/len(j)))
    return pd.DataFrame(flips)


def intervals(monthly):
    root=monthly.query("window=='primary' and panel=='H'")
    rng=np.random.default_rng(27122615)
    draw=rng.integers(0,30,(20000,30))
    records=[]
    for d in DELAYS:
        part=root[root.lag==d]
        n=part.pivot(index='month',columns='model',values='n')
        check(len(n)==30 and (n.nunique(axis=1)==1).all(),'one cohort')
        k=part.pivot(index='month',columns='model',values='same')
        size=n.J.to_numpy()
        denominator=size[draw].sum(axis=1)
        check((denominator>0).all(),'nonzero bootstrap')
        for name,opp in [('E',['E']),('O',['O']),('best',CONTROLS)]:
            fixed=k.J.sum()-k[opp].sum().max()
            reference=k[opp].sum().idxmax()
            scores=[k[x].values[draw].sum(1) for x in opp]
            z=(k.J.values[draw].sum(1)-np.max(scores,axis=0))/denominator
            lo,hi=np.quantile(z,[.05/6,1-.05/6])
            records.append(dict(lag=d,metric='same',against=name,best=reference,
                           delta=fixed/size.sum(),low=lo,high=hi,draws=len(draw),level=1-.05/3))
    return pd.DataFrame(records)


def decision(stats,ci):
    targets=stats.query("panel=='H' and window=='primary' and model=='J'")
    check(len(targets)==6,'missing direction')
    gates=dict(primary_first_bounds=bool((ci.loc[ci.lag==180,'low']>0).all()),
               slower_beats_all=bool((ci.loc[ci.lag==360,'delta']>0).all()),
               count=bool((targets.n>=np.where(targets.side=='all',600,100)).all()),
               seventy_each_side_and_both_delays=bool((targets.right*10>=targets.n*7).all()))
    return dict(**gates,passed=all(gates.values()))


def run(dest):
    verify('PLAN','TRAIN','LOCK','GRADE')
    require_files('MARKET','FIRST_RESULTS','PACE_RESULTS','H_CHECK')
    dest.mkdir()
    data=build()
    waves=pd.read_csv(OLD/'premium/market/waves.csv.gz')
    s,m,r,c=group_metrics(data,waves)
    ci=intervals(m)
    summary=decision(s,ci)
    for file,table in [('summary.csv',s),('monthly.csv.gz',m),('recall.csv',r),('paths.csv',c),
                       ('changes.csv',changes(data)),('pairs.csv',ci),('ledger.csv.gz',data)]:
        csv(table,dest/file)
    dump(summary,dest/'decision.json')
    print(s.query("window=='primary' and side=='all' and model in @METHODS")[
        ['panel','model','lag','n','same','opposite','none','first_if_resolved','right','early','net_bp']].to_string(index=False))
    print(ci.to_string(index=False))
    print(summary)


if __name__=='__main__':
    run(Path(sys.argv[1]))
