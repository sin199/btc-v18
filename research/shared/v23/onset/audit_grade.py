"""Verify the delivery clock, net returns, matching and summaries from independent scans."""
import argparse
from pathlib import Path
from feed import HERE, PREV, STEP, D, WINDOWS, SIDES, verify, check, pinned, np, pd, bars, minute
from audit_fit import scan
from audit_outcomes import rates, SLOT, legacy, read


def sim(values,i,t,s,funding):
    _,_,leg=legacy['audit_path'](values,i,s,t)
    move=s*(values[i+12,4]-values[i+2,1])>0
    if not leg:
        return (False,False,move,np.nan,np.nan,np.nan,np.nan)
    entry,end,price,reason=leg
    gross=price/entry-1
    charge=sum(s*funding[u]*10000/entry for u in range(((t+STEP)//SLOT+1)*SLOT,end+1,SLOT))
    net=s*gross*10000.001-7*(2+gross)
    stress=s*gross*10000.005-15*(2+gross)
    return (True,reason in ('open_target','target'),move,net,net-charge,stress,stress-charge)


def matched(g,test):
    lo,hi=WINDOWS[g.window.iat[0]]
    count=(hi-lo+6)//7
    matrix=np.zeros((count,3))
    weeks=(g.i.values//D-lo)//7
    for week in range(count):
        for s in SIDES:
            index=(weeks==week)&(g['all'].values==s)
            if not index.any():
                continue
            retained=index&(g['select'].values!=0)
            is_hit=g.eligible15.values==s
            matrix[week]+=[retained.sum(),(is_hit&retained).sum(),
                           retained.sum()*(is_hit&index).sum()/index.sum()]
    np.testing.assert_allclose(matrix.sum(0),[test.kept,test.hits,test.expected],atol=1e-10,rtol=0)
    sample=np.random.default_rng(2303).integers(count,size=(10000,count))
    freq=np.zeros_like(sample)
    for col in sample.T:
        freq[np.arange(10000),col]+=1
    n,hit,expected=(freq@matrix).T
    edge=(hit-expected)/n
    a=.00625 if g.window.iat[0]=='C' else .025
    np.testing.assert_allclose(np.percentile(edge,[100*a,100*(1-a)]),[test.low,test.high],rtol=0,atol=1e-11)


def reasons(g,table):
    for r in table.itertuples():
        q=g[g['select'].ne(0)==(r.action=='kept')]
        early=q.first25.between(0,10)
        late=q.first25>=11
        agree=late&q.touch.ne(0)
        counts=[sum(q.first25<0),sum(early),sum(late&~agree),sum(agree&q.close_side.eq(0)),
                sum(agree&(q.close_side==-q.touch)),sum(q.initial15!=q.eligible15),sum(q.eligible15!=0)]
        assert counts==[r.no_touch,r.early,r.ambiguous,r.no_close,r.opposite,r.repriced,r.valid]
        assert sum(counts)==r.n and r.correct==sum(q['all']==q.eligible15)


def audit(g,ticks,values,funding,table):
    ids=g.j.values
    for delay,offset in [(15,1),(89,2)]:
        a=scan(ticks,ids,0,delay)
        b=scan(ticks,ids,offset,delay)
        if delay==15:
            for keys,got in [(['first25','touch','close_side','first35'],a),
                             (['minute25','minute_touch','minute_sign','minute35'],b)]:
                np.testing.assert_array_equal(g[keys],np.stack(got[1:],axis=1))
        for key,z in [('initial',a[0]),('later',b[0]),('eligible',a[0]*(a[0]==b[0]))]:
            np.testing.assert_array_equal(g[key+str(delay)],z)
    endpoints=g.j+g.first35
    for s in SIDES:
        pending=set(g.index[g.eligible15==s])
        while pending:
            start=min(endpoints.at[ix] for ix in pending)
            chosen={ix for ix in pending if endpoints.at[ix]<=start+6}
            assert all(g.at[ix,'cluster']==start*s for ix in chosen)
            pending-=chosen
    assert g.loc[g.eligible15==0,'cluster'].eq(0).all()
    names=['fill','target','right60','net','funded','stress','stress_funded']
    legs={(r.j,s):sim(values,r.j,r.t,s,funding) for r in g.itertuples() for s in SIDES}
    for r in table.itertuples():
        chosen=g[r.rule].ne(0)
        if r.scope=='same':
            chosen &= g['select'].ne(0)
        possible=g.eligible15.ne(0)
        if r.side:
            chosen &= g[r.rule].eq(r.side)
            possible &= g.eligible15.eq(r.side)
        eligible=chosen & g.eligible15.ne(0)
        hits=chosen & (g[r.rule]==g.eligible15)
        allwaves=set(g.cluster[possible])
        saved=set(g.cluster[hits])
        assert (r.n,r.eligible,r.hit,r.other,r.wrong)==(chosen.sum(),eligible.sum(),hits.sum(),
                                                      (chosen&~eligible).sum(),(eligible&~hits).sum())
        assert r.initial==sum(chosen&(g[r.rule]==g.initial15))
        assert r.hit89==sum(chosen&(g[r.rule]==g.eligible89)) and r.hit90==0
        assert (r.waves,r.missed_waves)==(len(saved),len(allwaves-saved))
        assert r.possible==possible.sum() and r.missed==possible.sum()-hits.sum()
        subset=pd.DataFrame([legs[j,s] for j,s in zip(g.j[chosen],g.loc[chosen,r.rule])],columns=names)
        if not chosen.any():
            assert r.fills==0 and np.isnan(r.funded)
            continue
        assert (r.fills,r.joint,r.right60)==(subset['fill'].sum(),(subset.target.values&hits[chosen].values).sum(),subset.right60.sum())
        for col in names[3:]:
            np.testing.assert_allclose(getattr(r,col),subset[col].mean(),atol=1e-7,rtol=0,equal_nan=True)
        np.testing.assert_allclose(r.per_alert,subset.funded.fillna(0.).mean(),atol=1e-7,rtol=0)
    return len(legs)


def run(out):
    pinned()
    for item in ['FEED','WEIGHTS','CALLS','RESULTS']:
        verify(item)
    check('RATES')
    check('RESULTS')
    calls=read(HERE/'forecasts/calls.csv')
    df=read(HERE/'results/events.csv.gz')
    order=lambda x:x.sort_values(['venue','t']).reset_index(drop=True)
    pd.testing.assert_frame_equal(order(calls),order(df[calls.columns]))
    summary=read(HERE/'results/summary.csv')
    pairs=read(HERE/'results/paired.csv')
    parts=read(HERE/'reasons.csv')
    rows=[]
    for k,f in df.groupby('venue'):
        b=bars(k)
        ticks=minute(k,b)
        funding=rates(k,b)
        for (y,w),g in f.groupby(['year','window']):
            sub=lambda a:a[(a.venue==k)&(a.year==y)&(a.window==w)]
            np.testing.assert_array_equal(b.t.values[g.j],g.t)
            count=audit(g,ticks,b.values,funding,sub(summary))
            matched(g,sub(pairs).iloc[0])
            reasons(g,sub(parts))
            rows.append(dict(venue=k,year=y,window=w,records=len(g),legs=count,
                             summary_rows=len(sub(summary)),paired=1))
    checks=pd.DataFrame(rows)
    assert checks.records.sum()==3068 and checks.summary_rows.sum()==len(summary)==630
    checks.to_csv(out,index=False,mode='x')
    print(checks.sum(numeric_only=True).drop('year'))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    run(p.parse_args().out)
