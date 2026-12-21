"""Continue the prior year's locked models into the next 90 days, without refitting."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from model_basis import (HERE, BASE, END, CAL, STEP, D, H, SIDES, SYMBOL, RULES, required, verify,
                         read, predict_group, inputs, np, pd, outcomes, first_touch)
from model import clocks, rate, select
from detail import batch, COLUMNS, DAY, MINUTE, validated
from judge import event, path
from measure import joined, summarize

FOLDER=HERE/'forward90'
LAST=END+90*D


def sequence(y,k):
    assert y in (2024,2025)
    p,s=read(y,k,END)
    later,spot=read(y+1,k,90*D)
    b=pd.concat([p,later],ignore_index=True)
    cash=pd.concat([s,spot],ignore_index=True)
    assert b.t.diff().iloc[1:].eq(STEP).all() and b.t.equals(cash.t)
    assert b.volume.iloc[END-D:].gt(0).all()
    return b,cash


def schedule(y,k):
    b,spot=sequence(y,k)
    old=BASE/'prior' if y==2024 else BASE
    record=json.loads((old/f'locked/{k}{y}.json').read_text())
    model=json.loads((HERE/f'weights/{k}{y}.json').read_text())
    assert record['year']==model['year']==y and model['venue']==record['venue']==k
    assert record['test_start']==model['first_test']==b.t.iat[CAL]
    fields=inputs(b)
    a=clocks(b,fields)
    ix=np.arange(CAL,LAST-H)
    valid=fields.iloc[ix].notna().all(axis=1).values
    strength=np.zeros((len(ix),2))
    strength[valid]=rate(record['A1'],a.iloc[ix[valid]])
    issued=select(strength,record['A1']['cuts'],b.t.values[ix])[0]
    hits=ix[issued!=0]
    first=pd.read_csv(BASE/'frequency/calls.csv')
    frozen=first[(first.year==y)&(first.venue==k)&first.original]
    np.testing.assert_array_equal(hits[hits<END-H],frozen.i)
    now=hits[hits>=END]
    raw=rate(record['V23'],fields.iloc[now])
    ratio=raw/record['V23']['cuts']
    dates=pd.DataFrame(dict(year=y,venue=k,i=now,t=b.t.values[now],original=True,
                            side=np.sign(ratio[:,0]-ratio[:,1]).astype(int),v_up=raw[:,0],v_down=raw[:,1]))
    assert dates.side.abs().eq(1).all()
    return predict_group(model,b,spot,dates)


def boundaries(df):
    keys={}
    for (year,venue),g in df.groupby(['year','venue']):
        bars,_=sequence(year,venue)
        steps,sides=first_touch(bars)
        for i in g.i:
            step=steps[i]
            if step==3 or (step>3 and sides[i]==2):
                key=venue,int(bars.t.iat[i]+(step-1)*STEP)
                keys[key]=bars.iloc[i+step,1:5].values
    return keys


def collect(df,out,cache):
    keys=boundaries(df)
    jobs=[]
    for venue,t in sorted(keys):
        if jobs and jobs[-1][0]==venue:
            first=jobs[-1][1][0]
            if (venue=='bn' and t//DAY==first//DAY) or (venue=='okx' and t-first<=255*MINUTE):
                jobs[-1][1].append(t)
                continue
        jobs.append((venue,[t]))
    cache.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(4) as pool:
        fetched=list(pool.map(lambda job:batch(cache,job),jobs))
    out.mkdir(parents=True,exist_ok=False)
    for name,cols,tracks in zip(['sources','bars','retry'],
            [['venue','parent','url','response_sha256','official_sha256','status'],COLUMNS,
             ['url','error']],zip(*fetched)):
        pd.DataFrame([r for track in tracks for r in track],columns=cols).to_csv(out/(name+'.csv'),index=False)
    bars,checks=validated(out,keys)
    print(checks.status.value_counts())
    assert len(bars)==len(keys)


def score(df,out):
    verify('FOLLOW_PRICES.sha256')
    keys=boundaries(df)
    proof,_=validated(FOLDER/'prices',keys)
    assert len(proof)==len(keys)
    reports,all_rows,paired=[],[],[]
    for (year,venue),signals in df.groupby(['year','venue']):
        b,_=sequence(year,venue)
        y=outcomes(b)
        steps,sides=first_touch(b)
        movements,legs=[],[]
        for r in signals.itertuples(index=False):
            info=event(r,b,steps,sides,y,proof)
            info.update(original=True,valid=True,side=r.v23,cluster=0)
            for s in SIDES:
                trade=path(s,r.i,r.t,b,y,None)
                trade.update(year=year,venue=venue,i=r.i,t=r.t,side=s,
                             right60=s*(b.close.iat[r.i+H]-b.open.iat[r.i+2])>0)
                legs.append(trade)
                if s==r.v23:
                    info.update(trade)
                    for delay in (15,89,90):
                        info[f'hit{delay}']=info[f'state{delay}']=='eligible' and s==info['side35']
                    info['joint']=info['hit15'] and info['target']
            movements.append(info)
        ledger=pd.DataFrame(movements)
        ledger['endpoint']=ledger.i+ledger.first35
        for side in SIDES:
            candidates=ledger[ledger.state15.eq('eligible')&ledger.side35.eq(side)]
            start=-1
            for r in candidates.sort_values('endpoint').itertuples():
                if r.endpoint>start+6:
                    start=r.endpoint
                ledger.at[r.Index,'cluster']=start*side
        paths=pd.DataFrame(legs).astype({'funded':float,'stress_funded':float})
        ledger=ledger.astype({'funded':float,'stress_funded':float})
        full=joined(signals,ledger,paths)
        all_rows.append(full)
        for name,group in full.groupby('rule'):
            for side in (0,1,-1):
                q=group if side==0 else group[group.side==side]
                opp=ledger if side==0 else ledger[ledger.side35==side]
                reports.append(dict(year=year,venue=venue,rule=name,side=side,**summarize(q,opp)))
        pivot=full.pivot(index='i',columns='rule',values='hit15')
        for first,second in [('basis','price'),('basis','v23'),('price','v23'),('early','v23')]:
            paired.append(dict(year=year,venue=venue,method=first,control=second,
                               corrected=sum(pivot[first]&~pivot[second]),broken=sum(~pivot[first]&pivot[second])))
    out.mkdir(parents=True,exist_ok=False)
    pd.concat(all_rows).to_csv(out/'ledger.csv.gz',index=False,compression={'method':'gzip','mtime':0})
    table=pd.DataFrame(reports)
    table.to_csv(out/'summary.csv',index=False)
    pd.DataFrame(paired).to_csv(out/'paired.csv',index=False)
    print(table.query('side==0').pivot(index=['year','venue'],columns='rule',values='hit').to_string())


def run(args):
    required()
    verify('WEIGHTS.sha256')
    if args.stage=='predict':
        df=pd.concat([schedule(y,k) for y in (2024,2025) for k in SYMBOL],ignore_index=True)
        args.out.mkdir(parents=True,exist_ok=False)
        df.to_csv(args.out/'calls.csv',index=False)
        print(df.groupby(['year','venue']).size())
        return
    verify('FOLLOW_CALLS.sha256')
    df=pd.read_csv(FOLDER/'calls.csv',float_precision='round_trip')
    if args.stage=='collect':
        if not args.cache:
            raise ValueError('Missing public archive cache')
        collect(df,args.out,args.cache)
    else:
        score(df,args.out)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('stage',choices=['predict','collect','score'])
    p.add_argument('out',type=Path)
    p.add_argument('--cache',type=Path)
    run(p.parse_args())
