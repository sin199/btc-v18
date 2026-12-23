"""Checksum public perpetual trade archives, keep just the adjacent prints needed at receipt."""
from models import ROOT,DUAL,BASE,DAY,MIN,np,pd,Path,sys,read,check,base
from concurrent.futures import ThreadPoolExecutor,as_completed
from collections import defaultdict
import json
from trade_data import extract

COLS = ['due','before_id','before_ms','before_px','id','ms','px']


def jobs():
    q = read(ROOT/'locked/alerts.csv')
    jobs = defaultdict(set)
    for t in q.loc[q.venue=='bn','t']:
        for delay in (15,89):
            for delta in (0,15*MIN):
                x = int(t+delay*1000+delta)
                jobs[x//DAY*DAY].add(x)
    return jobs


def run(cache,out):
    check('LOCK','POLICY')
    cache.mkdir(parents=True,exist_ok=True)
    q = jobs()
    base.check('TRADES')
    known = [BASE/'trades',BASE/'price_trades',DUAL/'prints']
    old = pd.concat([read(d/'prints.csv') for d in known])
    old = old.drop_duplicates()
    assert old.due.is_unique
    prior = pd.concat([read(d/'sources.csv') for d in known])
    assert prior.groupby('date').sha256.nunique().max()==1
    prior = prior.drop_duplicates('date').set_index('date')
    existing = set(old.due)
    def load(item):
        day,wanted = item
        date = str(pd.Timestamp(day,unit='ms').date())
        path = cache/(date+'.json')
        if wanted<=existing:
            meta = prior.loc[date].to_dict()
            meta.update(date=date,lookups=len(wanted))
            return meta,old[old.due.isin(wanted)][COLS].values.tolist()
        if path.exists():
            rec,rows = json.loads(path.read_text())
            if {r[0] for r in rows}==wanted and rec['date']==date:
                return rec,rows
        rec,rows = extract(day,wanted)
        path.write_text(json.dumps([rec,rows]))
        return rec,rows
    traces,rows,failures = [],[],[]
    print(len(q),'days',sum(w<=existing for w in q.values()),'covered by prior checks',flush=True)
    with ThreadPoolExecutor(max_workers=8) as pool:
        tasks = {pool.submit(load,item):item[0] for item in q.items()}
        for job in as_completed(tasks):
            try:
                rec,items = job.result()
                traces.append(rec)
                rows.extend(items)
            except Exception as e:
                failures.append(tasks[job])
                print(tasks[job],type(e).__name__,str(e)[:90],flush=True)
            if len(traces)%25==0:
                print(len(traces),'checked',flush=True)
    assert not failures,failures
    a = pd.DataFrame(rows,columns=COLS).sort_values('due')
    assert a.due.is_unique and set(a.due)==set().union(*q.values())
    assert ((a.before_id+1==a.id)&(a.before_ms<a.due)&(a.ms>=a.due)).all()
    x = a[a.due.isin(existing)]
    pd.testing.assert_frame_equal(old.set_index('due').loc[x.due],x.set_index('due'),check_exact=True)
    out.mkdir(exist_ok=False)
    manifest = pd.DataFrame(traces).sort_values('date')
    assert all(r.sha256==prior.loc[r.date,'sha256'] for r in manifest.itertuples() if r.date in prior.index)
    manifest[['date','url','sha256','rows','lookups']].to_csv(out/'sources.csv',index=False)
    a.to_csv(out/'prints.csv',index=False)
    print(len(manifest),len(a),'verified',len(x),'prior overlap')


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
