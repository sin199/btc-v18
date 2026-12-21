"""Resolve ambiguous five-minute first touches from the same venue's one-minute bars."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from balance import HERE, BASE, BASIS, STEP, H, guard, check, tape, verify, pd
from model import first_touch
from detail import batch, COLUMNS, DAY, MINUTE, validated


def predictions():
    guard()
    check('CALLS')
    return pd.read_csv(HERE/'forecasts/calls.csv',float_precision='round_trip')


def need(g,b):
    steps,sides=first_touch(b)
    out={}
    for r in g.itertuples():
        assert r.t==b.t.iat[r.i]
        step=steps[r.i]
        if step==3 or (step>3 and sides[r.i]==2):
            out[r.venue,r.t+(step-1)*STEP]=b.iloc[r.i+step,1:5].to_numpy()
    return out


def proof(window,keys,folder=None):
    if window=='C':
        out=folder or HERE/'minutes'
        bars,reports=validated(out,keys)
        assert reports.status.eq('ok').all()
        return bars
    if window=='B':
        verify('FOLLOW_PRICES.sha256')
        source=BASIS/'forward90/prices'
    else:
        source=BASE/'frequency/prices'
    groups=pd.read_csv(source/'bars.csv',float_precision='round_trip').groupby(['venue','parent'])
    bars={key:g for key,g in groups if key in keys}
    assert set(bars)==set(keys)
    for key,q in bars.items():
        assert q.t.tolist()==[key[1]+i*MINUTE for i in range(5)]
        assert max(abs(keys[key]-[q.open.iat[0],q.high.max(),q.low.min(),q.close.iat[-1]]))<1e-8
    return bars


def run(folder,cache):
    df=predictions()
    keys={}
    for (y,k),g in df[df.window=='C'].groupby(['year','venue']):
        keys.update(need(g,tape(y,k)))
    batches=[]
    for venue,t in sorted(keys):
        if batches and batches[-1][0]==venue:
            first=batches[-1][1][0]
            if (venue=='bn' and t//DAY==first//DAY) or (venue=='okx' and t-first<=255*MINUTE):
                batches[-1][1].append(t)
                continue
        batches.append((venue,[t]))
    print(len(keys),'boundaries',len(batches),'requests',flush=True)
    cache.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(4) as pool:
        fetched=list(pool.map(lambda job:batch(cache,job),batches))
    folder.mkdir(parents=True,exist_ok=False)
    for name,cols,tracks in zip(['sources','bars','retry'],
            [['venue','parent','url','response_sha256','official_sha256','status'],COLUMNS,
             ['url','error']],zip(*fetched)):
        pd.DataFrame([r for track in tracks for r in track],columns=cols).to_csv(folder/(name+'.csv'),index=False)
    print(validated(folder,keys)[1].status.value_counts())
    assert len(proof('C',keys,folder))==len(keys)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path)
    p.add_argument('cache',type=Path)
    args=p.parse_args()
    run(args.folder,args.cache)
