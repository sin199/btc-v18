"""Additional single-tick direction and time-on-side diagnostics. No model selection."""
from leg import ROOT,sys,Path,market,pd,np,read,verify,GZIP,ProcessPoolExecutor

KEYS = ['venue','year','model','delay','j','t','side','price','missing']


def inspect(pair):
    k,y = pair
    f = read(ROOT/'graded/ledger.csv.gz')
    a = f[(f.venue==k)&(f.year==y)&(f.bp==20)][KEYS].copy()
    b,m,v,_ = market(k,y)
    i = (a.j.values+1)*5+np.where(a.delay==89,2,1)
    marks = m[i[:,None]+np.arange(30),3].astype(np.int64)
    a['priced'] = ~a.missing
    a['entry_ms'] = a.t+np.where(a.delay==89,120000,60000)
    s = np.sign(marks-a.price.values[:,None])*a.side.values[:,None]
    s[a.missing.values,:] = 0
    for t in [5,15,30]:
        a['dir'+str(t)] = s[:,t-1]
    a['minutes'] = (s>0).sum(1)
    a['any_positive'] = a.minutes.gt(0)
    a['majority'] = a.minutes.ge(16)
    a['three'] = np.all(s[:,[4,14,29]]>0,axis=1)
    # Re-read each minute by wall clock, including clocks shared across both models.
    first = b.t.iat[0]-300000
    for r in a.itertuples():
        assert r.priced==v[r.j]
        if not r.priced:
            continue
        stamp = (r.t+r.delay*1000+59999)//60000*60000
        assert stamp==r.entry_ms
        p = int(m[(stamp-first)//60000,0])
        assert p==r.price
        above = []
        for n in range(1,31):
            close = int(m[(stamp+n*60000-first)//60000-1,3])
            side = r.side*((close>p)-(close<p))
            if n in (5,15,30):
                assert side==getattr(r,'dir'+str(n))
            above.append(side>0)
        assert (r.minutes,r.any_positive,r.majority,r.three)==(
            sum(above),any(above),sum(above)>15,above[4] and above[14] and above[-1])
    return a


def run(out):
    verify('LOCK','LABELS','RESULTS','AUDIT','SIGN')
    with ProcessPoolExecutor(2) as pool:
        f = pd.concat(pool.map(inspect,[(k,y) for k in ['bn','okx'] for y in (2024,2025)]),
                      ignore_index=True)
    assert not f.duplicated(['venue','model','delay','t']).any()
    rows = []
    for (venue,model,delay),g in f.groupby(['venue','model','delay']):
        for side in (0,1,-1):
            a = g[g.side==side] if side else g
            rec = dict(venue=venue,model=model,delay=delay,side=side,n=len(a),missing=sum(a.missing),
                       mean_minutes=a.minutes[a.priced].mean(),any_positive=sum(a.any_positive),
                       majority=sum(a.majority),three=sum(a.three))
            for t in (5,15,30):
                z = a['dir'+str(t)]
                rec['hit'+str(t)] = int(sum(z>0))
                rec['flat'+str(t)] = int(sum((z==0)&a.priced))
                rec['accuracy'+str(t)] = float((z>0).mean())
            rows.append(rec)
    out.mkdir(exist_ok=False)
    table = pd.DataFrame(rows)
    f.to_csv(out/'rows.csv.gz',index=False,compression=GZIP)
    table.to_csv(out/'summary.csv',index=False)
    print(table[table.side==0].round(4).to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
