"""Both venues, identical bar-based clocks. Never substitute these for public print observations."""
from dual import ROOT,BASE,WINDOWS,PERIODS,read,oi,pd,np,Path,sys,check,ProcessPoolExecutor,day0
from grade_oi import book

COUNTS = 'missing hit5 right flat hit30 sustained first_right first_wrong quiet dual fade5'.split()
MODES = ['both','balanced','R','C','price20','all']


def score(k):
    q = read(ROOT/'locked/candidates.csv.gz')
    added = read(ROOT/'supplement/balanced.csv')
    price = read(BASE/'locked/calls.csv.gz')
    a = q[(q.venue==k)&(q.year!=2023)].copy()
    a['both'] = a.dual
    a['balanced'] = a.t.isin(added[added.venue==k].t)
    a['price20'] = a.t.isin(price[(price.venue==k)&price.price20].t)
    a['all'] = True
    assert a.price20.sum()==price[price.venue==k].price20.sum()
    assert (a.loc[a.price20,'route']=='R').all()
    frames = []
    for y,f in a.groupby('year'):
        b,m,v,_ = oi.market(k,y)
        f = f.assign(ready=True,price=True,full=True,stale=True).reset_index(drop=True)
        for delay in [15,89]:
            g = book(f,b,m,v,delay)
            for key in [*MODES,'route','day']:
                g[key] = f[key]
            # book.dual means same-minute two-way barrier contact, never selection.
            g['stratum'] = (g.day-day0(WINDOWS[y][0]))//90
            frames.append(g)
    return pd.concat(frames,ignore_index=True)


def summarize(a):
    rows = []
    for (venue,d),g in a.groupby(['venue','delay']):
        for period,years in PERIODS.items():
            w = g[g.year.isin(years)]
            for side in [0,1,-1]:
                b = w if not side else w[w.side==side]
                for name in MODES:
                    pool = b[b.route==name] if name in ('R','C') else b[b.route=='R'] if name=='price20' else b
                    p = pool.groupby(['route','year','stratum','side']).right.transform('mean')
                    s = pool[pool[name]]
                    totals = {('ambiguous' if j=='dual' else j):int(s[j].sum()) for j in COUNTS}
                    rows.append(dict(venue=venue,delay=d,period=period,side=side,
                        method='dual' if name=='both' else name,n=len(s),**totals,
                        accuracy=s.right.mean(),matched=p.loc[s.index].mean(),pool=len(pool),
                        missed_right=int(pool.right.sum()-s.right.sum()),
                        missed_sustained=int(pool.sustained.sum()-s.sustained.sum())))
    return pd.DataFrame(rows)


def run(out):
    check('CODE','LOCK','BALANCED')
    with ProcessPoolExecutor(2) as pool:
        a = pd.concat(pool.map(score,['bn','okx']),ignore_index=True)
    t = summarize(a)
    out.mkdir(exist_ok=False)
    t.to_csv(out/'summary.csv',index=False)
    print(t.query("period=='main' and delay==89 and side==0")[
        ['venue','method','n','right','accuracy','matched','first_right','first_wrong','quiet','missed_right']].round(4))


if __name__=='__main__':
    run(Path(sys.argv[1]))
