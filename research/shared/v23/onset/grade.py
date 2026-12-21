"""Outcome stage only. Compare forecast changes and silence on the very same calls."""
import argparse
from pathlib import Path
from feed import HERE, PREV, D, SCALE, WINDOWS, SIDES, np, pd, verify, pinned, check, bars, minute, usable
from learn import METHODS, REF, read
from label import persistent
from scipy.stats import rankdata

GROUP=['venue','year','window']
KEY=['venue','t']


def events(g,ticks):
    g=g.copy().reset_index(drop=True)
    j=g.j.to_numpy()
    for delay in (15,89):
        both,before,after=persistent(ticks,j,delay)
        g[f'eligible{delay}']=both
        g[f'initial{delay}']=before[0]
        g[f'later{delay}']=after[0]
        if delay==15:
            g['first25'],g['touch'],g['close_side'],g['first35']=before[1:]
            g['minute25'],g['minute_touch'],g['minute_sign'],g['minute35']=after[1:]
            g['t_close']=ticks[5*j+4,3]/SCALE
            g['at_one']=ticks[5*j+6,0]/SCALE
            g['at_two']=ticks[5*j+7,0]/SCALE
    g['cluster']=0
    end=g.j+g.first35
    for s in SIDES:
        first=-100
        for ix,at in end[g.eligible15==s].sort_values().items():
            if at-first>6:
                first=at
            g.loc[ix,'cluster']=s*first
    return g


def paired(g):
    n=(WINDOWS[g.window.iat[0]][1]-WINDOWS[g.window.iat[0]][0]+6)//7
    week=(g.i//D-WINDOWS[g.window.iat[0]][0])//7
    keep=g['select'].ne(0)
    ok=g['all'].eq(g.eligible15)
    strata=keep.groupby([week,g['all']])
    weights=strata.transform('mean')
    daily=np.zeros((n,3))
    np.add.at(daily,week,np.column_stack([keep,keep&ok,weights*ok]))
    size,hits,expected=daily.sum(axis=0)
    draws=np.random.default_rng(2303).integers(0,n,(10000,n))
    total,actual,control=daily[draws].sum(1).T
    assert total.min()>0
    tail=.025/4 if g.window.iat[0]=='C' else .025
    lo,hi=np.quantile((actual-control)/total,[tail,1-tail])
    good=g.eligible15.ne(0)
    def auc(score):
        pos=int(good.sum())
        return (rankdata(score)[good].sum()-pos*(pos+1)/2)/(pos*(len(g)-pos))
    return dict(n=len(g),kept=int(size),eligible=int(good.sum()),retained=int(sum(keep&good)),
                hits=int(hits),expected=expected,actual_rate=hits/size,expected_rate=expected/size,
                delta=(hits-expected)/size,level=1-2*tail,low=lo,high=hi,
                eligible_auc=auc(1-g.other),score_auc=auc(np.maximum(g.up,g.down)))


def report(g,legs,name):
    choice=g['select']!=0
    direction=g[name].to_numpy()
    table=g[KEY+['j','cluster','eligible15','initial15','eligible89']].copy()
    table['side']=direction
    table['keep']=choice
    table=table.merge(legs,on=KEY+['side'],how='left',validate='1:1')
    assert table.loc[table.side.ne(0),'status'].notna().all()
    table['hit']=table.eligible15.eq(table.side)&table.side.ne(0)
    for scope in (['all'] if name=='select' else ['all','same']):
        sub=table[table.side.ne(0)] if scope=='all' else table[table.keep]
        for s in (0,1,-1):
            opp=table[table.eligible15.ne(0)] if not s else table[table.eligible15.eq(s)]
            a=sub if not s else sub[sub.side==s]
            universe=set(opp.cluster)
            saved=set(a.loc[a.hit,'cluster'])
            assert 0 not in saved and saved<=universe
            eligible=a.eligible15.ne(0)
            correct=a.hit.sum()
            yield dict(rule=name,scope=scope,side=s,n=len(a),hit=correct,rate=a.hit.mean(),
                eligible=eligible.sum(),other=(~eligible).sum(),wrong=eligible.sum()-correct,
                conditional=a.loc[eligible,'hit'].mean(),possible=len(opp),missed=len(opp)-correct,
                waves=len(saved),possible_waves=len(universe),missed_waves=len(universe-saved),
                initial=a.initial15.eq(a.side).sum(),hit89=a.eligible89.eq(a.side).sum(),hit90=0,
                right60=a.right60.sum(),fills=a['fill'].sum(),joint=(a.hit & a.target.eq(True)).sum(),
                net=a.net.mean(),funded=a.funded.mean(),stress=a.stress.mean(),
                stress_funded=a.stress_funded.mean(),per_alert=a.funded.fillna(0.).mean())


def run(out):
    pinned()
    for name in ['FEED','WEIGHTS','CALLS']:
        verify(name)
    check('RESULTS')
    check('RATES')
    df=read(HERE/'forecasts/calls.csv')
    prev=read(PREV/'results/ledger.csv.gz')
    # Both counterfactuals from the existing ledger. No model-dependent fill assumptions.
    cols=KEY+['side','status','fill','target','exit_kind','entry','exit','right60','net','stress','funded','stress_funded']
    legs=prev[prev.rule.isin(['long','short'])][cols]
    assert len(legs)==2*len(df) and not legs.duplicated(KEY+['side']).any()
    grouped,rows,tests=[],[],[]
    for k,part in df.groupby('venue'):
        b=bars(k)
        ticks=minute(k,b)
        assert usable(k,b)[part.j].all()
        for (y,w),g in part.groupby(['year','window']):
            q=events(g,ticks)
            meta=dict(venue=k,year=y,window=w,calendar_year=y+int(w!='A'))
            grouped.append(q)
            tests.append(dict(**meta,**paired(q)))
            for name in METHODS:
                rows.extend(dict(**meta,**r) for r in report(q,legs,name))
    events_table=pd.concat(grouped,ignore_index=True)
    base=prev[prev.rule.eq('price')].set_index(KEY)
    anchor=events_table.set_index(KEY).loc[base.index]
    for d in (15,89):
        expected=np.where(base[f'state{d}']=='eligible',base.side35,0)
        np.testing.assert_array_equal(anchor[f'initial{d}'],expected)
    out.mkdir(parents=True,exist_ok=False)
    events_table.to_csv(out/'events.csv.gz',index=False,compression={'method':'gzip','mtime':0})
    pd.DataFrame(rows).to_csv(out/'summary.csv',index=False)
    pairs=pd.DataFrame(tests)
    pairs.to_csv(out/'paired.csv',index=False)
    print(pairs[pairs.window=='C'].round(4).to_string(index=False))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    run(p.parse_args().out)
