"""Independent sign tally, monthly controls, paired resampling and wave lookup."""
from bisect import bisect_left
import json
from pathlib import Path
import sys
from datetime import datetime,timezone
import numpy as np
import pandas as pd
from near.archive import check
from premium.files import dump,require_files
from .train import ROOT,OLD,verify


KEYS=['window','panel','model','lag']
BINARY='same opposite none tie no_entry abstain right flat missing first_last recover reverse both_first both_end early priced positive'.split()
FLOAT=['gross_bp','net_bp','stress_bp','funding_bp']
MARKETS={'primary':('2023-12','2026-05'),'early':('2021-12','2023-11'),'recent':('2026-06','2026-11')}
SIMPLE='long short move1 reverse1 move15 reverse15'.split()


def read(name):
    return pd.read_csv(ROOT/'results'/name,float_precision='round_trip')


def verify_ledger():
    x=read('ledger.csv.gz')
    votes=pd.read_csv(ROOT/'locked/votes.csv.gz').set_index('t')
    check(not x.duplicated(['model','t','lag']).any(),'duplicate rows')
    for name,z in x.groupby('model'):
        t=votes.loc[z.t]
        check(np.array_equal(t[name].values,z.direction) and np.array_equal(t.panel.values,z.panel)
              and np.array_equal(t.window.values,z.window),'roster')
    check(set(x.model)==set(SIMPLE+['J','O','E']) and set(x.lag)=={180,360},'coverage')
    z=x[x.model=='O'].set_index(['t','lag'])
    old=pd.read_csv(OLD/'premium/first/results/states.csv.gz').query("model in ['H','P']")
    old=old.set_index(['t','lag']).loc[z.index]
    for i,j in [('panel','model'),('direction','direction'),('same','first_ok'),('opposite','first_bad'),
                ('right','endpoint_ok'),('early','strict')]:
        check(np.array_equal(z[i],old[j]),'old performance')
    for r in x.itertuples():
        check(datetime.fromtimestamp(r.t/1000,timezone.utc).strftime('%Y-%m')==r.month,'UTC month')
        s=r.direction
        if not s:
            state='abstain'
        elif not r.entry:
            state='no_entry'
        elif r.hit_sec<0:
            state='none'
        elif not r.first_side:
            state='tie'
        else:
            state='same' if s==r.first_side else 'opposite'
        names=['same','opposite','none','tie','no_entry','abstain']
        check([k for k in names if getattr(r,k)]==[state],'path partition')
        active=bool(r.entry and r.end and s)
        gain=s*(r.end-r.entry) if active else 0
        check((r.missing,r.right,r.flat)==(not (r.entry and r.end),gain>0,active and gain==0),'end')
        check(r.early==(state=='same' and r.pre_sec==-1 and r.hit_sec in range(300,1800) and gain>0),'early')
        check((r.recover,r.reverse,r.first_last)==(state=='opposite' and gain>0,state=='same' and gain<0,
                                                  state=='same' and gain>0),'sign change')
    a,b=[x[x.lag==d].sort_values(['model','t']) for d in [180,360]]
    check(np.array_equal(a[['model','t']],b[['model','t']]),'lag keys')
    for short,paired in [('same','both_first'),('right','both_end')]:
        mask=a[short].values&b[short].values
        check(np.array_equal(a[paired],mask) and np.array_equal(b[paired],mask),'lag pair')
    return x


def rates(g):
    n=len(g)
    counts=g[BINARY].sum().to_dict()
    z=counts['same']+counts['opposite']
    return dict(**counts,n=n,resolved=z,first_if_resolved=counts['same']/z if z else np.nan,
                first_rate=counts['same']/n if n else np.nan,end_rate=counts['right']/n if n else np.nan,
                early_rate=counts['early']/n if n else np.nan,**g[FLOAT].mean().to_dict())


def compare(actual,expected,key):
    verify_rows=pd.DataFrame(expected)
    a=actual.set_index(key).sort_index()
    b=verify_rows.set_index(key).sort_index()
    check(a.index.is_unique and a.index.equals(b.index) and set(a)==set(b),'keys or columns '+str(key))
    pd.testing.assert_frame_equal(a,b[a.columns],check_dtype=False,check_exact=False,rtol=1e-11,atol=1e-10)
    return len(a)


