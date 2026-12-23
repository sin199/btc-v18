"""Supplement. All counts are kept separate from the main experiment."""
from models import ROOT,BASE,base,oi,pd,np,Path,sys,check,read,TAPE,DAY
from freeze_policy import SLOTS,SEGMENTS
from arrival import value,cashflows,TAIL,funding
from collect_more import load_prior
from receipt_stats import summary,intervals,KEEP


def ledger():
    old,_ = load_prior()
    tape = pd.concat([old,read(ROOT/'more/prints.csv')]).set_index('due')
    q = read(ROOT/'rolling/alerts.csv').query("venue=='bn'").assign(route='R')
    assert tape.index.is_unique and q.t.is_unique and (q.blend|q.m0).all()
    frames = []
    for year,g in q.groupby('year'):
        b,m,_,_ = oi.market('bn',year)
        fees = funding('bn',b) if year==TAIL else cashflows('bn',year,b,g.t)
        for d in [15,89]:
            a = value(g,b,m,fees,tape,d)
            frames.append(a[KEEP+['ix','block','blend','m0']])
    x = pd.concat(frames,ignore_index=True).sort_values(['t','delay'])
    ctrl = read(ROOT/'results/ledger.csv').query('m0 and year!=2023')
    np.testing.assert_allclose(x[x.m0][['t','delay','entry_px','exit_px','net']].values,
                               ctrl[['t','delay','entry_px','exit_px','net']].values,rtol=0,atol=1.e-8)
    x['receipt_bj'] = pd.to_datetime(x.receipt,unit='ms',utc=True).dt.tz_convert('Asia/Shanghai')
    return x


def report(x,out):
    draws = np.random.default_rng(23046).integers(104,size=(10000,104))
    w = np.stack([np.bincount(i,minlength=104) for i in draws])
    stats,changes,tests,blocks,months = [],[],[],[],[]
    for delay,f in x.groupby('delay'):
        for period,years in SEGMENTS.items():
            if period=='spring':
                continue
            a = f[f.year.isin(years)]
            days = sum(SLOTS[y][1] for y in years)
            for side in [0,1,-1]:
                key = dict(method='blend',period=period,side=side,delay=delay)
                g = a if not side else a[a.side==side]
                take = g[g.blend]
                stats.append(dict(**key,per30=len(take)*30/days if days>=30 else np.nan,**summary(take)))
                if period=='main':
                    tests.append(dict(**key,n=len(take),**intervals(take,g[g.m0],w)))
                for name,keep in [('common',g.blend&g.m0),('added',~g.m0),('lost',~g.blend)]:
                    changes.append(dict(**key,group=name,**summary(g[keep])))
        q = f[f.blend]
        for (year,block),g in q.groupby(['year','block']):
            start = TAPE[SLOTS[year][0]+30*(block-1)]
            blocks.append(dict(method='blend',delay=delay,year=year,block=block,
                               start=str(pd.Timestamp(start*DAY,unit='ms').date()),
                               long_n=sum(g.side==1),short_n=sum(g.side==-1),**summary(g)))
        for year in [2024,2025]:
            for d in pd.date_range(f'{year}-10-01',periods=11,freq='MS',tz='Asia/Shanghai'):
                g = q[(q.receipt_bj>=d)&(q.receipt_bj<d+pd.offsets.MonthBegin())]
                months.append(dict(method='blend',delay=delay,month_bj=d.strftime('%Y-%m'),
                                   long_n=sum(g.side==1),short_n=sum(g.side==-1),**summary(g)))
    out.mkdir(exist_ok=False)
    x.to_csv(out/'ledger.csv',index=False)
    for name,rows in [('summary',stats),('change',changes),('paired',tests),('blocks',blocks),('calendar',months)]:
        pd.DataFrame(rows).to_csv(out/(name+'.csv'),index=False)
    z = pd.DataFrame(tests).query("delay==89").set_index('side')
    flags = [z.n.at[0]>=480,min(z.n)>=40,min(z.accuracy)>=.7,min(z.accuracy_lo)>.6,
             z.vs_fade_lo.at[0]>0,z.vs_price_lo.at[0]>0,z.vs_price_lo.at[-1]>0]
    crit = read(ROOT/'results/checks.csv').criterion
    pd.DataFrame(dict(criterion=crit,passed=flags)).to_csv(out/'checks.csv',index=False)
    print(z.round(4).to_string())
    print(pd.DataFrame(stats).query("delay==89 and (period=='main' or side==0)")[
        ['period','side','n','right','accuracy','net']].round(4).to_string(index=False))


if __name__=='__main__':
    check('MORE','PRINTS','ROLL','RESULTS')
    base.check('TRADES')
    report(ledger(),Path(sys.argv[1]))
