"""Price each frozen alert once per latency, with matched calendar resampling across strategies."""
from dual import (ROOT,BASE,WINDOWS,PERIODS,read,pd,np,Path,sys,base,check,DAY,MIN,day0)
from arrival import value,market,cashflows,TAIL,funding

METHODS = ['dual','balanced','price20']
COUNT = 'right flat unavailable long short trend5 fade5 trend60 late_entry late_exit fund_event'.split()
MEAN = 'gross fund net stress'.split()
KEEP = 'year day t j side route delay receipt entry_ms entry_px exit_ms exit_px'.split()+COUNT+MEAN


def ledger():
    tape = read(ROOT/'prints/prints.csv').set_index('due')
    assert tape.index.is_unique
    samples = []
    for method,path in [('dual','locked/alerts.csv'),('balanced','supplement/balanced.csv')]:
        f = read(ROOT/path).query("venue=='bn'").copy()
        samples.append(f.assign(method=method))
    allrows = pd.concat(samples,ignore_index=True)
    parts = []
    for y,f in allrows.groupby('year'):
        b,m,_,_ = market('bn',y)
        fees = funding('bn',b) if y==TAIL else cashflows('bn',y,b,f.t)
        for d in [15,89]:
            g = value(f,b,m,fees,tape,d)
            parts.append(g[['method',*KEEP]])
    old = read(BASE/'results/price_ledger.csv').assign(route='R',method='price20')
    a = pd.concat([*parts,old[['method',*KEEP]]],ignore_index=True).sort_values(['method','t','delay'])
    assert not a.duplicated(['method','t','delay']).any()
    for key in ['side','entry_px','exit_px','right','entry_ms','exit_ms']:
        assert a.groupby(['t','delay'])[key].nunique().max()==1
    a['block'] = (a.day-a.year.map({k:day0(start) for k,(start,_) in WINDOWS.items()}))//30+1
    a['receipt_bj'] = pd.to_datetime(a.receipt,unit='ms',utc=True).dt.tz_convert('Asia/Shanghai')
    return a


def summary(a):
    return dict(n=len(a),**{key:int(a[key].sum()) for key in COUNT},
                accuracy=a.right.mean(),**{key:a[key].mean() for key in MEAN})


def intervals(a,b,weights):
    def draws(x):
        w = (x.day-day0('2024-09-17'))//7
        cols = [np.ones(len(x)),x.right,x.fade5]
        counts = np.array([np.bincount(w,weights=y,minlength=104) for y in cols])
        n,good,fade = counts@weights.T
        assert min(n)>0
        return good/n,fade/n
    p,ref = draws(a)
    old,_ = draws(b)
    out = {}
    for label,obs,sim in [('accuracy',a.right.mean(),p),
                          ('vs_fade',a.right.mean()-a.fade5.mean(),p-ref),
                          ('vs_price',a.right.mean()-b.right.mean(),p-old)]:
        out[label] = obs
        out[label+'_lo'],out[label+'_hi'] = np.quantile(sim,[.025,.975])
    return out


def report(f,out):
    gen = np.random.default_rng(23231)
    weights = np.stack([np.bincount(i,minlength=104) for i in gen.integers(104,size=(10000,104))])
    stats,paired,mix,blocks,monthly = [],[],[],[],[]
    for (method,d),g in f.groupby(['method','delay']):
        old = f[(f.method=='price20')&(f.delay==d)]
        for period,years in PERIODS.items():
            n = sum(WINDOWS[y][1] for y in years)
            for side in [0,1,-1]:
                def subset(x):
                    return x[x.year.isin(years)&((x.side==side) if side else True)]
                a,b = subset(g),subset(old)
                key = dict(method=method,delay=d,period=period,side=side)
                stats.append(dict(**key,**summary(a),per30=len(a)*30/n if n>=30 else np.nan))
                if period=='main':
                    paired.append(dict(**key,n=len(a),**intervals(a,b,weights)))
                if method=='price20':
                    continue
                for name,x in [('C',a[a.route=='C']),('R',a[a.route=='R']),
                               ('overlap',a[a.t.isin(b.t)]),('added',a[~a.t.isin(b.t)]),
                               ('removed',b[~b.t.isin(a.t)])]:
                    mix.append(dict(**key,group=name,**summary(x)))
        for y,(date,days) in WINDOWS.items():
            for i in range(0,days,30):
                a = g[(g.year==y)&(g.block==1+i//30)]
                blocks.append(dict(method=method,delay=d,year=y,block=1+i//30,days=min(30,days-i),
                                   start=(pd.Timestamp(date)+pd.Timedelta(days=i)).date(),
                                   long_n=sum(a.side==1),short_n=sum(a.side==-1),**summary(a)))
            if y in [2024,2025]:
                for start in pd.date_range(str(y)+'-10-01',periods=11,freq='MS',tz='Asia/Shanghai'):
                    a = g[(g.receipt_bj>=start)&(g.receipt_bj<start+pd.offsets.MonthBegin())]
                    monthly.append(dict(method=method,delay=d,month_bj=start.strftime('%Y-%m'),
                                        long_n=sum(a.side==1),short_n=sum(a.side==-1),**summary(a)))
    for name,rows in [('summary',stats),('paired',paired),('groups',mix),('blocks',blocks),('calendar',monthly)]:
        pd.DataFrame(rows).to_csv(out/(name+'.csv'),index=False)
    q = pd.DataFrame(paired).query("delay==89 and method=='dual'").set_index('side')
    checks = [('>=480 total',q.loc[0,'n']>=480),('>=40 each',q.n.min()>=40),
              ('all >=70%',q.accuracy.min()>=.70),('all lower >60%',q.accuracy_lo.min()>.60),
              ('overall vs fade lower >0',q.loc[0,'vs_fade_lo']>0),
              ('overall vs price lower >0',q.loc[0,'vs_price_lo']>0)]
    pd.DataFrame(checks,columns=['criterion','passed']).to_csv(out/'checks.csv',index=False)
    print(q.round(5).to_string())
    print(pd.DataFrame(stats).query("delay==89 and period=='main'")[
        ['method','side','n','right','accuracy','per30','unavailable','fade5','gross','net']].round(4))


if __name__=='__main__':
    check('LOCK','BALANCED','PRINTS')
    base.check('RESULTS','TRADES')
    rows = ledger()
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=False)
    rows.to_csv(out/'ledger.csv',index=False)
    report(rows,out)
