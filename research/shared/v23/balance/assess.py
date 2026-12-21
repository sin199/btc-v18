"""Paired historical evaluation. The frozen calendar is never filtered by future outcomes."""
import argparse
from pathlib import Path

from balance import HERE, BASIS, STEP, D, H, SIDES, RULES, WINDOWS, check, tape, pd, np
from resolve import predictions, proof, need
from model import first_touch, outcomes
from judge import event, path, read_market, funding_cache
from measure import summarize
from scipy.stats import rankdata


def group_ids(events):
    events['cluster']=0
    end=events.i+events.first35
    for side in SIDES:
        same=(events.side35==side)&(events.state15=='eligible')
        anchor=-100
        for j,x in end[same].sort_values().items():
            if x-anchor>6:
                anchor=x
            events.at[j,'cluster']=side*anchor


def replay(g,b,minutes):
    w,y,k=g.window.iat[0],int(g.year.iat[0]),g.venue.iat[0]
    year=y+int(w!='A')
    rates=funding_cache(*read_market(k)) if year==2026 else None
    times,sides=first_touch(b)
    labels=outcomes(b)
    rows,legs=[],[]
    for r in g.itertuples(index=False):
        i=r.i
        if not b.volume.iloc[i+1:i+H+1].gt(0).all():
            raise ValueError(f'Missing future prices, retain and investigate {k} {r.t}')
        detail=event(r,b,times,sides,labels,minutes)
        rows.append(dict(window=w,calendar_year=year,**detail))
        move=b.close.iat[i+H]-b.open.iat[i+2]
        for side in SIDES:
            leg=path(side,i,r.t,b,labels,rates)
            legs.append(dict(i=i,side=side,right60=side*move>0,**leg))
    events=pd.DataFrame(rows)
    group_ids(events)
    directions=g[['i',*RULES]].melt(id_vars='i',var_name='rule',value_name='side')
    both=pd.DataFrame(legs).astype({'funded':float,'stress_funded':float})
    full=directions.merge(events,on='i',validate='m:1').merge(both,on=['i','side'],validate='m:1')
    assert len(full)==len(g)*len(RULES)
    for d in [15,89,90]:
        full[f'hit{d}']=full[f'state{d}'].eq('eligible') & full.side.eq(full.side35)
    full['joint']=full.hit15 & full.target
    return events,full


def blocks(n):
    start=np.random.default_rng(2360).integers(0,n,(10000,(n+6)//7))
    days=((start[:,:,None]+np.arange(7))%n).reshape(10000,-1)[:,:n]
    return np.stack([np.bincount(row,minlength=n) for row in days])


def auc(score,actual):
    ok=actual!=0
    x=score[ok]
    positive=(actual[ok]==1)
    n=positive.sum()
    return (rankdata(x)[positive].sum()-n*(n+1)/2)/(n*(len(x)-n))


def evaluate(g,events,full,weights):
    w=g.window.iat[0]
    lo,hi=WINDOWS[w]
    n=hi-lo
    actual=np.where(events.state15.eq('eligible'),events.side35,0)
    assert np.array_equal(events.i,g.i)
    base=g.price.to_numpy()
    day=g.day.to_numpy()-lo
    assert day.min()>=0 and day.max()<n
    comps=[]
    for rule in RULES:
        new=g[rule].to_numpy()
        diff=(new==actual).astype(int)-(base==actual).astype(int)
        changed=(new!=base)
        point=[]
        draw=[]
        totals=[]
        for side in SIDES:
            valid=actual==side
            totals.append(int(valid.sum()))
            point.append((new[valid]==side).mean())
            changes=np.bincount(day[valid],weights=diff[valid],minlength=n)
            count=np.bincount(day[valid],minlength=n)
            if w=='C' and rule=='rolling60':
                denominator=weights@count
                assert denominator.min()>0
                draw.append((weights@changes)/denominator)
        low,high=[np.nan]*2
        if draw:
            low,high=np.quantile(np.mean(draw,axis=0),[.025/4,1-.025/4])
        u=full[full.rule==rule].sort_values('i')
        np.testing.assert_array_equal(u.hit15,new==actual)
        offset={'rolling60':'rolling_offset','fixed60':'fixed_offset','prior':'prior_offset'}.get(rule)
        raw=g.score.to_numpy()
        score=raw-g[offset].to_numpy() if offset else raw
        comps.append(dict(rule=rule,n=len(g),issued_long=sum(new==1),issued_short=sum(new==-1),
              up=totals[0],down=totals[1],got_up=sum((actual==1)&(new==1)),
              got_down=sum((actual==-1)&(new==-1)),recall_up=point[0],recall_down=point[1],
              balanced=np.mean(point),auc=auc(score,actual) if rule in RULES[:4] else np.nan,
              changed=changed.sum(),rescued=sum(diff==1),lost=sum(diff==-1),
              outside=sum(changed&(diff==0)),delta_hits=diff.sum(),low=low,high=high))
    for row in comps:
        row['delta_balanced']=row['balanced']-comps[0]['balanced']
    return comps


def run(out):
    df=predictions()
    check('MINUTES')
    weights=blocks(180)
    sources={}
    for w,s in df.groupby('window'):
        keys={}
        for (y,k),g in s.groupby(['year','venue']):
            keys.update(need(g,tape(y,k)))
        sources[w]=proof(w,keys)
    rows,comparisons,parts=[],[],[]
    for (y,k),f in df.groupby(['year','venue']):
        b=tape(y,k)
        for w,g in f.groupby('window'):
            events,full=replay(g,b,sources[w])
            meta=dict(window=w,year=y,calendar_year=y+int(w!='A'),venue=k)
            for name,group in full.groupby('rule'):
                for side in (0,1,-1):
                    q=group if side==0 else group[group.side==side]
                    opp=events if side==0 else events[events.side35==side]
                    rows.append(dict(**meta,rule=name,side=side,**summarize(q,opp)))
            comparisons.extend(dict(**meta,**r) for r in evaluate(g,events,full,weights))
            parts.append(full)
    ledger=pd.concat(parts,ignore_index=True)
    pairs=pd.DataFrame(comparisons)
    report=pd.DataFrame(rows)
    out.mkdir(parents=True,exist_ok=False)
    ledger.to_csv(out/'ledger.csv.gz',index=False,compression={'method':'gzip','mtime':0})
    pairs.to_csv(out/'pairs.csv',index=False)
    report.to_csv(out/'summary.csv',index=False)
    print(pairs.query("window=='C' and rule in ['price','rolling60']").round(4).to_string(index=False))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    run(p.parse_args().out)
