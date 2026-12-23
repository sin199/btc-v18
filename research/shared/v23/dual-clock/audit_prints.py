"""Independent receipt reconstruction from paired records and source-valid minutes."""
from collections import Counter
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
import re
from dual import ROOT,Path,sys,read,oi,pd,np,check,BASE
from audit_approach import prior

OUT = ROOT/'results'
BJ = ZoneInfo('Asia/Shanghai')
PERIODS = dict(main=[2024,2025],first=[2024],second=[2025],recent=[2026],extra=[1222])


def stamp(s):
    return int(pd.Timestamp(s,tz='UTC').timestamp())//86400


WINDOW = {2024:stamp('2024-09-17'),2025:stamp('2025-09-17'),
          2026:stamp('2026-09-17'),1222:stamp('2026-12-16')}


def tapes(alerts):
    events = set(alerts[alerts.method!='price20'].t)
    due = {int(t+d+lag) for t in events for d in (15000,89000) for lag in (0,900000)}
    dates = Counter(datetime.fromtimestamp(t/1000,timezone.utc).date().isoformat() for t in due)
    refs = read(ROOT/'prints/sources.csv')
    assert dates==refs.set_index('date').lookups.to_dict() and refs.date.is_unique
    for r in refs.itertuples():
        assert re.fullmatch('[0-9a-f]{64}',r.sha256) and r.rows>0
        assert r.url=='https://data.binance.vision/data/futures/um/daily/aggTrades/BTCUSDT/BTCUSDT-aggTrades-'+r.date+'.zip'
    table = read(ROOT/'prints/prints.csv')
    assert set(table.due)==due and table.due.is_unique
    result = {}
    for folder in [BASE/'trades',BASE/'price_trades',ROOT/'prints']:
        for r in read(folder/'prints.csv').itertuples():
            assert r.before_id+1==r.id and r.before_ms<r.due<=r.ms and min(r.before_px,r.px)>0
            item = (r.ms,r.px,r.id)
            assert result.setdefault(r.due,item)==item
    return result


