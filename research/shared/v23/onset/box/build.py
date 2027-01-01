"""One offline file, embedded history only. No quotes, account or trade access."""
from evaluate import history
from lock import HERE, bars, M, SCREEN, Path, sys, json, np, pd

def data(venue):
    def load(path):
        a = pd.read_csv(HERE/path)
        return a[a.venue==venue].copy()
    f = load('locked.csv.gz')
    a = load('results/ledger.csv.gz').query('delay==5 and method=="B13"')
    a = pd.concat([a,load('results/screen.csv').query('period=="context"')])
    calls = a.set_index('t')
    b = bars(venue)
    start = f.t.min()-6*60*M
    b = b[(b.t>start)&(b.t<=f.t.max())]
    k = b.groupby((b.t-1)//(15*M)).agg(dict(t='last',open='first',high='max',low='min',close='last'))
    assert (k.t.diff().dropna()==15*M).all()
    times = k.t.to_list()
    book = []
    for r in f[(f.B13!=0) | (f.t>=SCREEN)].itertuples():
        if r.t<SCREEN and r.t not in calls.index:
            continue
        q = calls.loc[r.t] if r.t in calls.index else None
        def val(key):
            return None if q is None or pd.isna(q[key]) else q[key]
        label = 'expired' if q is not None and q.state=='expired' else 'silent'
        if q is None:
            label = ('outside' if not r.inside else 'shape' if not r.box else
                     'weak' if max(r.up,r.down)<r.cut else 'wait')
        row = [times.index(r.t),r.B13,r.lo,r.hi,round(r.up,4),round(r.down,4),round(r.cut,4),
               val('state') or label, val('entry'),val('stop'),val('target'),val('exit'),
               val('first'),val('lead'),val('strict'),val('closed'),val('net')]
        book.append(row)
    p = load('../results/paths.csv.gz').query('delay==5 and method=="O12"')
    samples = []
    close = history(venue)[1]
    for r in p.itertuples():
        path = close.loc[max(r.arrival-20*M,close.index[0]):r.cross+10*M]
        samples.append([r.arrival,r.side,r.entry,r.lead,r.base,r.cross,r.target,r.net30,
                       int(path.index[0]),np.round(path.to_numpy()*10).astype(int).tolist()])
    return dict(start=times[0],bars=np.rint(k[['open','high','low','close']].to_numpy()*10).astype(int).tolist(),
                calls=book,pivots=samples)


if __name__=='__main__':
    obj = {v:data(v) for v in ('bn','okx')}
    for v,q in obj.items():
        print(v,len(q['bars']),len(q['calls']),len(q['pivots']))
    payload = json.dumps(obj,separators=(',',':'),allow_nan=False,
                         default=lambda x:x.item() if isinstance(x,np.generic) else x)
    dest = Path(sys.argv[1]) if len(sys.argv)>1 else HERE/'BTC-15m.html'
    dest.write_text((HERE/'replay.html.in').read_text().replace('__PAYLOAD__',payload))
