"""Score quiet selections, and explain first-touch failures in both versions."""
from score_breadth import (HERE,WAVE,Path,sys,read,market,check,GROUPS,GZIP,np,pd,NAMES,
                           FIRST,stats,intervals,book)
from label import classify


def diagnostics(f,b,ticks,tag):
    q = f[f.breadth=='sent'].copy()
    j = q.j.values
    if not len(q):
        return pd.DataFrame()
    gap = b.high.rolling(3).max()-b.low.rolling(3).min()
    span = (gap*10000/b.close).values[j]
    change = (b.close/b.close.shift(12)-1).values[j]*10000
    seen = q.complete.values
    touch = np.full(len(q),np.nan)
    if seen.any():
        touch[seen] = classify(ticks,j[seen],0,12)[1]
    s = q.breadth_raw.values
    return pd.DataFrame(dict(venue=q.venue,year=q.year,t=q.t,variant=tag,side=s,
                             prior15_range=span,signed_hour=change*s,touch_min=touch,
                             right=q.gross89*s>0,early=q.y89==s,complete=seen))


def report(f):
    for (k,tag),g in f.groupby(['venue','variant']):
        for sample,segment in [('main',g[g.year<2026]),('2026',g[g.year==2026])]:
            for s in (0,1,-1):
                q = segment if not s else segment[segment.side==s]
                yield dict(venue=k,variant=tag,period=sample,side=s,n=len(q),
                    range_med=q.prior15_range.median(),quiet=int(sum(q.prior15_range<25)),
                    reverse=int(sum(q.signed_hour<0)),hour_med=q.signed_hour.median(),
                    touch_fast=int(sum(q.touch_min.between(0,11))),no_touch=int(sum(q.touch_min<0)),
                    early=int(sum(q.early)),right=int(sum(q.right)),both=int(sum(q.early&q.right)))


def run(out):
    check('ACTIONS','RESULTS','QUIET')
    calls = read(HERE/'quiet/actions.csv.gz')
    original = read(HERE/'results/ledger.csv.gz')
    members = read(WAVE/'results/members.csv.gz')
    cal = read(WAVE/'results/data.csv')
    issued,recaps = [],[]
    for k,y in GROUPS:
        def stage(a):
            return a[(a.venue==k)&(a.year==y)]
        b,m,v,_ = market(k,y)
        a = stage(calls)
        z = a.assign(old=a.old.ne(0),rank=a.btc,worth=a.breadth,free=a.stale)
        f = book(k,y,b,m,v,z,stage(members)).drop(columns=['rank','worth','free'])
        f['old'] = a.loc[f.index,'old']
        issued.append(f)
        for frame,tag in [(stage(original),'full'),(f,'quiet')]:
            recaps.append(diagnostics(frame,b,m,tag))
        print(k,y,len(f),flush=True)
    ledger = pd.concat(issued,ignore_index=True)
    detail = pd.concat(recaps,ignore_index=True)
    summary,pairs = [],[]
    for k in ('bn','okx'):
        for period in ['main','prior','2022','2023','2024','2025','2026']:
            limits = cal[cal.venue==k]
            limits = limits[limits.year<2026] if period in ('main','prior') else limits[limits.year==int(period)]
            start = FIRST if period=='prior' else int(limits.start_ms.min())
            stop = int(limits.end_ms.max())
            def scope(a):
                return a[(a.venue==k)&(a.t>start)&(a.t<=stop)]
            f = scope(ledger)
            meta = dict(venue=k,period=period)
            rows = list(stats(f,scope(members)))
            summary.extend(dict(**meta,**r) for r in rows)
            if period in ('main','prior','2026'):
                for r in intervals(f,start,stop):
                    waves = next(h['waves'] for h in rows if h['side']==r['side'] and h['delay']==89
                                 and h['rule']=='breadth')
                    pairs.append(dict(**meta,**r,early_pass=bool(r['passed'] and waves>0)))
    out.mkdir(parents=True,exist_ok=False)
    for name,rows in [('summary',summary),('paired',pairs),('attribution',list(report(detail)))]:
        pd.DataFrame(rows).to_csv(out/f'{name}.csv',index=False)
    detail.to_csv(out/'paths.csv.gz',index=False,compression=GZIP)
    ledger.to_csv(out/'ledger.csv.gz',index=False,compression=GZIP)


if __name__=='__main__':
    run(Path(sys.argv[1]))
