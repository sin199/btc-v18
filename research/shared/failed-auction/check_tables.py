"""Independent aggregation, coverage, prior matching and resampling. Read only the frozen files."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from check_inputs import ROOT, M, utc, series

START = utc('2023-12-01')
END = utc('2026-12-01')
HOUR = 60*M
WEEK = HOUR*168
BENCH = ['up','down','push','fade','trend','counter','flow','P','F']


def check(record, **expected):
    for k,val in expected.items():
        got = getattr(record,k)
        if isinstance(val,str):
            assert got == val
        elif pd.isna(val):
            assert pd.isna(got)
        else:
            assert abs(got-val) < 1e-8, (k, got, val, record[:5])


def signs(g):
    return np.array([np.ones(len(g)),-np.ones(len(g)),g.s,-g.s,g.trend,-g.trend,
                     g.flow,g.P_side,g.F_side]).T


def decimals(g, direction, h=30):
    x, y = g.entry.values, g['exit'+str(h)].values
    change = direction*(y-x)
    gross = change*1.e4/x
    pay = direction*g['fund'+str(h)].values
    return change>0, gross, pay, np.stack([(gross-pay)-cost*(x+y)/x for cost in (7,15)])


def agg(r,g,side,h=30):
    win,gross,pay,net = decimals(g,side,h)
    mark = g['exit'+str(h)].values-g.entry.values
    base = (signs(g)*mark[:,None] > 0).sum(0)
    check(r,n=len(g), right=win.sum(),accuracy=win.mean(),gross=np.nanmean(gross),
          cross=g['cross'+str(h)].sum(),missing=np.isnan(mark).sum(),flat=(mark==0).sum(),
          anomaly=g.anomaly.sum(),funding=np.nanmean(pay),net_n=np.isfinite(net[0]).sum(),
          net=np.nanmean(net[0]),stress=np.nanmean(net[1]),**dict(zip(BENCH,base)))


def choose(g, r, select=True):
    col = r.rule+'_side'
    good = g.delay.eq(r.delay)
    if select:
        good &= g[r.rule].eq(1)
    if r.side:
        good &= g[col].eq(r.side)
    return g[good]


def raw(a,r):
    return a[r.rule+'_side'].to_numpy()


def test_tables(g, tables):
    for r in tables['summary'].itertuples():
        a = choose(g,r)
        if r.span=='clean':
            a = a[a.anomaly==0]
        elif r.span.startswith('Dec'):
            year = int(r.span[-4:])
            a = a[(a.t>=utc(f'{year}-12-01'))&(a.t<utc(f'{year+1}-12-01'))]
        elif r.span!='all':
            a = a[a.state==r.span]
        agg(r,a,raw(a,r),r.h)
    for r in tables['raw_reclaims'].itertuples():
        a=g[(g.delay==r.delay)&(g.back==1)&(g.strong==r.strong)&(g.repeat==r.repeat)]
        if r.side:
            a=a[a.s==-r.side]
        agg(r,a,-a.s.values)
    for r in tables['calendar'].itertuples():
        a=g[(g.delay==r.delay)&g[r.rule].eq(1)&g.month.eq(r.month)]
        side=raw(a,r)
        hits=decimals(a,side)[0]
        check(r,long_n=(side==1).sum(),long_right=((side==1)&hits).sum(),
              short_n=(side==-1).sum(),short_right=((side==-1)&hits).sum(),
              early=((side==a['first'])&(a.opportunity==1)).sum())
        agg(r,a,side)
    for r in tables['omissions'].itertuples():
        a=choose(g,r,False)
        if r.step=='filtered':
            a=a[a[r.rule+'_ok']==0]
        elif r.step=='cooldown':
            a=a[(a[r.rule+'_ok']==1)&a[r.rule].eq(0)]
        elif r.step=='sent':
            a=a[a[r.rule]==1]
        else:
            assert r.step=='all'
        side=raw(a,r)
        w=decimals(a,side)[0]
        pre=(a.opportunity==1)&(a['first']==side)
        check(r,n=len(a),right=w.sum(),early=pre.sum(),early_right=(pre&w).sum())
    for r in tables['lead'].itertuples():
        a=choose(g,r)
        side=raw(a,r)
        valid=(a.lead>=5)&a.late.eq(0)
        pre=(a['first']==side)&valid
        check(r,n=len(a),early=pre.sum(),wrong_first=((a['first']==-side)&valid).sum(),
              early_and_right=(pre&decimals(a,side)[0]).sum(),median=np.median(a.lead[pre]),
              late=a.late.sum(),no_touch=a['first'].eq(0).sum(),unknown=a['first'].eq(3).sum(),
              both=a['first'].eq(2).sum())
    for r in tables['same_clock'].itertuples():
        a=choose(g,r)
        ours=decimals(a,raw(a,r))[0]
        theirs=decimals(a,signs(a)[:,BENCH.index(r.rival)])[0]
        check(r,n=len(a),both=sum(ours&theirs),only_rule=sum(ours&~theirs),
              only_control=sum(theirs&~ours),neither=sum(~ours&~theirs))
    for r in tables['parts'].itertuples():
        other = 'S' if r.rule=='F' else 'F'
        a=choose(g,r)
        a=a[a[other]==int(r.subset=='shared')]
        check(r,disagreements=(a[other+'_side']!=raw(a,r)).sum())
        agg(r,a,raw(a,r))
    for r in tables['checks'].itertuples():
        a=g[(g.delay==1)&g[r.rule].eq(1)]
        side=raw(a,r)
        hit=decimals(a,side)[0]
        monthly = pd.DataFrame(dict(month=a.month,win=hit)).groupby('month').win.agg(['size','mean'])
        c=tables['intervals']
        actual=c[(c.rule==r.rule)&(c.side==0)&c.comparison.eq('same_time' if r.rule=='S' else 'paired_all')]
        check(r,n=len(a),mean_n=len(a)/36,months20=int(sum(monthly['size']>=20)),
              months_both=int(sum((monthly['size']>=20)&(monthly['mean']>=.7))),
              quantity=int(len(a)>=720),sides=int(min((side==s).sum() for s in (1,-1))>=100),
              direction=int(min(hit[side==s].mean() for s in (1,-1))>=.7),
              increment=int(actual[actual.delay==1].adj_low.item()>0),
              delayed=int(actual[actual.delay==5].delta.item()>0))


def wave_check(g, table):
    frames=pd.read_csv(ROOT/'valuation/waves.csv')
    times=frames.touch.values
    for r in table.itertuples():
        a=g[(g.delay==r.delay)&g[r.rule].eq(1)]
        actual=a.t.values+r.delay*M
        ix=np.searchsorted(times,actual+5*M)
        ok=np.r_[times,END+HOUR][ix] <= actual+30*M
        flags=np.zeros(len(times))
        flags[ix[ok]]=raw(a,r)[ok]
        assert np.count_nonzero(flags)==sum(ok)
        valid=frames.side.eq(r.move) if r.move else frames.side.ne(0)
        check(r,waves=valid.sum(),same=((frames.side==flags)&valid).sum(),
              opposite=((frames.side==-flags)&valid).sum(),missed=((flags==0)&valid).sum())


def timing_check(g,table,cache):
    p=series(cache,'perp')
    for r in table.itertuples():
        a=g[g[r.rule]==1]
        if r.side:
            a=a[raw(a,r)==r.side]
        d=raw(a,r)
        i=np.searchsorted(p[:,0],a.t.values+r.delay_sec*1000)-1
        j=i+30
        ok=(p[i,5]>0)&(p[j,5]>0)
        endpoints=np.array([d*(p[j,l]-p[i,k]) for l in (2,3) for k in (2,3)])
        low=(endpoints.min(0)>0)&ok
        high=(endpoints.max(0)>0)|~ok
        check(r,n=len(a),unknown=sum(~ok),certain=low.sum(),possible=high.sum(),lower=low.mean(),upper=high.mean())
    lock=pd.read_csv(ROOT/'anchor/timing.csv')
    np.testing.assert_array_equal(lock.t,g.loc[g.S==1,'t'])
    can=g[g.S_ok==0].copy()
    candidate=can.t.to_numpy()
    values=can[['S_side','F_side','s','state','range_bin']].to_numpy()
    slots=can.t.values//(6*HOUR)%4
    scores=np.maximum(can.F_short,can.F_long).to_numpy()
    usable=np.ones(len(can),bool)
    for a,t in zip(g[g.S==1].itertuples(),lock.itertuples()):
        good=(candidate>=a.t-180*24*HOUR)&(candidate<=a.t-HOUR)&usable
        good &= slots==a.t//(6*HOUR)%4
        good &= abs(scores-max(a.F_short,a.F_long))<=.02
        good &= (values==np.asarray([a.S_side,a.F_side,a.s,a.state,a.range_bin],dtype=object)).all(axis=1)
        assert t.side==a.S_side
        if good.any():
            best=candidate[good].max()
            assert best==t.control
            usable &= np.abs(candidate-best)>=HOUR
        else:
            assert t.control==0
    return lock


def reweight(r,ts,w,x,labels,seed):
    # Directly resample weekly count vectors. Keep zero-count weeks in the sampling frame.
    nweek=(END-START-1)//WEEK+1
    ix=(ts-START)//WEEK
    vals=np.column_stack([np.ones(len(ts),int),w,x]).astype(np.int64)
    matrix=np.zeros((nweek,vals.shape[1]),np.int64)
    np.add.at(matrix,ix,vals)
    rand=np.random.default_rng(seed)
    a=[]
    b=[]
    for _ in range(20):
        choices=rand.integers(0,nweek,size=(500,nweek))
        tally=matrix[choices].sum(axis=1)
        mask=tally[:,0]>0
        hits=tally[mask,1]
        a.extend(hits/tally[mask,0])
        b.extend((hits-tally[mask,2:].max(axis=1))/tally[mask,0])
    low,high=np.percentile(a,[2.5,97.5])
    al,dl,dh,ah=np.percentile(b,[1.25,2.5,97.5,98.75])
    controls=vals[:,2:].sum(0)
    n=len(ts)
    check(r,n=n,right=sum(w),accuracy=np.mean(w),low=low,high=high,best=labels[np.argmax(controls)],
          baseline_right=max(controls),delta=(sum(w)-max(controls))/n,draws=len(a),
          delta_low=dl,delta_high=dh,adj_low=al,adj_high=ah)


def intervals(g,tables,locks):
    for d in (1,5):
        block=g[g.delay==d].set_index('t',drop=False)
        for r in tables['intervals'].query('delay==@d').itertuples():
            a=choose(block,r)
            side=raw(a,r)
            w=decimals(a,side)[0]
            if r.comparison=='same_time':
                ref=BENCH if r.rule=='S' else BENCH[:7]
                x=(a.exit30-a.entry).to_numpy()[:,None]*signs(a)[:,:len(ref)]>0
                reweight(r,a.t.values,w,x,ref,261229)
                continue
            span=r.comparison.split('_')[1]
            pair=tables['pairs']
            detail=next(pair[(pair.delay==d)&(pair.side==r.side)&(pair.span==span)].itertuples())
            check(detail,unpaired=sum(a.control==0),unpaired_right=w[a.control==0].sum())
            a=a[a.control>0].reset_index(drop=True)
            y=block.loc[a.control].reset_index(drop=True)
            if span=='clean':
                mask=(a.anomaly+y.anomaly)==0
                a,y=a[mask],y[mask]
            w,mg,_,mn=decimals(a,-a.s.values)
            z,cg,_,cn=decimals(y,-y.s.values)
            check(detail,n=len(a),both=sum(w&z),only_rule=sum(w&~z),only_control=sum(~w&z),
                  neither=sum(~w&~z),matched_net=np.nanmean(mn[0]),control_net=np.nanmean(cn[0]),
                  matched_gross=np.nanmean(mg),control_gross=np.nanmean(cg))
            reweight(r,a.t.values,w,z,['single'],261229)
        for r in tables['timing'].query('delay==@d').itertuples():
            pair=locks[locks.side==r.side] if r.side else locks
            a=block.loc[pair[pair.control>0].t]
            o=block.loc[pair[pair.control>0].control]
            other=block.loc[pair[pair.control==0].t]
            w,_,_,n=decimals(a,a.S_side.values)
            u,_,_,z=decimals(o,o.S_side.values)
            v,_,_,y=decimals(other,other.S_side.values)
            check(r,pair_only=sum(w&~u),near_only=sum(u&~w),net=np.nanmean(n[0]),control_net=np.nanmean(z[0]),
                  unmatched=len(other),unmatched_right=v.sum(),unmatched_net=np.nanmean(y[0]))
            reweight(r,a.t.values,w,u,['near'],261230)


def run(cache):
    frozen=pd.read_csv(ROOT/'locked/decisions.csv.gz',float_precision='round_trip')
    x=pd.read_csv(ROOT/'valuation/prices.csv.gz')
    g=x.merge(frozen,on='t',validate='many_to_one')
    g['month']=pd.to_datetime(g.t,unit='ms').dt.strftime('%Y-%m')
    counts=dict(calendar=648,checks=2,intervals=24,lead=54,omissions=216,pairs=12,raw_reclaims=24,
                same_clock=96,summary=492,waves=54,bounds=12,parts=24,timing=6)
    tables={key:pd.read_csv(ROOT/('timing' if key in ('bounds','parts','timing') else 'stats')/
                            (key+'.csv')) for key in counts}
    assert {k:len(v) for k,v in tables.items()}==counts
    test_tables(g,tables)
    wave_check(g,tables['waves'])
    controls=timing_check(frozen,tables['bounds'],cache)
    intervals(g,tables,controls)
    return dict(tables=counts,rows=sum(counts.values()),timing_pairs=int((controls.control>0).sum()),
                weeks=(END-START-1)//WEEK+1,reps=10000)


if __name__=='__main__':
    assert __debug__
    info=run(Path(sys.argv[1]))
    with Path(sys.argv[2]).open('x') as f:
        print(json.dumps(info,indent=2,sort_keys=True),file=f)
    print(info)
