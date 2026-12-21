"""Score each rule at identical timestamps with the original pre-wave labels."""
import argparse
from pathlib import Path

from model_basis import HERE, BASE, RULES, END, H, D, SIDES, check, verify, required, np, pd, outcomes
from cadence import data
from judge import path, funding_cache, read_market

KEYS=['year','venue','i','t']
CONTROLS=['price','v23','hour','early','long','short']


def build_paths(year,venue,decisions):
    bars=data(year,venue)
    labels=outcomes(bars)
    funding=funding_cache(*read_market(venue)) if year==2026 else None
    rows=[]
    for r in decisions.itertuples(index=False):
        diff=bars.close.iat[r.i+H]-bars.open.iat[r.i+2]
        for side in SIDES:
            leg=path(side,r.i,r.t,bars,labels,funding)
            rows.append(dict(year=year,venue=venue,i=r.i,t=r.t,side=side,**leg,right60=side*diff>0))
    # Earlier years have no funding records. Keep those columns numeric and missing.
    return pd.DataFrame(rows).astype({"funded":float,"stress_funded":float})


def joined(signals,ledger,paths):
    keep=KEYS+['original','side35','state15','state89','state90','cluster','first35','lower_ms']
    base=ledger[keep].merge(signals[KEYS+['original',*RULES]],on=KEYS+['original'],validate='1:1')
    assert len(base)==len(signals)==len(ledger) and ledger.valid.all()
    assert np.array_equal(base.v23,ledger.side)
    long=base.melt(id_vars=keep,value_vars=list(RULES),var_name='rule',value_name='side')
    merged=long.merge(paths,on=KEYS+['side'],validate='m:1')
    assert len(merged)==len(signals)*len(RULES)
    for delay in (15,89,90):
        merged['hit'+str(delay)]=merged['state'+str(delay)].eq('eligible') & merged.side.eq(merged.side35)
    merged['joint']=merged.hit15 & merged.target
    baseline=merged[merged.rule=='v23'].sort_values(KEYS)
    for name in ['hit15','hit89','hit90','joint','fill','right60','status']:
        np.testing.assert_array_equal(baseline[name],ledger[name])
    for name in ['net','funded','stress','stress_funded']:
        np.testing.assert_allclose(baseline[name],ledger[name],atol=1.e-8,rtol=0,equal_nan=True)
    return merged


def summarize(group, universe):
    total=len(group)
    eligible=group.state15.eq('eligible')
    correct=group.hit15
    possible=universe[universe.state15=='eligible']
    captured=group.loc[correct,'cluster'].nunique()
    assert not group.loc[correct,'cluster'].eq(0).any()
    return dict(alerts=total,hit=int(correct.sum()),early_rate=correct.mean(),
                eligible=int(eligible.sum()),wrong=int((eligible&~correct).sum()),
                direction=correct[eligible].mean(),right60=int(group.right60.sum()),
                hit89=int(group.hit89.sum()),hit90=int(group.hit90.sum()),
                uncertain=int(group.state15.eq('unclear').sum()),
                eligible_windows=len(possible),missed_windows=len(possible)-int(correct.sum()),
                hit_waves=captured,possible_waves=possible.cluster.nunique(),
                missed_waves=possible.cluster.nunique()-captured,
                fills=int(group['fill'].sum()),joint=int(group.joint.sum()),
                net=group.net.mean(),stress=group.stress.mean(),
                funded=group.funded.mean(),stress_funded=group.stress_funded.mean(),
                net_per_alert=group.net.fillna(0.).mean())


def comparisons(g,blocks,kind):
    lookup={name:part.set_index('i').sort_index() for name,part in g.groupby('rule')}
    rows=[]
    for candidate in ['basis','basis10','early']:
        new=lookup[candidate]
        for name in CONTROLS if candidate=='basis' else ['v23']:
            base=lookup[name]
            assert new.index.equals(base.index)
            changed=new.side!=base.side
            gain=new.hit15.astype(int)-base.hit15.astype(int)
            day=(new.index//D)-275
            per_day=np.bincount(day,weights=gain,minlength=90)
            n=np.bincount(day,minlength=90)
            sims=per_day[blocks].sum(1)/n[blocks].sum(1)
            main=kind=='original' and candidate=='basis' and name=='price'
            tail=.025/6 if main else .025
            lo,hi=np.quantile(sims,[tail,1-tail])
            rows.append(dict(candidate=candidate,control=name,n=len(gain),changed=int(changed.sum()),
                corrected=int((gain==1).sum()),broken=int((gain==-1).sum()),
                changed_outside=int((changed & (gain==0)).sum()),
                delta=gain.mean(),level=1-2*tail,low=lo,high=hi))
    return rows


def run(out):
    required()
    verify('PREDICTIONS.sha256')
    check('FREQUENCY.sha256')
    old=pd.read_csv(BASE/'frequency/results/ledger.csv',float_precision='round_trip').sort_values(KEYS)
    forecasts=pd.read_csv(HERE/'predictions/calls.csv',float_precision='round_trip')
    rng=np.random.default_rng(2312)
    starts=rng.integers(0,90,(10000,13))
    blocks=((starts[:,:,None]+np.arange(7))%90).reshape(10000,-1)[:,:90]
    report,comparisons_rows,trade_paths,primary=[],[],[],[]
    for (year,venue),signals in forecasts.groupby(['year','venue']):
        ledger=old[(old.year==year)&(old.venue==venue)]
        paths=build_paths(year,venue,signals)
        trade_paths.append(paths)
        full=joined(signals,ledger,paths)
        primary.append(full[full.original])
        for kind,group in [('original',full[full.original]),('all',full)]:
            meta=dict(year=year,venue=venue,schedule=kind)
            universe=ledger[ledger.original] if kind=='original' else ledger
            for rule,part in group.groupby('rule'):
                for s in (0,1,-1):
                    q=part if not s else part[part.side==s]
                    opp=universe if not s else universe[universe.side35==s]
                    report.append(dict(**meta,rule=rule,side=s,**summarize(q,opp)))
            comparisons_rows.extend(dict(**meta,**row) for row in comparisons(group,blocks,kind))
    out.mkdir(parents=True,exist_ok=False)
    for name,frame in [('summary',pd.DataFrame(report)),('paired',pd.DataFrame(comparisons_rows)),
                       ('primary',pd.concat(primary)),('paths',pd.concat(trade_paths))]:
        if name in ['paths','primary']:
            frame.to_csv(out/(name+'.csv.gz'),index=False,compression={'method':'gzip','mtime':0})
        else:
            frame.to_csv(out/(name+'.csv'),index=False)
    print(pd.DataFrame(report).query('side==0 and schedule=="original"').pivot(
        index=['year','venue'],columns='rule',values='hit').to_string())


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    run(p.parse_args().out)
