"""Aggregate trade receipt ledger, direction and settlement. Only F20 timestamps are repriced."""
from select20 import ROOT,LAST,OLD,PERIODS,WINDOWS,DAY,MIN,day0,np,pd,read,check,sys,Path
from reach_data import market,funding,TAIL
from score_reversal import cashflows

COUNTS = ('right flat unavailable fade5 trend5 trend60 long short minute_hit proxy_lost proxy_gained '
          'fund_event late_entry late_exit').split()


def value(frame,b,m,fees,tape,delay):
    g = frame.copy()
    j = g.j.values
    assert (b.t.values[j]==g.t).all()
    g['delay'] = delay
    g['receipt'] = g.t+delay*1000
    ok = np.ones(len(g),bool)
    for name,start in [('entry',g.receipt),('exit',g.receipt+15*MIN)]:
        raw = tape.loc[start]
        assert (raw.before_id+1==raw.id).all()
        assert ((raw.before_ms<raw.index)&(raw.ms>=raw.index)).all()
        price = raw.px.values
        g[name+'_px'] = price
        g[name+'_ms'] = raw.ms.values
        wait = raw.ms.values-start.values
        g[name+'_wait'] = wait
        g['late_'+name] = (wait>5000)|(raw.ms.values//MIN!=start.values//MIN)
        ix = ((raw.ms.values-b.t.iat[0])//MIN+5).astype(int)
        g[name+'_mismatch'] = (m[ix,2]>price)|(m[ix,1]<price)
        ok &= ~(g['late_'+name]|g[name+'_mismatch']).values
    g['unavailable'] = ~ok
    change = np.sign(g.exit_px-g.entry_px).values
    g['right'] = ok&(change==g.side)
    g['flat'] = ok&(change==0)
    for name,k in [('trend5',0),('trend60',11)]:
        follow = np.where(b.close.values[j]>=b.open.values[j-k],1,-1)
        g[name] = ok&(change==follow)
        if not k:
            g['fade5'] = ok&(change==-follow)
    g['long'] = ok&(change>0)
    g['short'] = ok&(change<0)
    ticks = np.array(sorted(fees),dtype=np.int64)
    payments = np.r_[0.,np.cumsum([fees[t] for t in ticks])]
    l = ticks.searchsorted(g.entry_ms,'right')
    r = ticks.searchsorted(g.exit_ms,'right')
    g['fund_event'] = ok&(l!=r)
    g['gross'] = np.where(ok,g.side*1e4*(g.exit_px-g.entry_px)/g.entry_px,np.nan)
    g['fund'] = np.where(ok,g.side*1e8*(payments[r]-payments[l])/g.entry_px,np.nan)
    for name,cost in [('net',7),('stress',15)]:
        g[name] = g.gross-g.fund-cost*(1+g.exit_px/g.entry_px)
    return g


def ledger():
    q = read(ROOT/'locked/calls.csv.gz').query("venue=='bn' & (f20 | price20)")
    trades = pd.concat([read(ROOT/k/'prints.csv') for k in ['trades','price_trades']]).set_index('due')
    assert trades.index.is_unique and len(trades)==len(q)*4
    manifest = pd.concat([read(ROOT/k/'sources.csv') for k in ['trades','price_trades']])
    assert manifest.groupby('date').sha256.nunique().max()==1
    controls = read(OLD/'results/ledger.csv.gz').query("venue=='bn'").set_index(['t','delay'])
    frames = []
    for year,f in q.groupby('year'):
        b,m,_,_ = market('bn',year)
        fees = funding('bn',b) if year==TAIL else cashflows('bn',year,b,f.t)
        for d in (15,89):
            g = value(f,b,m,fees,trades,d)
            pairs = pd.MultiIndex.from_frame(g[['t','delay']])
            g['minute_hit'] = controls.loc[pairs,'right'].values
            g['proxy_lost'] = g.minute_hit&~g.right
            g['proxy_gained'] = ~g.minute_hit&g.right
            frames.append(g)
    a = pd.concat(frames,ignore_index=True).sort_values(['t','delay'])
    a['close_utc'] = pd.to_datetime(a.t,unit='ms',utc=True)
    a['close_bj'] = a.close_utc.dt.tz_convert('Asia/Shanghai')
    orig = read(LAST/'delivery/events.csv').query("clock=='reference'").set_index(['t','delay'])
    overlap = a[a.strict].set_index(['t','delay'])
    for src,dst in [('entry_px','entry_px'),('exit_px','exit_px'),('side','side'),('print_hit','right'),
                    ('print_fade','fade5'),('unpriced','unavailable')]:
        np.testing.assert_array_equal(orig.loc[overlap.index,src],overlap[dst])
    return a


def describe(g):
    return dict(n=len(g),priced=sum(~g.unavailable),**{k:int(g[k].sum()) for k in COUNTS},
                acc=g.right.mean(),priced_acc=g.right[~g.unavailable].mean(),
                gross=g.gross.mean(),fund=g.fund.mean(),net=g.net.mean(),stress=g.stress.mean(),
                pos_net=(g.net>0).sum(),median_wait=g.entry_wait.median())


def confidence(g,mult):
    week = ((g.day-day0('2024-09-17'))//7).values
    totals = np.stack([np.bincount(week,weights=col,minlength=104) for col in
                       [np.ones(len(g)),g.right,g.fade5]],axis=1)
    n,hit,fade = (mult@totals).T
    ok = n>0
    lo,hi = np.quantile(hit[ok]/n[ok],[.025,.975])
    l,h = np.quantile((hit[ok]-fade[ok])/n[ok],[.025,.975])
    return dict(draws=sum(ok),low=lo,high=hi,delta=g.right.mean()-g.fade5.mean(),
                delta_low=l,delta_high=h)


def ablation(allrows,mult,out):
    comparison,intervals = [],[]
    for delay,f in allrows.groupby('delay'):
        for p,ys in PERIODS.items():
            a = f[f.year.isin(ys)]
            for s in (0,1,-1):
                g = a[a.side==s] if s else a
                key = dict(period=p,delay=delay,side=s)
                categories = {'both':g.f20&g.price20,'f20_only':~g.price20,'price_only':~g.f20,
                              'f20':g.f20,'price20':g.price20}
                for tag,flag in categories.items():
                    comparison.append(dict(**key,method=tag,**describe(g[flag])))
                if p!='main':
                    continue
                w = ((g.day-day0('2024-09-17'))//7).values
                flags = [g.price20,g.price20&g.right,g.f20,g.f20&g.right]
                totals = np.stack([np.bincount(w,weights=flag,minlength=104) for flag in flags],axis=1)
                n,x,m,y = (mult@totals).T
                mask = (n>0)&(m>0)
                diff = x[mask]/n[mask]-y[mask]/m[mask]
                lo,hi = np.quantile(diff,[.025,.975])
                delta = g.right[g.price20].mean()-g.right[g.f20].mean()
                intervals.append(dict(**key,draws=len(diff),price_minus_f20=delta,low=lo,high=hi))
    pd.DataFrame(comparison).to_csv(out/'ablation.csv',index=False)
    pd.DataFrame(intervals).to_csv(out/'difference.csv',index=False)


def run(out):
    check('LOCK','SECONDARY','TRADES')
    allrows = ledger()
    q = allrows[allrows.f20]
    stats,paired,by_month,parts = [],[],[],[]
    idx = np.random.default_rng(2320).integers(104,size=(10000,104))
    mult = np.stack([np.bincount(row,minlength=104) for row in idx])
    for d,f in q.groupby('delay'):
        for period,ys in PERIODS.items():
            a = f[f.year.isin(ys)]
            days = sum(WINDOWS[y][1] for y in ys)
            for side in [0,1,-1]:
                g = a[a.side==side] if side else a
                key = dict(period=period,delay=d,side=side)
                metrics = describe(g)
                stats.append(dict(**key,days=days,monthly=len(g)*30/days if days>=30 else np.nan,**metrics))
                if period=='main':
                    paired.append(dict(**key,**metrics,**confidence(g,mult)))
                for retained in [True,False]:
                    parts.append(dict(**key,retained=retained,**describe(g[g.strict==retained])))
        for (y,block),g in f.groupby(['year','block']):
            start = pd.Timestamp(WINDOWS[y][0])+pd.Timedelta(days=30*(block-1))
            by_month.append(dict(delay=d,year=y,block=block,start=str(start.date()),days=7 if y==1222 else 30,
                                 active_days=g.day.nunique(),nlong=sum(g.side==1),nshort=sum(g.side==-1),
                                 right_long=sum(g.right&(g.side==1)),right_short=sum(g.right&(g.side==-1)),
                                 **describe(g)))
    out.mkdir(exist_ok=False)
    q.to_csv(out/'ledger.csv',index=False)
    allrows[allrows.price20].to_csv(out/'price_ledger.csv',index=False)
    ablation(allrows,mult,out)
    for name,table in [('summary',stats),('blocks',by_month),('change',parts),('paired',paired)]:
        pd.DataFrame(table).to_csv(out/(name+'.csv'),index=False)
    h = pd.DataFrame(paired).query('delay==89').set_index('side')
    rules = [('20 per 30 days',h.loc[0,'n']>=480),('both n>=40',h.n[[-1,1]].min()>=40),
             ('each and total >=70%',h.acc.min()>=.70),('each and total lower >60%',h.low.min()>.60),
             ('paired vs fade lower >0',h.loc[0,'delta_low']>0)]
    pd.DataFrame(rules,columns=['check','pass']).to_csv(out/'checks.csv',index=False)
    print(h[['n','priced','right','acc','fade5','low','high','delta_low','delta_high','net']].round(4))
    print(rules)


if __name__=='__main__':
    run(Path(sys.argv[1]))
