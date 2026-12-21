"""Fill the new five-minute boundary with independently verified venue candles."""
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from forecast import HERE, ADVANCE, anchors, data, pd, STEP, check
from detail import batch, COLUMNS, DAY, MINUTE, validated
from collect import download


def cohort():
    old = anchors()
    needed = defaultdict(list)
    expected = {}
    for (year,venue),g in old.groupby(['year','venue']):
        bars = data(year,venue)
        for r in g[g.first25==4].itertuples():
            parent = int(r.t + 3*STEP)
            needed[venue].append(parent)
            expected[venue,parent] = bars.iloc[r.i+4,1:5].to_numpy()
    return needed, expected


def run(out,cache):
    for name in ['DETAIL','FREQUENCY','PRIOR']:
        check(name+'.sha256')
    needed,expected = cohort()
    prev = ADVANCE/'frequency/prices'
    source = pd.read_csv(prev/'sources.csv',keep_default_na=False)
    old_seen = set(zip(source.venue,source.parent))
    bars = pd.read_csv(prev/'bars.csv',float_precision='round_trip')
    jobs = []
    for venue, times in sorted(needed.items()):
        for stamp in sorted(set(times)):
            if (venue,stamp) in old_seen:
                continue
            if jobs and jobs[-1][0]==venue:
                first=jobs[-1][1][0]
                if (venue=='bn' and stamp//DAY==first//DAY) or (venue=='okx' and stamp-first<=255*MINUTE):
                    jobs[-1][1].append(stamp)
                    continue
            jobs.append((venue,[stamp]))
    cache.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda x:batch(cache,x),jobs))
    extra = [r for src,_,_ in results for r in src if r[-1]=='ok']
    prices = [p for _,ps,_ in results for p in ps]
    retry = [r for _,_,retries in results for r in retries]
    recorded = set(zip(source.venue,source.parent)) | {(r[0],r[1]) for r in extra}
    for key in sorted(set(expected)-recorded):
        trace, ps = download(key)
        extra.append(tuple(trace[c] for c in source.columns))
        prices.extend(ps)
        retry.append((trace['url'],trace['status']))
    source = pd.concat([source,pd.DataFrame(extra,columns=source.columns)],ignore_index=True)
    bars = pd.concat([bars,pd.DataFrame(prices,columns=COLUMNS).assign(
        **{c: lambda frame,field=c: pd.to_numeric(frame[field]) for c in COLUMNS[2:]})],ignore_index=True)
    def choose(f):
        use = [(k,t) in expected for k,t in zip(f.venue,f.parent)]
        return f.loc[use].sort_values([c for c in ['venue','parent','t'] if c in f])
    out.mkdir(parents=True)
    choose(source).to_csv(out/'sources.csv',index=False)
    choose(bars).to_csv(out/'bars.csv',index=False)
    pd.DataFrame(retry,columns=['url','status']).to_csv(out/'retry.csv',index=False)
    proof, checks = validated(out,expected)
    print(len(expected), 'boundary windows,', len(expected.keys() & old_seen), 'reused')
    print(checks.status.value_counts())
    assert len(proof)==len(expected)


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('out',type=Path)
    ap.add_argument('cache',type=Path)
    args=ap.parse_args()
    run(args.out,args.cache)
