"""Check original data, all decisions and ledger rows by a separate scalar implementation."""
import argparse
from pathlib import Path

from balance import (HERE, BASE, BASIS, D, H, STEP, RULES, SIDES, guard, check,
                     verify, tape, np, pd)
from verify_basis import event, legacy
from scipy.stats import mannwhitneyu

SLOT=28800000
ROOT=HERE.parents[2]


def read(p):
    return pd.read_csv(p,float_precision='round_trip')


def rates(k,b):
    trace=read(HERE/'funding/sources.csv')
    records=read(HERE/'funding/archive.csv')
    assert len(trace)==41 and trace.response_sha256.str.fullmatch('[a-f0-9]{64}').all()
    assert (trace.query("venue=='bn'").eval('official_sha256 == response_sha256')).all()
    assert trace.set_index(['venue','month']).rows.to_dict()==records.groupby(['venue','month']).size().to_dict()
    values={}
    mark=dict(zip(b.t,b.close))
    if k=='okx':
        z=np.fromfile(ROOT/'okx.bin',dtype='<f8').reshape(-1,9)
        mark.update(dict(zip(z[:,0].astype(int)+STEP,z[:,-1])))
    for r in records[records.venue==k].itertuples():
        assert abs(r.stamp-r.time_ms)<=1000 and r.stamp%SLOT==0 and r.stamp not in values
        values[r.stamp]=r.rate
    new=read(ROOT/'codex-b/data'/f'{k}-funding.csv')
    tail=read(ROOT/'codex-b/versions/last-funding.csv')
    overlap=0
    for r in pd.concat([new,tail[tail.venue==k]]).itertuples():
        t=round(r.ts_ms/SLOT)*SLOT
        if t in values:
            assert abs(values[t]-r.rate)<1e-12
            overlap+=1
        values[t]=r.rate
        if not pd.isna(r.mark):
            mark[t]=r.mark
    assert overlap=={'bn':51,'okx':46}[k]
    return {t:v*mark[t] for t,v in values.items() if t in mark}


def old_checks(ledger):
    for w,filename,signature in [('A','results/primary.csv.gz','RESULTS'),
                                 ('B','forward90/results/ledger.csv.gz','FOLLOW_RESULTS')]:
        verify(signature+'.sha256')
        prev=read(BASIS/filename)
        names=['price','v23','hour','long','short']
        cols=['venue','t','rule']
        same=['side','hit15','hit89','hit90','state15','status','right60','net','stress','joint']
        a=prev[prev.rule.isin(names)].set_index(cols)[same].sort_index()
        b=ledger[(ledger.window==w)&ledger.rule.isin(names)].set_index(cols)[same].sort_index()
        pd.testing.assert_frame_equal(a,b,atol=1e-9,rtol=0)


