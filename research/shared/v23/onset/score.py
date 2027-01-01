"""O12 offline paired event scoring, negative control and arrival-clock economics."""
import sys
import hashlib
from pathlib import Path
import numpy as np
import pandas as pd
from events import M, pivots

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'d8'))
from pricing import _archive, SLOT, prices
from engine import amount

DAY = 1440*M
METHODS = ('V15','Radar','Union','V16','V17.1','R15x','R17x','W','O12')
KEY = ['period','venue','method','delay']


def inputs(venue, period):
    if period == '90d':
        a,b,c,f = _archive(venue)
        return pd.Series(c, index=np.arange(a-4*M,b+1,M)), f
    c = pd.read_csv(HERE/f'inputs/{venue}-1m.csv.gz', index_col='t').close
    f = pd.read_csv(HERE/f'inputs/{venue}-funding.csv', index_col='t')
    assert (np.diff(f.index) == SLOT).all()
    return c, f.rate*f.mark


def match(arrival, events):
    """Return index of paired event per warning. No second chance after a wrong call."""
    pair = np.full(len(arrival), -1)
    lo = np.searchsorted(arrival, events['pivot']-25*M)
    hi = np.searchsorted(arrival, events['pivot']-5*M, side='right')
    next_free = 0
    for k,(a,b) in enumerate(zip(lo, hi)):
        j = max(next_free, a)
        if j < b:
            pair[j] = k
            next_free = j+1
    return pair


