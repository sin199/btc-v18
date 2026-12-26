"""Use the locked projections with raw, separately timestamped fills at receipt."""
from pathlib import Path
import subprocess
import sys
import numpy as np
import pandas as pd
from anchor import CUT, DAY
from events import ZIP
from market import read, MIN, ROOT, STOP
from receipt import collect
from receipt_report import grids, parted, summarize, tests, BENCH, METHODS
from reconcile import Individual, TAGS
from report import coverage, lead,score,stats

WEEKS=(STOP-CUT+7*DAY-1)//(7*DAY)
RULES=(*METHODS,*TAGS)


def base():
    g=grids()
    b=pd.read_csv(ROOT/'reconciled/lock.csv.gz')
    assert np.array_equal(g.t,b.t) and np.array_equal(-g.s,b.side)
    for tag in TAGS:
        g[tag]=b[tag]
        g[tag+'_ok']=b[tag+'_ok']
        g[tag+'_side']=b.side
    return g


def draw(seed):
    choices=np.random.default_rng(seed).integers(WEEKS,size=(10000,WEEKS))
    return np.array([np.bincount(c,minlength=WEEKS) for c in choices])


def delivery(g, prices, src):
    """Entry-only then endpoint shift on exactly the same usable observations."""
    out=[]
    weights=draw(261232)
    a=prices[prices.delay==15].reset_index(drop=True)
    b=prices[prices.delay==89].reset_index(drop=True)
    assert np.array_equal(a.t,g.t) and np.array_equal(b.t,g.t)
    complete=a[['entry','exit']].notna().all(axis=1) & b[['entry','exit']].notna().all(axis=1)
    for label in RULES:
        side=g[label+'_side'].values
        mask=(g[label]==1).values
        for group in (0,1,-1):
            selected=mask if not group else mask&(side==group)
            good=(selected&complete).to_numpy()
            part=g.loc[good]
            row=dict(feed=src,rule=label,side=group,n=int(selected.sum()),paired=len(part))
            if not len(part):
                out.append(row)
                continue
            hit1=((a.exit-a.entry).to_numpy()*side>0)[good].astype(int)
            mid=((a.exit-b.entry).to_numpy()*side>0)[good].astype(int)
            hit2=((b.exit-b.entry).to_numpy()*side>0)[good].astype(int)
            change=hit2-hit1
            week=(part.t-CUT)//(7*DAY)
            n=weights@np.bincount(week,minlength=WEEKS)
            diff=weights@np.bincount(week,weights=change,minlength=WEEKS)
            low,high=np.quantile(diff[n>0]/n[n>0],[.025,.975])
            row.update(at15=hit1.sum(),only_entry_moved=mid.sum(),at89=hit2.sum(),entry_net=(mid-hit1).sum(),
                       exit_net=(hit2-mid).sum(),gain=(change==1).sum(),loss=(change==-1).sum(),
                       diff=change.mean(),low=low,high=high,
                       avg_adverse_entry_bp=np.mean((side*(b.entry/a.entry-1)*1.e4)[good]))
            out.append(row)
    return pd.DataFrame(out)