def counts(x):
    summary=[]
    monthly=[]
    attribution=[]
    for key,g in x.groupby(KEYS):
        labels=dict(zip(KEYS,key,strict=True))
        for k,s in [('all',0),('long',1),('short',-1)]:
            a=g if s==0 else g[g.direction==s]
            if len(a):
                summary.append(dict(**labels,side=k,**rates(a)))
        start,stop=MARKETS[key[0]]
        for month in pd.period_range(start,stop,freq='M').astype(str):
            frame=g[g.month==month]
            r=dict(**labels,month=month,**rates(frame))
            for side,sign in [('long',1),('short',-1)]:
                d=frame[frame.direction==sign]
                r[side+'_n']=len(d)
                for col in ['same','opposite','right','early']:
                    r[side+'_'+col]=int(d[col].sum())
            monthly.append(r)
        if key[2] in ['J','O','E']:
            active=g.first_side.ne(0)&g.entry.ne(0)&g.hit_sec.ge(0)
            blank=g.hit_sec.lt(0)&g.entry.ne(0)
            for k,mask in zip(['resolved','untouched','other'],[active,blank,~(active|blank)],strict=True):
                b=g[mask]
                add=float(np.where(b.right,.5,-.5).sum())
                attribution.append(dict(**labels,path=k,**rates(b),above_half=add,share_delta=add/len(g)))
    return dict(summary=compare(read('summary.csv'),summary,KEYS+['side']),
                monthly=compare(read('monthly.csv.gz'),monthly,KEYS+['month']),
                attribution=compare(read('paths.csv'),attribution,KEYS+['path']))


def transitions(x):
    rows=[]
    for (w,p,d),g in x.groupby(['window','panel','lag']):
        z=g.set_index(['model','t'])
        for against in ['O','E']:
            for metric in ['same','right','early','both_first','both_end']:
                old=set(z.loc[against].query(metric).index)
                new=set(z.loc['J'].query(metric).index)
                count=(z.loc['J'].direction.sort_index()!=z.loc[against].direction.sort_index()).sum()
                n=len(z.loc['J'])
                rows.append(dict(window=w,panel=p,lag=d,against=against,metric=metric,changed=count,
                        gained=len(new-old),lost=len(old-new),neutral=count-len(old^new),n=n,delta=(len(new)-len(old))/n))
    return compare(read('changes.csv'),rows,['window','panel','lag','against','metric'])


def waves(x):
    ref=pd.read_csv(OLD/'premium/market/waves.csv.gz')
    rows=[]
    for key,g in x.groupby(KEYS):
        z=g[g.direction!=0].sort_values('t')
        sent=(z.t+key[-1]*1000).tolist()
        sign=z.direction.tolist()
        a=ref[ref.window==key[0]]
        truth=a.side.values
        for shift in (0,59):
            def recorded(t):
                j=bisect_left(sent,t-1800000)
                return sign[j] if j<len(sent) and sent[j]<=t-300000 else 0
            choices=np.array([recorded(t+shift*1000) for t in a.touch.tolist()])
            for label,d in [('all',0),('long',1),('short',-1)]:
                outcome=(truth*choices)[(truth==d) if d else (truth!=0)]
                same=int((outcome>0).sum())
                rows.append(dict(**dict(zip(KEYS,key,strict=True)),side=label,edge_s=shift,waves=len(outcome),
                               same=same,opposite=(outcome<0).sum(),miss=(outcome==0).sum(),recall=same/len(outcome)))
    return compare(read('recall.csv'),rows,KEYS+['side','edge_s'])


def bootstrap(x):
    rng=np.random.default_rng(27122615)
    multiplicity=np.stack([np.bincount(rng.choice(30,size=30),minlength=30) for _ in range(20000)])
    part=x.query("window=='primary' and panel=='H'")
    rows=[]
    for lag in [180,360]:
        g=part[part.lag==lag]
        h=g.groupby(['month','model']).same.sum().unstack()
        n=g[g.model=='J'].groupby('month').size().reindex(h.index)
        check(len(h)==30 and n.sum()==603,'calendar')
        sampling=multiplicity@n.values
        for name,opponents in [('O',['O']),('E',['E']),('best',SIMPLE)]:
            diffs=h[opponents].rsub(h.J,axis=0)
            chosen=(multiplicity@diffs.values).min(1)/sampling
            mean=diffs.sum().min()/n.sum()
            lo,hi=np.percentile(chosen,[5/6,100-5/6])
            rows.append(dict(lag=lag,against=name,best=diffs.sum().idxmin(),metric='same',
                             level=59/60,draws=len(chosen),delta=mean,low=lo,high=hi))
    ci=compare(read('pairs.csv'),rows,['lag','against'])
    trial=part[part.model=='J'].groupby(['lag','direction']).right.agg(['sum','size'])
    check(len(trial)==4,'side support')
    flags=dict(primary_first_bounds=all(r['low']>0 for r in rows if r['lag']==180),
               slower_beats_all=all(r['delta']>0 for r in rows if r['lag']==360),
               count=bool(trial['size'].min()>=100 and len(part[part.model=='J'])==1206),
               seventy_each_side_and_both_delays=bool((trial['sum']*10>=trial['size']*7).all()))
    check(json.loads((ROOT/'results/decision.json').read_text())==dict(**flags,passed=all(flags.values())),'gate')
    return ci


def verify_all(out):
    verify('LOCK','RESULTS')
    require_files('MARKET','FIRST_RESULTS')
    x=verify_ledger()
    report=dict(vote_rows=len(x),**counts(x),changed=transitions(x),waves=waves(x),contrasts=bootstrap(x))
    dump(report,out)
    print(report)


if __name__=='__main__':
    verify_all(Path(sys.argv[1]))