def null(t, s, e, seed, n=1000):
    """Rotate all signs as a block within each UTC day on eligible grid positions."""
    rnd = np.random.default_rng(seed)
    rows = np.arange(n+1)
    base = np.zeros((n+1, len(t)), np.int8)
    _, first, lengths = np.unique(t//DAY, return_index=True, return_counts=True)
    for a, width in zip(first, lengths):
        idx = a+np.flatnonzero(s[a:a+width])
        delta = np.r_[0, rnd.integers(width, size=n)]
        moved = a+(idx[None,:]-a+delta[:,None])%width
        base[rows[:,None], moved] = s[idx]
    assert np.array_equal(base[0], s)
    for d in (2,5):
        full = base.copy()
        right = np.zeros(n+1, int)
        paired = np.zeros(n+1, int)
        lo = np.searchsorted(t+d*M, e['pivot']-25*M)
        hi = np.searchsorted(t+d*M, e['pivot']-5*M, side='right')
        for a,b,side in zip(lo, hi, e.side):
            assert a < b
            j = a+np.argmax(full[:,a:b] != 0, axis=1)
            right += full[rows,j] == side
            paired += full[rows,j] != 0
            full[rows,j] = 0
        yield d, right, paired


def economics(c, f, t, delay, venue, period):
    arrival = t+delay*M
    entry = c.loc[arrival].to_numpy()
    due = (arrival//SLOT+1)*SLOT
    out = dict(entry=entry)
    for h in (30,60):
        end = arrival+h*M
        endpx = c.loc[end].to_numpy()
        charge = np.where(due<=end, f.reindex(due).to_numpy(), 0.)*1e4/entry
        assert np.isfinite(charge).all()
        if period == '90d':
            check = prices(venue,t,h,delay)
            assert check.reason.eq('').all()
            np.testing.assert_array_equal(check[['entry','exit_px','fund_bp']],
                                          np.column_stack([entry,endpx,charge]))
        out['end'+str(h)] = endpx
        out['fund'+str(h)] = charge
    return pd.DataFrame(out)


def ledger(t, s, trend, delay, e, px):
    idx = np.flatnonzero(s)
    times, side = t[idx], s[idx]
    a = times+delay*M
    pair = match(a,e)
    early = pair >= 0
    p, c, y = e['pivot'].to_numpy(), e.cross.to_numpy(), e.side.to_numpy()
    last = np.searchsorted(p, a, side='right')-1
    follow = ~early & (last >= 0) & (a < c[last])
    ref = np.where(follow, last, pair)
    wave = np.where(ref >= 0, y[ref], 0)
    state = np.select([early & (wave == side), early, follow], ['hit','wrong','follow'], 'other')
    r = pd.DataFrame(dict(t=times,arrival=a,side=side,trend=trend[idx],state=state,
                         pivot=np.where(ref>=0,p[ref],0),cross=np.where(ref>=0,c[ref],0),
                         wave=wave,lead=np.where(ref>=0,(p[ref]-a)/M,np.nan)))
    r = pd.concat([r,px.iloc[idx].reset_index(drop=True)],axis=1)
    r['day'] = pd.to_datetime(r.t,unit='ms',utc=True).dt.strftime('%Y-%m-%d')
    for h in ('30','60'):
        end = r['end'+h]
        r['gross'+h] = side*(end/r.entry-1)*1e4
        r['net'+h] = amount(r.entry,end,side,5,2)-side*r['fund'+h]
        r['stress'+h] = amount(r.entry,end,side,10,5)-side*r['fund'+h]
    return r


def summarize(r, e, right, pairs):
    h = r.state == 'hit'
    w = r.state == 'wrong'
    f = r.state == 'follow'
    a = h | w
    assert h.sum() == right[0] and a.sum() == pairs[0]
    den = len(e)+len(r)
    z = dict(events=len(e), alerts=len(r), hits=h.sum(), wrong=w.sum(),
             miss=len(e)-a.sum(), follow=f.sum(), follow_right=(f & r.side.eq(r.wave)).sum(),
             other=(~a & ~f).sum(), lead_median=r.lead[h].median(),
             precision=h.mean(), recall=h.sum()/len(e), f1=2*h.sum()/den,
             long_alerts=r.side.eq(1).sum(), short_alerts=r.side.eq(-1).sum(),
             up_events=e.side.eq(1).sum(), down_events=e.side.eq(-1).sum(),
             up_hits=(h & r.side.eq(1)).sum(), down_hits=(h & r.side.eq(-1)).sum(),
             trend_hits=(a & r.trend.eq(r.wave)).sum(), fade_hits=(a & r.trend.eq(-r.wave)).sum(),
             flat_trend=(a & r.trend.eq(0)).sum(),
             hits_null50=np.median(right[1:]), hits_null95=np.quantile(right[1:],.95,method='higher'),
             paired_null50=np.median(pairs[1:]), paired_null95=np.quantile(pairs[1:],.95,method='higher'),
             null_f1_95=2*np.quantile(right[1:],.95,method='higher')/den)
    for k in ('30','60'):
        z['acc'+k] = (r['gross'+k]>0).mean()
        z['gross'+k] = r['gross'+k].mean()
        z['net'+k] = r['net'+k].mean()
        z['stress'+k] = r['stress'+k].mean()
        z['trend_acc'+k] = ((r['end'+k]-r.entry)*r.trend>0).mean()
        z['fade_acc'+k] = ((r['end'+k]-r.entry)*r.trend<0).mean()
        z['long_ok'+k] = ((r['gross'+k]>0)&(r.side==1)).sum()
        z['short_ok'+k] = ((r['gross'+k]>0)&(r.side==-1)).sum()
    return z


def by_day(e, r, t):
    days = np.unique(t//DAY)
    def count(a, value=None):
        y = np.searchsorted(days,np.asarray(a)//DAY)
        return np.bincount(y, weights=value, minlength=len(days))
    h = r[r.state=='hit']
    return np.stack([count(e['pivot']), count(r.t), count(h['pivot']),
                     count(r.t,r.gross30>0), count(r.t,r.net30),
                     count(r.t,r.state.isin(['hit','wrong']))],axis=1)


def blocks(by_method, tag):
    # Calendar-day bootstrap. Event counts grouped by pivot, alerts and PnL by T.
    n = len(by_method['O12'])
    draws = np.random.default_rng(12301).integers(n, size=(3000,n))
    stats = {}
    def ratio(a,b):
        return np.divide(a,b,out=np.full(len(a),np.nan),where=b>0)
    for m,x in by_method.items():
        events,alerts,hits,ok,net,timed = x[draws].sum(1).T
        stats[m] = dict(f1=ratio(2*hits,events+alerts), acc30=ratio(ok,alerts),
                        net30=ratio(net,alerts), paired_rate=ratio(timed,alerts))
    for m, values in stats.items():
        row = dict(tag,method=m)
        for name,val in values.items():
            row[name+'_lo'],row[name+'_hi'] = np.nanquantile(val,[.025,.975])
        row['o12_minus_f1_lo'],row['o12_minus_f1_hi'] = np.nanquantile(
            stats['O12']['f1']-values['f1'],[.025,.975])
        row['zero_alert_draws'] = np.isnan(values['acc30']).sum()
        yield row


def changes(data, tag):
    def paired(r):
        return r[r.state.isin(['hit','wrong'])].set_index('pivot').state
    q = paired(data['O12'])
    for m,r in data.items():
        if m == 'O12':
            continue
        a,b = paired(r).align(q, fill_value='miss')
        change = dict(tag,baseline=m, alert_change=len(data['O12'])-len(r),
                      hit_change=(b=='hit').sum()-(a=='hit').sum())
        for before in ('miss','wrong','hit'):
            for after in ('miss','wrong','hit'):
                change[before+'_to_'+after] = ((a==before)&(b==after)).sum()
        # Both missed is not observed in either event index. Omit instead of reporting zero.
        del change['miss_to_miss']
        yield change


def save(f, path):
    if path.suffix == '.gz':
        f.to_csv(path,index=False,float_format='%.10g',compression={'method':'gzip','mtime':0})
    else:
        f.to_csv(path,index=False,float_format='%.8f')


def run(dst):
    dst.mkdir(parents=True, exist_ok=True)
    for line in (HERE/'LOCK.sha256').read_text().splitlines():
        sha, name = line.split()
        assert hashlib.sha256((HERE/name).read_bytes()).hexdigest() == sha, name
    grid = pd.read_csv(HERE/'locked.csv.gz')
    waves, records, stats, monthly, intervals, shifts = [], [], [], [], [], []
    for i,((p,v),g) in enumerate(grid.groupby(['period','venue'])):
        t = g.t.to_numpy()
        assert (np.diff(t) == 5*M).all()
        c, f = inputs(v,p)
        assert t[-1]+85*M <= c.index[-1]
        raw = pivots(c)
        e = raw[raw['pivot'].between(t[0]+30*M,t[-1]+7*M)].reset_index(drop=True)
        waves.append(e.assign(period=p,venue=v))
        res = {d:{} for d in (2,5)}
        px = {d:economics(c,f,t,d,v,p) for d in res}
        for j,m in enumerate(METHODS):
            if g[m].isna().all():
                continue
            s = g[m].to_numpy(int)
            assert np.isin(s,[-1,0,1]).all()
            for d,right,pairs in null(t,s,e,12000+i*100+j):
                r = ledger(t,s,g.trend.to_numpy(),d,e,px[d])
                tag = dict(period=p,venue=v,method=m,delay=d)
                res[d][m] = r
                records.append(r.assign(**tag))
                stats.append(dict(tag, **summarize(r,e,right,pairs)))
                for mo in sorted(set(pd.to_datetime(t,unit='ms').strftime('%Y-%m'))):
                    sub = r[r.day.str.startswith(mo)]
                    monthly.append(dict(tag,month=mo,full=mo in ('2026-10','2026-11'),alerts=len(sub),
                        hits=sub.state.eq('hit').sum(),wrong=sub.state.eq('wrong').sum(),
                        acc30=sub.gross30.gt(0).mean(),net30=sub.net30.mean(),stress30=sub.stress30.mean()))
        for d, by_m in res.items():
            tag = dict(period=p,venue=v,delay=d)
            intervals.extend(blocks({m:by_day(e,r,t) for m,r in by_m.items()},tag))
            shifts.extend(changes(by_m,tag))
        print(p,v,len(e),'episodes',flush=True)
    for name, data in [('events.csv',pd.concat(waves)),('alerts.csv.gz',pd.concat(records)),
                       ('summary.csv',stats), ('monthly.csv',monthly),
                       ('intervals.csv',intervals), ('changes.csv',shifts)]:
        save(pd.DataFrame(data),dst/name)


if __name__ == '__main__':
    run(Path(sys.argv[1]) if len(sys.argv)>1 else HERE/'results')
