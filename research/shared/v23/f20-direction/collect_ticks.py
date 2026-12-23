"""Retrieve only the early supplemental period using the pre-existing two-reader extractor."""
from clocks import ROOT,read,pd,sys,Path,DAY,MIN,verify,json
from trade_data import COLS,extract
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict


def run(cache,out):
    verify('LOCK')
    q = read(ROOT/'locked/events.csv.gz').query("period=='early'")
    jobs = defaultdict(set)
    for t in q.t:
        for d in [15000,89000]:
            for k in (0,15*MIN):
                key = int(t+d+k)
                jobs[key//DAY*DAY].add(key)
    cache.mkdir(exist_ok=True,parents=True)
    def download(item):
        day,wanted = item
        path = cache/(str(day)+'.json')
        if not path.exists():
            path.write_text(json.dumps(extract(day,wanted)))
        info,rows = json.loads(path.read_text())
        assert wanted==set(x[0] for x in rows)
        return info,rows
    traces,prices = [],[]
    print(len(jobs),'UTC archives',flush=True)
    with ThreadPoolExecutor(6) as pool:
        for trace,rows in pool.map(download,jobs.items()):
            traces.append(trace)
            prices.extend(rows)
    a = pd.DataFrame(prices,columns=COLS)
    assert len(a)==len(q)*4 and a.due.is_unique
    assert ((a.before_id+1==a.id)&(a.before_ms<a.due)&(a.ms>=a.due)).all()
    out.mkdir(exist_ok=False)
    a.sort_values('due').to_csv(out/'prints.csv',index=False)
    pd.DataFrame(traces).sort_values('date').to_csv(out/'sources.csv',index=False)
    print('checked',len(a),'observations')


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
