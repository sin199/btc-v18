"""Second, scalar implementation of public-trade validation, cohort checks and paired calendar draws."""
from select20 import ROOT,LAST,read,np,pd,check,sys,Path
from reach_data import market
from audit_approach import prior
from collections import Counter
from datetime import datetime,timezone

DAY = 86400000
SLOT = DAY//3
PRICE = ROOT/'results'


def tape(folder,wanted):
    a = read(ROOT/folder/'prints.csv')
    manifest = read(ROOT/folder/'sources.csv')
    assert manifest.date.is_unique and manifest.sha256.str.fullmatch('[a-f0-9]{64}').all()
    assert all(r.url.endswith('/BTCUSDT/BTCUSDT-aggTrades-'+r.date+'.zip') for r in manifest.itertuples())
    counts = Counter(datetime.fromtimestamp(t/1000,timezone.utc).date().isoformat() for t in wanted)
    assert counts==manifest.set_index('date').lookups.to_dict()
    assert a.due.is_unique and set(a.due)==wanted
    result = {}
    for r in a.itertuples():
        assert r.before_ms<r.due<=r.ms and r.before_id==r.id-1 and min(r.before_px,r.px)>0
        result[r.due] = (r.ms,r.px)
    return result


def series():
    q = read(ROOT/'locked/calls.csv.gz').query("venue=='bn'")
    def endpoints(g):
        return {t+delay+offset for t in g.t for delay in [15000,89000] for offset in [0,900000]}
    primary = endpoints(q[q.f20])
    points = tape('trades',primary)
    points.update(tape('price_trades',endpoints(q[q.price20])-primary))
    a,b = [read(PRICE/f) for f in ('ledger.csv','price_ledger.csv')]
    for f,name in [(a,'f20'),(b,'price20')]:
        assert set(zip(f.t,f.delay))=={(t,d) for t in q[q[name]].t for d in (15,89)}
        assert len(f)==sum(q[name])*2
    combined = pd.concat([a,b]).drop_duplicates()
    assert not combined.duplicated(['t','delay']).any()
    assert len(combined)==2*(q.price20|q.f20).sum()
    source = q.set_index('t')
    stats = []
    for year,g in combined.groupby('year'):
        bars,m,_,_ = market('bn',year)
        start = int(bars.t.iat[0])-300000
        if year>2000:
            flows = prior.cash('bn',year,bars)
        else:
            flows = {}
            for path in ['receipt-extension','delay-attribution']:
                for item in read(ROOT.parent/path/'data/funding.csv').query("venue=='bn'").itertuples():
                    flows[item.stamp] = item.rate*item.mark
        errors = []
        for r in g.itertuples():
            event = source.loc[r.t]
            assert (event.side,event.year,event.j,event.f20,event.price20,event.strict)==(
                r.side,r.year,r.j,r.f20,r.price20,r.strict)
            assert r.receipt==r.t+r.delay*1000
            ptime,p = points[r.receipt]
            etime,end = points[r.receipt+900000]
            assert (ptime,p,etime,end)==(r.entry_ms,r.entry_px,r.exit_ms,r.exit_px)
            valid = True
            for target,ms,px in [(r.receipt,ptime,p),(r.receipt+900000,etime,end)]:
                ix = (ms-start)//60000
                valid &= (ms-target<=5000 and ms//60000==target//60000 and m[ix,2]<=px<=m[ix,1])
            assert valid!=r.unavailable
            k = (r.t-start)//60000
            short_frame = -1 if m[k-1,3]<m[k-5,0] else 1
            hour = -1 if m[k-1,3]<m[k-60,0] else 1
            for attr,side in [('right',r.side),('fade5',-short_frame),('trend5',short_frame),
                              ('trend60',hour),('long',1),('short',-1)]:
                assert getattr(r,attr)==(valid and (end-p)*side>0)
            assert r.flat==(valid and end==p)
            if not valid:
                assert np.isnan([r.gross,r.fund,r.net,r.stress]).all()
                continue
            next_event = (ptime//SLOT+1)*SLOT
            assert (next_event<=etime)==r.fund_event
            paid = r.side*flows[next_event]/(p/1e4)*1e4 if next_event<=etime else 0
            gross = (end/p-1)*1e4*r.side
            errors.extend([abs(gross-r.gross),abs(paid-r.fund),abs(r.net-(gross-paid-7*(1+end/p))),
                           abs(r.stress-(gross-paid-15*(1+end/p)))])
        assert max(errors)<1.e-8
        stats.append(dict(year=year,unique_rows=len(g),unavailable=sum(g.unavailable),
                          funding=sum(g.fund_event),max_error_bp=max(errors)))
    return a,b,stats


def weeks(g):
    z = np.zeros((104,3))
    for x in g.itertuples():
        w = (x.t-1-1726531200000)//604800000
        z[w] += [1,x.right,x.fade5]
    gen = np.random.default_rng(2320)
    n,hit,base = np.vstack([z[gen.integers(104,size=(200,104))].sum(1) for _ in range(50)]).T
    assert (n>0).all()
    return hit/n,(hit-base)/n


def totals(r,rows):
    assert r.n==len(rows)
    for name in ('right','flat','unavailable','fade5','trend5','trend60','long','short','minute_hit',
                 'fund_event','late_entry','late_exit','proxy_gained','proxy_lost'):
        assert getattr(r,name)==sum(rows[name])
    assert r.priced==(~rows.unavailable).sum()
    assert r.pos_net==sum(rows.net>0)
    for name in ['gross','fund','net','stress']:
        np.testing.assert_allclose(getattr(r,name),rows[name].mean(),atol=1e-9,rtol=0)
    np.testing.assert_allclose(r.acc,rows.right.mean(),atol=1e-12,rtol=0)


def verify(a,b):
    frames = dict(main=[2024,2025],first=[2024],second=[2025],recent=[2026],extra=[1222])
    for r in read(PRICE/'summary.csv').itertuples():
        def rows(x):
            ok = x.year.isin(frames[r.period])&(x.delay==r.delay)
            return x[ok&(x.side==r.side)] if r.side else x[ok]
        x,y = rows(a),rows(b)
        totals(r,x)
        tab = read(PRICE/'ablation.csv')
        for z in rows_for(tab,r).itertuples():
            totals(z,{'both':x[x.t.isin(y.t)],'f20':x,'price20':y,
                      'f20_only':x[~x.t.isin(y.t)],'price_only':y[~y.t.isin(x.t)]}[z.method])
        for z in rows_for(read(PRICE/'change.csv'),r).itertuples():
            totals(z,x[x.strict==z.retained])
        if r.period=='main':
            rate,diff = weeks(x)
            rate2,_ = weeks(y)
            c = rows_for(read(PRICE/'paired.csv'),r).iloc[0]
            t = rows_for(read(PRICE/'difference.csv'),r).iloc[0]
            expected = np.percentile([rate,diff,rate2-rate],[2.5,97.5],axis=1).T
            np.testing.assert_allclose(expected,[[c.low,c.high],[c.delta_low,c.delta_high],[t.low,t.high]],
                                       atol=1e-12,rtol=0)
    for r in read(PRICE/'blocks.csv').itertuples():
        x = a[(a.delay==r.delay)&(a.year==r.year)&(a.block==r.block)]
        totals(r,x)
        assert r.nlong==sum(x.side==1) and r.right_long==sum(x.right&(x.side==1))
        assert r.nshort==sum(x.side==-1) and r.right_short==sum(x.right&(x.side==-1))


def rows_for(tab,r):
    return tab[(tab.delay==r.delay)&(tab.side==r.side)&(tab.period==r.period)]


if __name__=='__main__':
    check('LOCK','SECONDARY','CLOCK_AUDIT','TRADES','RESULTS')
    main,price,report = series()
    verify(main,price)
    print(pd.DataFrame(report).to_string(index=False))
    pd.DataFrame(report).to_csv(Path(sys.argv[1]),index=False)
