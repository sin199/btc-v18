"""Recompute costs, votes, wave matches and control scores without importing the primary grader."""
from bisect import bisect_left
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from ..files import check, require_files, HERE, PARENT, dump
from ..audit_clock import MS, DAY, CUT
from near.archive import pinned


def match(x,y,msg):
    a=np.asarray(x,dtype=float)
    b=np.asarray(y,dtype=float)
    check(a.shape==b.shape and np.allclose(a,b,atol=2e-8,rtol=2e-10,equal_nan=True),msg)


def merged_clock():
    events=pd.read_csv(HERE/'pace/merged.csv')
    h=pd.read_csv(PARENT/'delivery/selection.csv').query('screen==1')
    s=pd.read_csv(HERE/'locked/selected.csv')
    s=s[s.t>=CUT[4]]
    old={r.t:r.direction for r in h.itertuples()}
    checked=0
    for rule in ['K_R','K_P','U_R','U_P']:
        source=rule[-1]
        mask=s[source+'_act'].eq(1)
        votes=dict(zip(s.t[mask],np.sign(s.loc[mask,'D' if source=='R' else 'P']),strict=True))
        check(set(old).isdisjoint(votes),'coincident clocks')
        history=[]
        part=events[events.rule==rule]
        check(part.t.tolist()==sorted(set(votes)|set(old)),'merged proposal set')
        for r in part.itertuples():
            n=len(history)-bisect_left(history,r.t-30*DAY)
            block=bool(history and history[-1]+3600000>r.t)
            is_h=r.t in old
            if block:
                reason='cooldown'
            elif rule[0]=='U' or is_h:
                reason='send'
            elif r.t<CUT[4]+30*DAY:
                reason='warmup'
            else:
                reason='send' if n<20 else 'sufficient'
            check(r.prior30==n and r.reason==reason and r.blocked_by==(history[-1] if block else 0)
                  and r.source==('H' if is_h else source) and r.direction==old.get(r.t,votes.get(r.t)),
                  'merged timer')
            if reason=='send':
                history.append(r.t)
            checked+=1
    return checked


def inputs(pace):
    points=pd.read_csv(HERE/'audit/minutes/minute_ledger.csv.gz')
    choose=points.model.isin(['H','K_R','K_P','U_R','U_P'])
    f=points[choose if pace else ~choose].copy()
    f=f[f.lag==180][['window','model','t','side']].rename(columns={'side':'vote'})
    q=pd.read_csv(HERE/'market/quotes.csv.gz',float_precision='round_trip')
    if pace:
        older=pd.read_csv(pinned('spot/prints/results/quote.csv.gz'),float_precision='round_trip')
        q=pd.concat([q,older],ignore_index=True).query('lag==180 or lag==360')
    check(not q.duplicated(['t','lag']).any(),'ambiguous prices')
    f=f.merge(q,on='t',how='inner')
    check(f.groupby(['t','model']).size().eq(2 if pace else 4).all(),'missing quote')
    f['month']=pd.to_datetime(f.t,unit='ms').dt.to_period('M').astype(str)
    f['block']=pd.to_datetime(blocks(f.t.to_numpy()),unit='ms').to_period('M').astype(str)
    f['hit']=(f.vote*(f.end-f.entry)>0)&(f.entry>0)&(f.end>0)
    f['precise']=f.hit&(f.pre_sec<0)&f.hit_sec.between(300,1799)&(f.side==f.vote)
    dual=f[f.lag.isin([180,360])].groupby(['model','t']).hit.all().rename('dual').reset_index()
    return f.merge(dual,on=['model','t'],validate='many_to_one')


def blocks(t):
    return np.asarray(CUT)[np.searchsorted(CUT,t,side='right')-1]


def money(f,buy_sell):
    s=f.vote.to_numpy()
    if buy_sell:
        a=np.where(s==1,f.start_buy,f.start_sell)
        b=np.where(s==1,f.finish_sell,f.finish_buy)
    else:
        a,b=f.entry.to_numpy(),f.end.to_numpy()
    ok=(s!=0)&(a>0)&(b>0)
    correct=ok&(s*(b-a)>0)
    funded=ok&np.isfinite(f.funding_usdt.to_numpy())
    base=np.where(funded,a,np.nan)
    gross=s*(b-a)*10000/base
    fee=s*f.funding_usdt.to_numpy()*1.e6/base
    net=gross-fee-7*(a+b)/base
    stress=gross-fee-15*(a+b)/base
    return correct,funded,gross,fee,net,stress


def fractions(f):
    _,priced,gross,funding,net,stress=money(f,False)
    ag,ag_ok,_,_,an,astress=money(f,True)
    f=f.copy()
    f['priced']=priced
    f['gross_bp']=gross
    f['funding_bp']=funding
    f['net_bp']=net
    f['stress_bp']=stress
    f['aggressive_net_bp']=an
    f['aggressive_stress_bp']=astress
    f['aggressive_right']=ag
    f['aggressive_priced']=ag_ok
    return f


