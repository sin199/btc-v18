"""Compare price20 and the locked adaptive rule at both public print delays."""
from models import ROOT,BASE,base,oi,Path,sys,check,read,pd,np,DAY,MIN,TAPE
from freeze_policy import SLOTS,SEGMENTS
from arrival import value,cashflows,TAIL,funding
from receipt_stats import summary,intervals,KEEP

def ledger():
    tape = read(ROOT/'prints/prints.csv').set_index('due')
    q = read(ROOT/'locked/alerts.csv').query("venue=='bn'").assign(route='R')
    assert tape.index.is_unique and q.t.is_unique and (q.gate|q.m0).all()
    events = []
    for y,g in q.groupby('year'):
        b,m,v,_ = oi.market('bn',y)
        fees = funding('bn',b) if y==TAIL else cashflows('bn',y,b,g.t)
        for d in [15,89]:
            priced = value(g,b,m,fees,tape,d)
            events.append(priced[KEEP+['ix','block','mask','gate','m0']])
    a = pd.concat(events,ignore_index=True).sort_values(['t','delay'])
    a['receipt_bj'] = pd.to_datetime(a.receipt,unit='ms',utc=True).dt.tz_convert('Asia/Shanghai')
    ctrl = read(BASE/'results/price_ledger.csv').sort_values(['t','delay'])
    compare = a[a.m0&(a.year!=2023)]
    for key in KEEP:
        if key not in ['route','fund','net','stress','gross']:
            np.testing.assert_array_equal(compare[key],ctrl[key])
    for key in ['fund','net','stress','gross']:
        np.testing.assert_allclose(compare[key],ctrl[key],atol=1.e-8,rtol=0)
    return a


def report(rows,out):
    rng = np.random.default_rng(23046)
    draws = rng.integers(104,size=(10000,104))
    w = np.stack([np.bincount(i,minlength=104) for i in draws])
    stats,parts,tests,months,blocks = [],[],[],[],[]
    for delay,q in rows.groupby('delay'):
        for method,col in [('gate','gate'),('price20','m0')]:
            t = q[q[col]]
            for period,years in SEGMENTS.items():
                days = sum(SLOTS[y][1] for y in years)
                a = q[q.year.isin(years)]
                for side in [0,1,-1]:
                    g = a[a.side==side] if side else a
                    f = g[g[col]]
                    key = dict(method=method,delay=delay,period=period,side=side)
                    stats.append(dict(**key,per30=len(f)*30/days if days>=30 else np.nan,**summary(f)))
                    if period=='main':
                        tests.append(dict(**key,n=len(f),**intervals(f,g[g.m0],w)))
                    if method=='gate':
                        for name,keep in [('common',g.gate&g.m0),('added',~g.m0),('lost',~g.gate)]:
                            parts.append(dict(**key,group=name,**summary(g[keep])))
            for year,(ix,n) in SLOTS.items():
                for i in range(0,n,30):
                    x = t[t.ix.between(ix+i,ix+min(i+30,n)-1)]
                    blocks.append(dict(method=method,delay=delay,year=year,block=1+i//30,
                                      start=str(pd.Timestamp(TAPE[ix+i]*DAY,unit='ms').date()),
                                      long_n=sum(x.side==1),short_n=sum(x.side==-1),**summary(x)))
                if year in [2024,2025]:
                    for start in pd.date_range(str(year)+'-10-01',periods=11,freq='MS',tz='Asia/Shanghai'):
                        x = t[(t.receipt_bj>=start)&(t.receipt_bj<start+pd.offsets.MonthBegin())]
                        months.append(dict(method=method,delay=delay,month_bj=start.strftime('%Y-%m'),
                                           long_n=sum(x.side==1),short_n=sum(x.side==-1),**summary(x)))
    out.mkdir(exist_ok=False)
    rows.to_csv(out/'ledger.csv',index=False)
    for name,x in [('summary',stats),('paired',tests),('change',parts),('calendar',months),('blocks',blocks)]:
        pd.DataFrame(x).to_csv(out/(name+'.csv'),index=False)
    q = pd.DataFrame(tests).query("delay==89 and method=='gate'").set_index('side')
    tests = [('n>=480',q.loc[0,'n']>=480),('both>=40',min(q.n)>=40),
             ('all acc>=70%',min(q.accuracy)>=.70),('all lows>60%',min(q.accuracy_lo)>.60),
             ('vs fade lower>0',q.loc[0,'vs_fade_lo']>0),('vs price lower>0',q.loc[0,'vs_price_lo']>0),
             ('short vs price lower>0',q.loc[-1,'vs_price_lo']>0)]
    pd.DataFrame(tests,columns=['criterion','passed']).to_csv(out/'checks.csv',index=False)
    print(q.round(4).to_string())
    print(pd.DataFrame(stats).query("delay==89 and (period=='main' or side==0)")[
        ['method','period','side','n','right','accuracy','fade5','flat','unavailable','gross','net']].round(4).to_string(index=False))


if __name__=='__main__':
    check('POLICY','LOCK','PRINTS')
    base.check('TRADES','RESULTS')
    report(ledger(),Path(sys.argv[1]))
