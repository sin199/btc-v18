"""Descriptive controls for the no-amplitude diagnostic. Same clock and reference price."""
from leg import ROOT,read,np,pd,sys,Path,market,verify,ProcessPoolExecutor


def part(pair):
    venue,y = pair
    a = read(ROOT/'signs/rows.csv.gz')
    a = a[(a.year==y)&(a.venue==venue)].copy()
    assert a.priced.all()
    b,m,_,_ = market(venue,y)
    # Use another indexing scheme, from the end of the 5m candle.
    first = 5*(a.j.values+1)+np.where(a.delay==15,1,2)
    p = m[first,0].astype(int)
    np.testing.assert_array_equal(a.price,p)
    above = m[first[:,None]+np.arange(30),3].astype(int)-p[:,None]
    trend = np.where(b.close.values[a.j]>=b.open.values[a.j],1,-1)
    side = a.side.values
    a['other_ever'] = (side[:,None]*above<0).any(1)
    a['both_ever'] = a.other_ever&a.any_positive
    a['only_called'] = a.any_positive&~a.other_ever
    a['only_other'] = ~a.any_positive&a.other_ever
    a['flat_all'] = ~a.any_positive&~a.other_ever
    a['trend_ever'] = (trend[:,None]*above>0).any(1)
    a['fade_ever'] = (trend[:,None]*above<0).any(1)
    for t in [5,15,30]:
        z = above[:,t-1]
        for name,sign in [('trend',trend),('fade',-trend),('called',side)]:
            a[name+str(t)] = z*sign>0
        np.testing.assert_array_equal(a['dir'+str(t)],np.sign(z)*side)
    return a


def run(dest):
    verify('LOCK','LABELS','RESULTS','SIGN','DIAGNOSTIC')
    with ProcessPoolExecutor(2) as pool:
        a = pd.concat(pool.map(part,[(k,y) for k in ['bn','okx'] for y in (2024,2025)]))
    new = a.columns[a.columns.get_loc('other_ever'):]
    rows = []
    for (venue,model,delay),g in a.groupby(['venue','model','delay']):
        for side in (0,1,-1):
            q = g if side==0 else g[g.side==side]
            assert sum(q.both_ever|q.only_called|q.only_other|q.flat_all)==len(q)
            assert sum(q.any_positive)==sum(q.only_called)+sum(q.both_ever)
            rows.append(dict(venue=venue,model=model,delay=delay,side=side,n=len(q),
                             any_positive=sum(q.any_positive),**{k:int(q[k].sum()) for k in new}))
    f = pd.DataFrame(rows)
    print(f[(f.side==0)&(f.delay==89)].to_string(index=False))
    f.to_csv(dest,index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
