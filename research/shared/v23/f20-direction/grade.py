"""Evaluate locked directions at matching public prints using the fixed F20 cost convention."""
from clocks import ROOT,BASE,Path,sys,read,pd,np,DAY,MIN,START,verify,PERIODS
from arrival import market,funding,TAIL,cashflows,value
import subprocess

METHODS = ['index','original','price','hold','tree_price','tree_index','continue_all','fade']


def prices():
    for name in ['TRADES','RESULTS']:
        subprocess.run(['sha256sum','--quiet','-c',name+'.sha256'],cwd=BASE,check=True)
    q = read(ROOT/'trees/decisions.csv')
    tape = pd.concat([read(p/'prints.csv') for p in [ROOT/'ticks',BASE/'trades',BASE/'price_trades']]).set_index('due')
    assert tape.index.is_unique and len(tape)==4*len(q)
    parts = []
    for year,f in q.groupby('year'):
        b,m,_,_ = market('bn',year)
        flows = funding('bn',b) if year==TAIL else cashflows('bn',year,b,f.t)
        for d in (15,89):
            g = value(f,b,m,flows,tape,d)
            j = f.j.values
            g['fade'] = np.where(b.close.values[j]>=b.open.values[j],-1,1)
            parts.append(g)
    a = pd.concat(parts,ignore_index=True).sort_values(['t','delay'])
    for clock,ledger in [('price20','price_ledger'),('f20','ledger')]:
        prior = read(BASE/'results'/(ledger+'.csv')).set_index(['t','delay']).sort_index()
        x = a[a[clock]&a.period.ne('early')].set_index(['t','delay']).sort_index()
        assert prior.index.equals(x.index)
        for name in ['right','fade5','side','entry_px','exit_px','entry_ms','exit_ms','unavailable']:
            np.testing.assert_array_equal(x[name],prior[name])
        np.testing.assert_allclose(x[['gross','fund','net','stress']],prior[['gross','fund','net','stress']],atol=1e-8,rtol=0)
    a['true_side'] = np.where(a.unavailable,0,np.sign(a.exit_px-a.entry_px)).astype(int)
    assert (a.right==(a.true_side==a.side)).all() and (a.fade5==(a.true_side==a.fade)).all()
    a['utc'] = pd.to_datetime(a.t,unit='ms',utc=True)
    return a


def describe(f,name):
    s = f[name]
    hit = s==f.true_side
    flipped = s!=f.side
    went_on = f.true_side==-f.side
    costs = 1+f.exit_px/f.entry_px
    sign = s*f.side
    gross,fund = f.gross*sign,f.fund*sign
    net = gross-fund-7*costs
    stress = gross-fund-15*costs
    again = f.assign(predicted=s).duplicated(['day','predicted']).sum()
    return dict(n=len(f),right=hit.sum(),acc=hit.mean(),original=f.right.sum(),fade=f.fade5.sum(),
                missing=f.unavailable.sum(),flat=f.flat.sum(),fallback=(~f.index_ok).sum(),
                switched=flipped.sum(),fixed=(~f.right&hit).sum(),spoiled=(f.right&~hit).sum(),
                continuation=went_on.sum(),missed=(went_on&~flipped).sum(),repeat=again,
                gross=gross.mean(),fund=fund.mean(),net=net.mean(),stress=stress.mean(),
                positive=(net>0).sum())


def paired(f,name,s,mult):
    actual = f.true_side
    keep = f[name]==s if s else np.ones(len(f),bool)
    w = ((f.day-START)//7).values
    flags = [keep,keep&(actual==f[name]),keep&f.right,keep&(actual==f.price),keep&f.fade5]
    weekly = np.stack([np.bincount(w,weights=v,minlength=104) for v in flags],axis=1)
    d = {}
    def rates(x):
        n,hit,base,price,fade = x.T
        with np.errstate(invalid='ignore',divide='ignore'):
            return {'accuracy':hit/n,'vs_original':(hit-base)/n,'vs_price':(hit-price)/n,'vs_fade':(hit-fade)/n}
    d.update(rates(weekly.sum(0)))
    for key,sample in rates(mult@weekly).items():
        d[key+'_lo'],d[key+'_hi'] = np.nanquantile(sample,[.025,.975])
    return d


def run(out):
    verify('LOCK','INDEX','SOURCES','DECISIONS','TREES')
    a = prices()
    idx = np.random.default_rng(2321).integers(104,size=(10000,104))
    mult = np.stack([np.bincount(r,minlength=104) for r in idx])
    summary,ci,blocks,unique = [],[],[],[]
    for clock in ['price20','f20']:
        for d,f in a[a[clock]].groupby('delay'):
            for period,labels in PERIODS.items():
                q = f[f.period.isin(labels)]
                for method in METHODS:
                    key = dict(clock=clock,delay=d,period=period,method=method)
                    masks = {0:np.ones(len(q),bool),1:q[method]==1,-1:q[method]==-1}
                    for s,keep in masks.items():
                        r = dict(**key,side=s,**describe(q[keep],method))
                        summary.append(r)
                        if period=='main':
                            ci.append(dict(**key,side=s,n=r['n'],**paired(q,method,s,mult)))
                # Held-out check on how much timing overlap there is between the frozen selectors.
                other = 'f20' if clock=='price20' else 'price20'
                for agree in [True,False]:
                    z = q[q[other]==agree]
                    for side in [0,1,-1]:
                        g = z if not side else z[z.side==side]
                        unique.append(dict(clock=clock,delay=d,period=period,shared=agree,
                                           original_side=side,n=len(g),right=sum(g.right),acc=g.right.mean()))
            for (p,k),g in f.groupby(['period','block']):
                for method in METHODS:
                    blocks.append(dict(clock=clock,delay=d,period=p,block=k,method=method,
                                       long_n=sum(g[method]==1),**describe(g,method)))
    out.mkdir(exist_ok=False)
    a.to_csv(out/'ledger.csv',index=False)
    for k,rows in [('summary',summary),('paired',ci),('blocks',blocks),('overlap',unique)]:
        pd.DataFrame(rows).to_csv(out/(k+'.csv'),index=False)
    tab = pd.DataFrame(ci).query("clock=='price20' and delay==89 and method=='index'").set_index('side')
    rules = [('n>=480',tab.loc[0,'n']>=480),('n>=40 per side',tab.n.min()>=40),
             ('accuracy>=70%',tab.accuracy.min()>=.7),('lower>60%',tab.accuracy_lo.min()>.6),
             ('vs original lower>0',tab.loc[0,'vs_original_lo']>0),('vs price lower>0',tab.loc[0,'vs_price_lo']>0)]
    pd.DataFrame(rules,columns=['check','pass']).to_csv(out/'checks.csv',index=False)
    print(pd.DataFrame(summary).query("clock=='price20' and delay==89 and period=='main' and side==0")[
        'method n right switched fixed spoiled continuation missed repeat acc net'.split()].round(4).to_string(index=False))
    print(rules)


if __name__=='__main__':
    run(Path(sys.argv[1]))