def intervals(g,truth,rec):
    # Generate multiplicities independently, allowing an incomplete final block.
    starts=np.random.default_rng(2360).integers(0,180,size=(10000,26))
    count=np.zeros((10000,180),dtype='int16')
    for j in range(180):
        count[np.arange(10000),(starts[:,j//7]+j%7)%180]+=1
    out=[]
    gain=(g.rolling60.values==truth).astype(int)-(g.price.values==truth).astype(int)
    for s in SIDES:
        days=g.i.values[truth==s]//288-455
        wins=np.zeros(180)
        totals=np.zeros(180)
        np.add.at(wins,days,gain[truth==s])
        np.add.at(totals,days,1)
        out.append((count@wins)/(count@totals))
    ci=np.quantile((out[0]+out[1])/2,[.00625,.99375])
    np.testing.assert_allclose(ci,[rec.low,rec.high],atol=1e-12,rtol=0)


def assignments(x,g,k,minutes):
    truth={}
    endpoints={}
    for r in g.itertuples():
        i=r.i
        truth[i]=[event(x,i,k,minutes,d) for d in (15,89,90)]
        if truth[i][0]:
            dist=np.abs(x[i+1:i+13,4]-x[i,4])
            step=np.flatnonzero(dist>=x[i,4]*.0035-1e-8)[0]+1
            endpoints[i]=i+step
    clusters={i:0 for i in truth}
    for side in SIDES:
        pending={i for i in endpoints if truth[i][0]==side}
        while pending:
            first=min(endpoints[i] for i in pending)
            members={i for i in pending if endpoints[i]<=first+6}
            for i in members:
                clusters[i]=side*first
            pending-=members
    return truth,clusters


def verify_legs(x,legs,truth,clusters,funding,signals):
    crossings=0
    for r in legs.itertuples(index=False):
        i,s=r.i,r.side
        assert signals.at[i,r.rule]==s and r.t==x[i,0]
        assert (r.state15=='eligible')==bool(truth[i][0]) and r.cluster==clusters[i]
        assert [r.hit15,r.hit89,r.hit90]==[s==a for a in truth[i]]
        assert r.right60==bool(s*(x[i+H,4]-x[i+2,1])>0)
        status,_,trade=legacy['audit_path'](x,i,s,r.t)
        assert r.status==status and r.fill==bool(trade)
        if not trade:
            assert not r.target and not r.joint
            assert np.isnan([r.net,r.funded,r.stress,r.stress_funded]).all()
            continue
        entry,end,exit_px,why=trade
        assert entry==r.entry and abs(exit_px-r.exit)<1e-8 and why==r.exit_kind
        assert r.target==(why in ('target','open_target')) and r.joint==(r.target and r.hit15)
        slots=range(((r.t+STEP)//SLOT+1)*SLOT,end+1,SLOT)
        crossings+=len(slots)
        charge=sum(s*funding[t]*1e4/entry for t in slots)
        diff=exit_px/entry-1
        for net,adjusted,scale,fee in [(r.net,r.funded,10000.001,7),(r.stress,r.stress_funded,10000.005,15)]:
            expected=s*diff*scale-fee*(2+diff)
            assert abs(expected-net)<1e-7 and abs(expected-charge-adjusted)<1e-7
    return crossings


def run(out):
    guard()
    for tag in ('CALLS','MINUTES','RATES','RESULTS'):
        check(tag)
    verify('FOLLOW_PRICES.sha256')
    forecast=read(HERE/'forecasts/calls.csv')
    ledger=read(HERE/'results/ledger.csv.gz')
    pairs=read(HERE/'results/pairs.csv')
    summary=read(HERE/'results/summary.csv')
    attribution=read(HERE/'attribution.csv')
    old_checks(ledger)
    folders=[BASE/'frequency/prices',BASIS/'forward90/prices',HERE/'minutes']
    minutes={key:bars for p in folders for key,bars in read(p/'bars.csv').groupby(['venue','parent'])}
    audit=[]
    for (y,k),f in forecast.groupby(['year','venue']):
        b=tape(y,k)
        x=b.to_numpy()
        funding=rates(k,b)
        for w,g in f.groupby('window'):
            sub=lambda df:df[(df.year==y)&(df.venue==k)&(df.window==w)]
            legs=sub(ledger)
            assert len(legs)==len(g)*len(RULES) and not legs.duplicated(['i','rule']).any()
            truth,cluster=assignments(x,g,k,minutes)
            stamps=verify_legs(x,legs,truth,cluster,funding,g.set_index('i'))
            actual=np.array([truth[i][0] for i in g.i])
            correct=g.price.values==actual
            avg=lambda z:sum(z[actual==s].mean() for s in SIDES)*.5
            for r in sub(pairs).itertuples():
                val=g[r.rule].values==actual
                assert r.rescued==(val&~correct).sum() and r.lost==(correct&~val).sum()
                assert abs(avg(val)-r.balanced)<1e-12 and abs(avg(val)-avg(correct)-r.delta_balanced)<1e-12
                if np.isfinite(r.auc):
                    col={'rolling60':'rolling_offset','prior':'prior_offset','fixed60':'fixed_offset'}.get(r.rule)
                    score=g.score-(g[col] if col else 0)
                    u=mannwhitneyu(score[actual==1],score[actual==-1]).statistic
                    assert abs(u/(r.up*r.down)-r.auc)<1e-12
                if r.rule=='rolling60' and w=='C':
                    intervals(g,actual,r)
            for r in sub(summary).itertuples():
                h=legs[legs.rule==r.rule]
                possible={v for v in cluster.values() if v and (not r.side or np.sign(v)==r.side)}
                if r.side:
                    h=h[h.side==r.side]
                got=set(h.loc[h.hit15,'cluster'])
                assert (r.alerts,r.hit,r.hit89,r.hit90,r.joint,r.fills)==(len(h),h.hit15.sum(),h.hit89.sum(),0,h.joint.sum(),h['fill'].sum())
                assert (r.hit_waves,r.possible_waves,r.missed_waves)==(len(got),len(possible),len(possible-got))
                for col in ['net','funded','stress','stress_funded']:
                    np.testing.assert_allclose(getattr(r,col),h[col].mean(),atol=1e-10,equal_nan=True)
            # Expected net gain under same-week, same-source-side rotations.
            attr=sub(attribution).iloc[0]
            expected=0.
            bucket=(g.day-{'A':275,'B':365,'C':455}[w])//7
            for _,part in g.groupby([bucket,'price']):
                delta=sum(-r.price*truth[r.i][0] for r in part.itertuples())
                expected+=delta*part.price.ne(part.rolling60).mean()
            assert abs(expected-attr.expected)<1e-10 and attr.actual==(actual==g.rolling60).sum()-correct.sum()
            audit.append(dict(window=w,year=y,venue=k,n=len(g),paths=len(legs),settlement_rows=stamps))
    table=pd.DataFrame(audit)
    table.to_csv(out,index=False,mode='x')
    print(table.groupby('window').sum(numeric_only=True)[['n','paths','settlement_rows']])


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    run(p.parse_args().out)