def check_ledger():
    sources = []
    for key,p in [('dual',ROOT/'locked/alerts.csv'),('balanced',ROOT/'supplement/balanced.csv'),
                  ('price20',BASE/'locked/calls.csv.gz')]:
        a = read(p)
        a = a[a.venue=='bn']
        if key=='price20':
            a = a[a.price20].assign(route='R')
        sources.append(a[['t','j','year','side','route']].assign(method=key))
    events = pd.concat(sources,ignore_index=True)
    lookup = tapes(events)
    f = read(OUT/'ledger.csv')
    groups = events.set_index(['t','method'])
    assert len(f)==len(events)*2 and not f.duplicated(['method','t','delay']).any()
    for d in [15,89]:
        df = f[f.delay==d]
        assert set(zip(df.t,df.method))==set(groups.index)
    records = []
    for y,g in f.groupby('year'):
        b,m,v,_ = oi.market('bn',y)
        fees = {}
        if y!=1222:
            fees = prior.cash('bn',y,b)
        else:
            for folder in ['receipt-extension','delay-attribution']:
                for item in read(ROOT.parent/folder/'data/funding.csv').query("venue=='bn'").itertuples():
                    fees[item.stamp] = item.rate*item.mark
        start = int(b.t.iat[0])-300000
        errors = [0.]
        for r in g.itertuples():
            ref = groups.loc[(r.t,r.method)]
            assert (r.side,r.j,y,r.route)==(ref.side,ref.j,ref.year,ref.route)
            assert r.day==(r.t-1)//86400000 and r.block==1+(r.day-WINDOW[y])//30
            assert r.receipt==r.t+r.delay*1000
            assert pd.Timestamp(r.receipt_bj)==pd.Timestamp(r.receipt,unit='ms',tz='UTC').tz_convert(BJ)
            valid = True
            for name,due in [('entry',r.receipt),('exit',r.receipt+900000)]:
                ms,px,_ = lookup[due]
                assert (getattr(r,name+'_ms'),getattr(r,name+'_px'))==(ms,px)
                ix = (ms-start)//60000
                late = ms>due+5000 or ms//60000!=due//60000
                assert late==getattr(r,'late_'+name)
                valid &= not late and m[ix,2]<=px<=m[ix,1]
            assert valid!=r.unavailable
            ix = (r.t-start)//60000
            signal = 1 if m[ix-1,3]>=m[ix-5,0] else -1
            hour = 1 if m[ix-1,3]>=m[ix-60,0] else -1
            delta = r.exit_px-r.entry_px
            for name,target in [('right',r.side),('long',1),('short',-1),
                                ('trend5',signal),('fade5',-signal),('trend60',hour)]:
                assert getattr(r,name)==(valid and target*delta>0)
            assert r.flat==(valid and not delta)
            if not valid:
                assert np.isnan([r.gross,r.fund,r.net,r.stress]).all()
                continue
            event = (r.entry_ms//28800000+1)*28800000
            assert (event<=r.exit_ms)==r.fund_event
            amount = fees[event] if event<=r.exit_ms else 0
            ratio = r.exit_px/r.entry_px
            gross = 10000*r.side*(ratio-1)
            paid = 10000*r.side*amount/(r.entry_px/10000)
            errors.extend([abs(gross-r.gross),abs(paid-r.fund),abs(gross-paid-(1+ratio)*7-r.net),
                           abs(gross-paid-(1+ratio)*15-r.stress)])
        assert max(errors)<1e-8
        records.append(dict(year=y,observations=len(g),unavailable=sum(g.unavailable),fund_events=sum(g.fund_event),
                            max_error_bp=max(errors)))
    return f,records


def stats(row,g):
    assert row.n==len(g)
    for key in 'right flat unavailable long short trend5 fade5 trend60 late_entry late_exit fund_event'.split():
        assert getattr(row,key)==sum(g[key])
    for key in 'gross fund net stress accuracy'.split():
        target = g.right if key=='accuracy' else g[key]
        np.testing.assert_allclose(getattr(row,key),target.mean(),atol=1.e-9,rtol=0)


def draw(g):
    weekly = np.zeros((104,3))
    for row in g.itertuples():
        weekly[(row.t-1-1726531200000)//604800000] += (1,row.right,row.fade5)
    rng = np.random.default_rng(23231)
    n,h,a = np.vstack([weekly[rng.integers(104,size=(250,104))].sum(1) for _ in range(40)]).T
    return h/n,(h-a)/n


def check_tables(f):
    f['month'] = [datetime.fromtimestamp(t/1000,BJ).strftime('%Y-%m') for t in f.receipt]
    for file,n in [('summary',90),('groups',300),('paired',18),('blocks',168),('calendar',132)]:
        table = read(OUT/(file+'.csv'))
        assert len(table)==n
        for row in table.itertuples():
            a = f[f.delay==row.delay]
            if file in ('blocks','calendar'):
                g = a[a.method==row.method]
                if file=='blocks':
                    g = g[(g.year==row.year)&(g.block==row.block)]
                    assert stamp(row.start)==WINDOW[row.year]+30*(row.block-1)
                else:
                    g = g[g.month==row.month_bj]
                assert row.long_n==sum(g.side==1) and row.short_n==sum(g.side==-1)
            else:
                a = a[a.year.isin(PERIODS[row.period])]
                if row.side:
                    a = a[a.side==row.side]
                g = a[a.method==row.method]
                ref = a[a.method=='price20']
                if file=='summary' and row.period!='extra':
                    days = dict(main=720,first=360,second=360,recent=90)[row.period]
                    assert abs(row.per30-len(g)*30/days)<1e-12
                if file=='groups':
                    g = {'added':g[~g.t.isin(ref.t)],'removed':ref[~ref.t.isin(g.t)],
                         'overlap':g[g.t.isin(ref.t)],'C':g[g.route=='C'],'R':g[g.route=='R']}[row.group]
                if file=='paired':
                    assert row.n==len(g)
                    p,delta = draw(g)
                    old,_ = draw(ref)
                    for key,x,est in [('accuracy',p,g.right.mean()),('vs_fade',delta,g.right.mean()-g.fade5.mean()),
                                      ('vs_price',p-old,g.right.mean()-ref.right.mean())]:
                        vals = [getattr(row,key+s) for s in ('','_lo','_hi')]
                        np.testing.assert_allclose(vals,[est,*np.percentile(x,[2.5,97.5])],atol=1e-12,rtol=0)
                    continue
            stats(row,g)


if __name__=='__main__':
    check('LOCK','BALANCED','PRINTS','RESULTS')
    f,records = check_ledger()
    check_tables(f)
    print(pd.DataFrame(records))
    pd.DataFrame(records).to_csv(Path(sys.argv[1]),index=False)
