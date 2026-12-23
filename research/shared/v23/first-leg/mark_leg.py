"""Measure first direction and excursions, never a trading P&L."""
from leg import (ROOT,PREVIOUS,sys,np,pd,read,verify,market,samples,first,MIN,Path,
                 SPECS,HOLDOUT,GZIP,ProcessPoolExecutor)
from waves import cluster

KEYS = ['venue','year','delay','bp']
CLOCK = ['venue','year','t','j','side']


def scan(b,m,v,j,lag,bp):
    entry,side,when,up,down = first(m,j,lag,bp)
    t = b.t.values[j]
    x = pd.DataFrame(dict(j=j,t=t,price=entry,actual=side,up=up,down=down,wait=when,
                          touch=t+(lag+when)*MIN))
    x['wave'] = np.int64(0)
    use = x.actual.abs().eq(1)
    q = x[use].rename(columns={'actual':'side'})
    x.loc[use,'wave'] = q.side*cluster(q,30)
    # Input chronology and price validity are tracked separately.
    assert v[j].all()
    return x


def annotate(c,b,m,v,x,lag):
    a = c.merge(x.drop(columns=['touch']),on=['j','t'],how='left',validate='m:1')
    j = a.j.values
    assert np.array_equal(b.t.values[j],a.t)
    a['missing'] = ~v[j]
    assert (a.price.isna()==a.missing).all()
    for name in ['price','wave','actual','wait','up','down']:
        a[name] = a[name].fillna(0 if name in ('price','wave') else 99).astype('int64')
    a['right'] = a.actual.eq(a.side)
    a['wrong'] = a.actual.eq(-a.side)
    a['dual'] = a.actual.eq(2)
    a['quiet'] = a.actual.eq(0)
    a['ever'] = np.where(a.side==1,a.up,a.down)<30
    a['late_recovery'] = a.ever&a.wrong
    a['lead10'] = a.right&(a.wave.abs()>=a.t+(lag+10)*MIN)
    a['end'] = np.where(a.missing,0,m[(j+1)*5+59,3]).astype('int64')
    a['end_right'] = (a.end-a.price)*a.side>0
    a['lost_by_end'] = a.right&~a.end_right
    a['only_end'] = ~a.right&a.end_right
    a['after_wrong'] = a.wrong&a.end_right
    start = 5*(j+1)
    close = m[start-1,3]
    for name,n in [('trend5',5),('trend60',60)]:
        base = np.where(close>=m[start-n,0],1,-1)
        a[name] = a.actual.eq(base)
        if n==5:
            a['fade5'] = a.actual.eq(-base)
    a['long'] = a.actual.eq(1)
    a['short'] = a.actual.eq(-1)
    assert (a[['right','wrong','dual','quiet','missing']].sum(1)==1).all()
    return a


def part(case):
    k,y = case
    c = read(ROOT/'locked/calls.csv.gz')
    original = read(PREVIOUS/'strict/decisions.csv.gz')
    orig = original[original.selected&(original.clock=='0h')].rename(columns={'reach':'side'})
    both = pd.concat([c[CLOCK].assign(model='leg'),orig[CLOCK].assign(model='prior')])
    both = both[(both.venue==k)&(both.year==y)]
    b,m,v,_ = market(k,y)
    j = samples(b,v)
    assert both.j.isin(j).all()
    rows,market_rows = [],[]
    for delay,bp in SPECS:
        lag = 1 if delay==15 else 2
        x = scan(b,m,v,j[v[j]],lag,bp)
        a = annotate(both,b,m,v,x,lag)
        rows.append(a.assign(delay=delay,bp=bp))
        market_rows.append(dict(venue=k,year=y,delay=delay,bp=bp,candidates=len(j),priced=len(x),
                                up=sum(x.actual==1),down=sum(x.actual==-1),dual=sum(x.actual==2),
                                quiet=sum(x.actual==0),rise=x.wave[x.wave>0].nunique(),
                                fall=x.wave[x.wave<0].nunique()))
    return pd.concat(rows,ignore_index=True),market_rows


def run(out):
    verify('LOCK')
    with ProcessPoolExecutor(2) as pool:
        p = list(pool.map(part,[(k,y) for k in ['bn','okx'] for y in HOLDOUT]))
    out.mkdir(exist_ok=False)
    ledger = pd.concat([a for a,_ in p],ignore_index=True)
    ledger.to_csv(out/'ledger.csv.gz',index=False,compression=GZIP)
    pd.DataFrame([r for _,rows in p for r in rows]).to_csv(out/'market.csv',index=False)
    print(len(ledger),'rows')


if __name__=='__main__':
    run(Path(sys.argv[1]))
