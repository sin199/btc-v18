"""Supplementary equal-frequency control. Download only endpoint lookups not already covered."""
from trade_data import (ROOT,LAST,DAY,MIN,Path,sys,read,check,pd,json,defaultdict,
                        ThreadPoolExecutor,as_completed,extract,COLS,jobs)


def run(cache,out):
    check('LOCK','SECONDARY')
    need = defaultdict(set)
    covered = set().union(*jobs().values())
    old = read(LAST/'reference/prints.csv')
    known = set(old.due)
    for t in read(ROOT/'locked/calls.csv.gz').query("venue=='bn' & price20").t:
        for delay in (15,89):
            for delta in (0,15*MIN):
                x = int(t+delay*1000+delta)
                if x not in covered:
                    need[x//DAY*DAY].add(x)
    cache.mkdir(parents=True,exist_ok=True)
    prior = read(LAST/'reference/sources.csv').set_index('date')
    def load(day,wanted):
        date = str(pd.Timestamp(day,unit='ms').date())
        path = cache/(date+'.json')
        if wanted<=known:
            meta = prior.loc[date].to_dict()
            meta.update(date=date,lookups=len(wanted))
            return meta,old[old.due.isin(wanted)][COLS].values.tolist()
        if not path.exists():
            path.write_text(json.dumps(extract(day,wanted)))
        trace,subset = json.loads(path.read_text())
        assert trace['date']==date and set(x[0] for x in subset)==wanted
        return trace,subset
    rows,traces,failed = [],[],[]
    print(len(need),'archives',flush=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks = {pool.submit(load,d,w):d for d,w in need.items()}
        for job in as_completed(tasks):
            try:
                trace,subset = job.result()
                traces.append(trace)
                rows.extend(subset)
            except Exception as e:
                print(tasks[job],type(e).__name__,str(e)[:90],flush=True)
                failed.append(tasks[job])
            if len(traces)%20==0:
                print(len(traces),'checked',flush=True)
    assert not failed,failed
    a = pd.DataFrame(rows,columns=COLS).sort_values('due')
    assert a.due.is_unique and set(a.due).isdisjoint(covered)
    out.mkdir(exist_ok=False)
    a.to_csv(out/'prints.csv',index=False)
    frame = pd.DataFrame(traces).sort_values('date')
    frame[['date','url','sha256','rows','lookups']].to_csv(out/'sources.csv',index=False)
    print('Checked',len(a),'new brackets')


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