def tables(g,arrival):
    ag=pd.read_csv(ROOT/'arrival/arrival.csv.gz')
    lag=pd.concat([delivery(g,ag,'aggregate'),delivery(g,arrival,'individual')],ignore_index=True)
    m=pd.read_csv(ROOT/'valuation/prices.csv.gz')
    waves=pd.read_csv(ROOT/'valuation/waves.csv')
    waves=waves[waves.anchor>=CUT]
    switch=pd.read_csv(ROOT/'reconciled/switch.csv')
    draws=draw(261231)
    results,calendar,move,leads,misses,splits,change,slip=[],[],[],[],[],[],[],[]
    for name in RULES:
        schedule=g[g[name]==1]
        assert (schedule.t.diff().dropna()>=60*MIN).all()
        for d in (15,89):
            p=arrival[arrival.delay==d].reset_index(drop=True)
            q=ag[ag.delay==d].reset_index(drop=True)
            assert np.array_equal(p.t,g.t) and np.array_equal(q.t,g.t)
            ref=[1,-1,-g.s,g.s,g.P_side,g.F_side,g.S_side]
            side=g[name+'_side']
            data=p.assign(side=side,month=g.month,hit=(p.sign*side>0).astype(int),
                          other=(q.sign*side>0).astype(int),
                          **{k+'_hit':(v*p.sign>0).astype(int) for k,v in zip(BENCH,ref)})
            sample=data[g[name]==1]
            for s,z in parted(sample):
                key=dict(rule=name,delay_sec=d,side=s)
                row=dict(**key,**summarize(z))
                if len(z):
                    row.update(tests(z,draws))
                row.update(agg_same_times=z.other.sum(),raw_only=((z.hit==1)&(z.other==0)).sum(),
                           agg_only=((z.hit==0)&(z.other==1)).sum())
                results.append(row)
            for month in sorted(g.month.unique()):
                y=sample[sample.month==month]
                calendar.append(dict(rule=name,delay_sec=d,month=month,n=len(y),right=y.hit.sum(),
                                     accuracy=y.hit.mean(),long_n=(y.side>0).sum(),short_n=(y.side<0).sum(),
                                     long_right=y.loc[y.side>0,'hit'].sum(),short_right=y.loc[y.side<0,'hit'].sum()))
            if name in TAGS:
                for subset in ['both','new','old']:
                    z=data[switch[name]==subset]
                    for s,a in parted(z):
                        splits.append(dict(rule=name,delay_sec=d,subset=subset,side=s,n=len(a),
                                           raw_right=a.hit.sum(),agg_right=a.other.sum(),
                                           raw_unknown=(a.entry.isna()|a.exit.isna()).sum(),
                                           agg_unknown=(q.loc[a.index,'entry'].isna()|q.loc[a.index,'exit'].isna()).sum()))
            if name in ('FA01','S','X','BX'):
                sub=schedule.merge(p,on='t')
                sub=sub.merge(q,on='t',suffixes=('_raw','_agg'))
                px=sub[['entry_raw','entry_agg','exit_raw','exit_agg']]
                ok=px.dropna()
                slip.append(dict(rule=name,delay_sec=d,issued=len(sub),paired=len(ok),
                                  entry_diff=(ok.entry_raw!=ok.entry_agg).sum(),
                                  exit_diff=(ok.exit_raw!=ok.exit_agg).sum(),
                                  mean_abs_bp=abs(ok.entry_raw/ok.entry_agg-1).mean()*10000))
        if name not in TAGS:
            continue
        for d in (1,5):
            pool=g.merge(m[m.delay==d],on='t',validate='one_to_one')
            f=score(pool.assign(side=pool[name+'_side']),30)
            kept=f[f[name]==1]
            for s,z in parted(kept):
                leads.append(dict(rule=name,delay_min=d,side=s,**lead(z),right=z.won.sum()))
            for row in coverage(kept,waves,d):
                move.append(dict(rule=name,delay_min=d,**row))
            for stage,cond in [('sent',f[name]==1),('filtered',f[name+'_ok']==0),
                               ('cooldown',(f[name+'_ok']==1)&(f[name]==0))]:
                z=f[cond]
                misses.append(dict(rule=name,delay_min=d,step=stage,**stats(z)))
        for cause,n in switch[name+'_cause'].value_counts().sort_index().items():
            change.append(dict(rule=name,cause=cause,n=n))
    r=pd.DataFrame(results)
    criteria=[]
    for name in RULES:
        z=r[r.rule==name]
        criteria.append(dict(rule=name,n=z.n.max(),long_n=z[z.side==1].n.max(),short_n=z[z.side==-1].n.max(),
                             quantity=z.n.max()>=240,sides=z.n.min()>=100,
                             direction=z.accuracy.notna().all() and (z.accuracy>=.70).all()))
    return dict(summary=r,latency=lag,calendar=pd.DataFrame(calendar),lead=pd.DataFrame(leads),
                waves=pd.DataFrame(move),omissions=pd.DataFrame(misses),overlap=pd.DataFrame(splits),
                transitions=pd.DataFrame(change),prices=pd.DataFrame(slip),checks=pd.DataFrame(criteria))


def run(cache,folder,out):
    for f in ('OUTSIDE','RAW-LOCK','REPLAY','DELIVERY','INDIVIDUAL','RELABEL'):
        subprocess.run(['sha256sum','--quiet','-c',f+'.sha256'],cwd=ROOT,check=True)
    g=base()
    quotes,arrival=collect(g,Individual(folder),*(read(cache,k) for k in ['perp','mark','fee']))
    result=tables(g,arrival)
    out.mkdir(exist_ok=False)
    quotes.to_csv(out/'neighbors.csv.gz',index=False,compression=ZIP)
    arrival.to_csv(out/'arrival.csv.gz',index=False,compression=ZIP)
    for name,frame in result.items():
        frame.to_csv(out/(name+'.csv'),index=False)
    print(quotes.reason.value_counts().to_string())
    print(result['summary'].query('side==0')[['rule','delay_sec','n','right','accuracy','unknown','net']].to_string(index=False))


if __name__=='__main__':
    assert __debug__
    run(*map(Path,sys.argv[1:]))
