"""Obtain only additional aggregate-print pairs required by the two-clock supplement."""
from models import ROOT,BASE,DUAL,DAY,MIN,check,pd,np,read,Path,sys,base
from trade_data import COLS,extract
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor,as_completed
import json


def load_prior():
    paths = [ROOT/'prints',DUAL/'prints',BASE/'trades',BASE/'price_trades']
    old = pd.concat([read(p/'prints.csv') for p in paths]).drop_duplicates()
    assert old.due.is_unique
    refs = pd.concat([read(p/'sources.csv') for p in paths])
    assert refs.groupby('date').sha256.nunique().max()==1
    return old,refs.drop_duplicates('date').set_index('date')


def run(cache,out):
    check('LOCK','PRINTS','ROLL','ROLLING')
    base.check('TRADES')
    cache.mkdir(exist_ok=True,parents=True)
    old,refs = load_prior()
    prior = set(old.due)
    a = read(ROOT/'rolling/alerts.csv').query("venue=='bn' and blend")
    jobs = defaultdict(set)
    targets = {int(t+s+lag) for t in a.t for s in [15000,89000] for lag in [0,900000]}
    for t in sorted(targets-prior):
        jobs[t//DAY*DAY].add(t)
    print(len(jobs),'new days to query',len(targets-prior),'additional endpoints',flush=True)
    def one(day):
        path = cache/f'{day}.json'
        if not path.exists():
            path.write_text(json.dumps(extract(day,jobs[day])))
        meta,rows = json.loads(path.read_text())
        assert set(x[0] for x in rows)==jobs[day] and meta['date']==str(pd.Timestamp(day,unit='ms').date())
        if meta['date'] in refs.index:
            assert meta['sha256']==refs.loc[meta['date'],'sha256']
        return meta,rows
    logs,ticks = [],[]
    with ThreadPoolExecutor(8) as pool:
        futures = [pool.submit(one,day) for day in jobs]
        for task in as_completed(futures):
            meta,rows = task.result()
            logs.append(meta)
            ticks.extend(rows)
            if len(logs)%20==0:
                print('checked',len(logs),flush=True)
    f = pd.DataFrame(ticks,columns=COLS).sort_values('due')
    assert f.due.is_unique and set(f.due)==targets-prior
    assert ((f.before_ms<f.due)&(f.ms>=f.due)&(f.before_id==f.id-1)).all()
    out.mkdir(exist_ok=False)
    f.to_csv(out/'prints.csv',index=False)
    pd.DataFrame(logs,columns=['date','url','sha256','rows','lookups']).sort_values('date').to_csv(out/'sources.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
