"""Recover both sets of quotes from adjacent IDs and reconstruct P&L and intervals independently."""
from collections import Counter
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
import re
from models import ROOT,DUAL,Path,sys,read,oi,pd,np,check,BASE
from audit_approach import prior

BJ = ZoneInfo('Asia/Shanghai')
PERIODS = dict(main=[2024,2025],first=[2024],second=[2025],recent=[2026],tail=[1222],spring=[2023])


def stamp(s):
    return int(pd.Timestamp(s,tz='UTC').timestamp())//86400


WINDOW = {2023:stamp('2024-03-16'),2024:stamp('2024-09-17'),2025:stamp('2025-09-17'),
          2026:stamp('2026-09-17'),1222:stamp('2026-12-16')}


def sources():
    tapes,digests = {},{}
    for folder in [BASE/'trades',BASE/'price_trades',DUAL/'prints',ROOT/'prints',ROOT/'more']:
        table = read(folder/'prints.csv')
        refs = read(folder/'sources.csv')
        assert table.due.is_unique and refs.date.is_unique
        frequency = Counter(datetime.fromtimestamp(t/1000,timezone.utc).date().isoformat() for t in table.due)
        assert frequency==refs.set_index('date').lookups.to_dict()
        for rec in refs.itertuples():
            assert rec.url=='https://data.binance.vision/data/futures/um/daily/aggTrades/BTCUSDT/BTCUSDT-aggTrades-'+rec.date+'.zip'
            assert re.fullmatch('[0-9a-f]{64}',rec.sha256) and rec.rows>0
            assert digests.setdefault(rec.date,rec.sha256)==rec.sha256
        for r in table.itertuples():
            assert r.before_ms<r.due<=r.ms and r.before_id+1==r.id and min(r.before_px,r.px)>0
            assert tapes.setdefault(r.due,(r.ms,r.px,r.id))==(r.ms,r.px,r.id)
    return tapes


def frames():
    cases = []
    for sample,method,folder in [('locked','gate','results'),('rolling','blend','supplemental')]:
        sel = read(ROOT/sample/'alerts.csv').query("venue=='bn'").sort_values('t')
        f = read(ROOT/folder/'ledger.csv')
        assert len(f)==len(sel)*2 and not f.duplicated(['t','delay']).any()
        for d in [15,89]:
            g = f[f.delay==d].sort_values('t')
            for key in ['j','t','year','side','ix','day','block','m0',method]:
                np.testing.assert_array_equal(g[key],sel[key])
        take = f[f[method]].assign(method=method)
        ref = f[f.m0].assign(method='price20')
        cases.append(pd.concat([take,ref],ignore_index=True))
    return cases


def verify_ledger(cases):
    lookup = sources()
    df = pd.concat(cases,ignore_index=True)
    assert df.groupby(['t','delay'])[['entry_ms','exit_ms','entry_px','exit_px','side','right','net']].nunique().max().max()<=1
    f = df.drop_duplicates(['t','delay'])
    records = []
    for y,g in f.groupby('year'):
        b,m,v,_ = oi.market('bn',y)
        fees = {}
        if y==2023:
            rates = read(ROOT.parent/'timing/data/funding.csv').query("venue=='bn'")
            closes = b.set_index('t').close
            for item in rates.itertuples():
                if item.stamp in closes.index:
                    assert abs(item.stamp-item.time_ms)<=1000
                    fees[item.stamp] = item.rate*closes.at[item.stamp]
        elif y!=1222:
            fees = prior.cash('bn',y,b)
        else:
            for folder in ['receipt-extension','delay-attribution']:
                for item in read(ROOT.parent/folder/'data/funding.csv').query("venue=='bn'").itertuples():
                    fees[item.stamp] = item.rate*item.mark
        start = int(b.t.iat[0])-300000
        errors = [0.]
        for r in g.itertuples():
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
    return records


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
    rng = np.random.default_rng(23046)
    n,h,a = np.vstack([weekly[rng.integers(104,size=(250,104))].sum(1) for _ in range(40)]).T
    return h/n,(h-a)/n


def verify_tables(case,folder,method):
    f = case.copy()
    f['month'] = [datetime.fromtimestamp(t/1000,BJ).strftime('%Y-%m') for t in f.receipt]
    sizes = [72,108,12,124,88] if method=='gate' else [30,90,6,56,44]
    for tag,size in zip(('summary','change','paired','blocks','calendar'),sizes):
        tab = read(ROOT/folder/(tag+'.csv'))
        assert len(tab)==size
        for r in tab.itertuples():
            a = f[f.delay==r.delay]
            if tag in ['blocks','calendar']:
                g = a[a.method==r.method]
                if tag=='blocks':
                    g = g[(g.year==r.year)&(g.block==r.block)]
                    assert stamp(r.start)==WINDOW[r.year]+(r.block-1)*30
                else:
                    g = g[g.month==r.month_bj]
                assert r.long_n==sum(g.side==1) and r.short_n==sum(g.side==-1)
            else:
                a = a[a.year.isin(PERIODS[r.period])]
                if r.side:
                    a = a[a.side==r.side]
                g = a[a.method==r.method]
                b = a[a.method=='price20']
                if tag=='summary' and r.period!='tail':
                    n = dict(main=720,first=360,second=360,recent=90,spring=90)[r.period]
                    assert abs(r.per30-len(g)*30/n)<1e-12
                if tag=='change':
                    g = {'common':g[g.t.isin(b.t)],'added':g[~g.t.isin(b.t)],'lost':b[~b.t.isin(g.t)]}[r.group]
                if tag=='paired':
                    assert r.n==len(g)
                    p,d = draw(g)
                    ref,_ = draw(b)
                    for name,values,delta in [('accuracy',p,g.right.mean()),('vs_fade',d,g.right.mean()-g.fade5.mean()),
                                              ('vs_price',p-ref,g.right.mean()-b.right.mean())]:
                        result = [getattr(r,name+s) for s in ('','_lo','_hi')]
                        np.testing.assert_allclose(result,[delta,*np.percentile(values,[2.5,97.5])],atol=1e-12,rtol=0)
                    continue
            stats(r,g)


if __name__=='__main__':
    check('RESULTS','SUPPLEMENT','PRINTS','MORE')
    cases = frames()
    stats_table = verify_ledger(cases)
    for f,k,m in zip(cases,['results','supplemental'],['gate','blend']):
        verify_tables(f,k,m)
    pd.DataFrame(stats_table).to_csv(Path(sys.argv[1]),index=False)
    print(pd.DataFrame(stats_table))