def ledger_checks(root,frame):
    ledger=pd.read_csv(root/'ledger.csv.gz',float_precision='round_trip')
    keys=['window','model','lag','t']
    actual=ledger.set_index(keys).sort_index()
    sel=frame[frame.model.isin(ledger.model.unique())].set_index(keys).sort_index()
    check(sel.index.equals(actual.index),'ledger membership')
    for name,src in [('right','hit'),('both','dual'),('direction','vote'),('early','precise')]:
        check(np.array_equal(actual[name],sel[src]),'ledger '+name)
    for name in ['entry','end','hit_sec','pre_sec','priced','gross_bp','net_bp','funding_bp','stress_bp',
                 'aggressive_right','aggressive_priced','aggressive_net_bp','aggressive_stress_bp']:
        match(sel[name],actual[name],name)
    return len(ledger)


def summary_checks(root,frame):
    required=pd.read_csv(root/'summary.csv',float_precision='round_trip').set_index(['window','model','lag','side'])
    s=frame.assign(long=frame.vote==1,short=frame.vote==-1)
    for side,subset in [('all',s),('long',s[s.long]),('short',s[s.short])]:
        actual=required.xs(side,level='side')
        g=subset.groupby(['window','model','lag'])
        match(actual.n,g.size().reindex(actual.index,fill_value=0),'denominator')
        for key,wanted in [('hit','right'),('dual','both'),('precise','early'),('priced','priced'),
                           ('aggressive_right','aggressive_right'),('aggressive_priced','aggressive_priced')]:
            match(actual[wanted],g[key].sum().reindex(actual.index,fill_value=0),wanted)
        for metric in ['gross_bp','net_bp','stress_bp','funding_bp','aggressive_net_bp','aggressive_stress_bp']:
            match(actual[metric],g[metric].mean().reindex(actual.index),metric)
        match(actual.rate,g.hit.mean().reindex(actual.index),'rate')
    counts={}
    s=s.assign(long_right=s.long&s.hit,short_right=s.short&s.hit,positive=s.net_bp>0,
               missing=(s.entry==0)|(s.end==0))
    for granularity,file in [('month','months.csv.gz'),('block','folds.csv')]:
        keys=['window','model','lag',granularity]
        rows=pd.read_csv(root/file).set_index(keys)
        g=s.groupby(keys)
        match(rows.n,g.size().reindex(rows.index,fill_value=0),'month n')
        for k,v in [('hit','right'),('dual','both'),('precise','early'),('net_bp','net_sum_bp'),
                    ('long','long'),('short','short'),('long_right','long_right'),('short_right','short_right'),
                    ('priced','priced'),('positive','positive'),('missing','missing')]:
            match(rows[v],g[k].sum().reindex(rows.index,fill_value=0),v)
        check(rows.index.is_unique and rows.n.sum()==len(s),'time partitions')
        counts[granularity]=len(rows)
    return len(required),counts


def recall_checks(root,frame):
    waves=pd.read_csv(HERE/'market/waves.csv.gz')
    report=pd.read_csv(root/'recall.csv')
    results={}
    for (w,m,lag),part in frame.groupby(['window','model','lag']):
        z=part[part.vote!=0].sort_values('t')
        x=waves[waves.window==w]
        side=x.side.to_numpy()
        # Search for the first still eligible wave for each call, instead of looking back from each wave.
        for shift in [0,59]:
            sent=z.t.to_numpy()+lag*1000
            touch=x.touch.to_numpy()+shift*1000
            k=np.searchsorted(touch,sent+5*MS)
            ok=(k<len(touch))&(touch[np.minimum(k,len(touch)-1)]<=sent+30*MS)
            check(len(np.unique(k[ok]))==ok.sum(),'double wave claim')
            y=np.zeros_like(side)
            y[k[ok]]=z.vote.to_numpy()[ok]
            for a,b in [(0,'all'),(1,'long'),(-1,'short')]:
                v=(side==a) if a else np.ones(len(side),bool)
                results[w,m,lag,shift,b]=(sum(v),sum(v&(side==y)),sum(v&(side==-y)),sum(v&(y==0)))
    for row in report.itertuples():
        test=results.pop((row.window,row.model,row.lag,row.edge_s,row.side))
        check(test==(row.waves,row.same,row.opposite,row.miss),'wave result')
    check(not results,'missing waves')
    return len(report)


def run(target):
    require_files('RESULTS','PACE_RESULTS','CENSUS','MARKET')
    results={'combined_proposals':merged_clock()}
    for pace in (False,True):
        key='pace' if pace else 'main'
        root=HERE/'pace/results' if pace else HERE/'results'
        f=fractions(inputs(pace))
        n=ledger_checks(root,f)
        summary,part=summary_checks(root,f)
        pulses=recall_checks(root,f)
        results[key]=dict(calls_and_controls=len(f),ledger=n,summary=summary,recall=pulses,**part)
    print(results)
    dump(results,target)


if __name__=='__main__':
    run(Path(sys.argv[1]))
