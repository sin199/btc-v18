"""Separate added calls from newly captured BTC moves on a common event clock."""
import argparse
from pathlib import Path
from cadence import HERE, data, POLICIES, check, np, pd
from detail import read, validated, first_touch
from judge import DELAY, event, path, outcomes, funding_cache, read_market


def score(df,proof):
    rows=[]
    for (year,venue),g in df.groupby(['year','venue']):
        b=data(year,venue)
        funding=funding_cache(*read_market(venue)) if year==2026 else None
        steps,touches=first_touch(b)
        y=outcomes(b)
        for r in g.itertuples(index=False):
            i,s=r.i,r.side
            record=r._asdict()
            if not r.valid:
                rows.append(dict(**record,state15='missing'))
                continue
            e=event(r,b,steps,touches,y,proof)
            record.update(e)
            record.update(path(s,i,r.t,b,y,funding))
            record.update(right60=s*(b.close.iat[i+12]-b.open.iat[i+2])>0,
                          coarse=bool(s and s==e['coarse_side']))
            for d in DELAY:
                record['hit'+str(d)]=e['state'+str(d)]=='eligible' and s==e['side35']
            rows.append(record)
    a=pd.DataFrame(rows)
    for field in ['hit15','hit89','hit90','coarse','fill','right60','target']:
        a[field]=a[field].eq(True)
    a['joint']=a.hit15 & a.target
    a['endpoint']=0
    a['cluster']=0
    # Group outcomes blind to which policies sent them or predicted their direction.
    eligible=a.state15.eq('eligible')
    a.loc[eligible,'endpoint']=(a.i+a.first35)[eligible].astype(int)
    for (_,_,sign),g in a[eligible].groupby(['year','venue','side35']):
        first=-1
        for j in g.sort_values('endpoint').index:
            end=a.at[j,'endpoint']
            if end>first+6:
                first=end
            a.at[j,'cluster']=int(sign)*first
    return a


def table(ledger):
    rows=[]
    for (year,venue),g in ledger.groupby(['year','venue']):
        for sign in [0,1,-1]:
            d=g[g.side==sign] if sign else g
            old=d[d.original]
            original=set(old[old.hit15].cluster)
            for key in POLICIES:
                q=d[d[key]]
                new=q[~q.original]
                hits=q[q.hit15]
                groups=set(hits.cluster)
                extra=groups-original
                rows.append(dict(year=year,venue=venue,side=sign,policy=key,n=len(q),
                    missing=(~q.valid).sum(),coarse=q.coarse.sum(),hit=q.hit15.sum(),rate=q.hit15.mean(),
                    eligible=q.state15.eq('eligible').sum(),late=q.state15.eq('late').sum(),
                    no25=q.state15.eq('no25').sum(),no35=q.state15.eq('no35').sum(),
                    unclear=q.state15.eq('unclear').sum(),other_first=q.state15.eq('crossed').sum(),
                    hit89=q.hit89.sum(),hit90=q.hit90.sum(),right60=q.right60.sum(),
                    same_end=len(hits.drop_duplicates(['endpoint','side35'])),clusters=len(groups),
                    added_clusters=len(extra),lost_clusters=len(original-groups),repeats=len(hits)-len(groups),
                    added=len(new),added_hit=new.hit15.sum(),removed=len(old[~old[key]]),
                    cost_per_new=len(new)/len(extra) if extra else None,
                    joint=q.joint.sum(),fills=q['fill'].sum(),net=q.net.mean(),stress=q.stress.mean(),
                    funded=q.funded.mean(),stress_funded=q.stress_funded.mean()))
    return pd.DataFrame(rows)


def run(out):
    check('DETAIL.sha256')
    df,need=read()
    proof,windows=validated(HERE/'prices',need)
    ledger=score(df,proof)
    stats=table(ledger)
    out.mkdir(parents=True,exist_ok=False)
    for name,frame in [('ledger',ledger),('summary',stats),('windows',windows)]:
        frame.to_csv(out/(name+'.csv'),index=False)
    print(stats.query('side==0')[['year','venue','policy','n','hit','clusters','added_clusters',
          'lost_clusters','added','added_hit','net']].round(2).to_string(index=False))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    run(p.parse_args().out)
