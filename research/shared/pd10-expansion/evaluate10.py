"""Historical replay. Keep the market denominator independent of predictions."""
from fit10 import np,pd,read,Path,sys,check,tapes,F
rules=['rate','vol','full']


def label(x,p,exp,sec):
    if sec>=90: return 'expired',0
    step=3600//len(x)
    for j,(_,o,h,l,c) in enumerate(x):
        up=h/p-1>=.0025-1e-12
        down=1-l/p>=.0025-1e-12
        if not (up or down): continue
        if up and down: return 'both',0
        if exp==0: return 'small',0
        if exp!=int(up)-int(down): return 'reversal',0
        if j*step>=600+sec: return 'early',exp
        return ('fast' if (j+1)*step<600+sec else 'uncertain'),0
    return 'quiet',0


def compute():
    src=read('prices/sources.csv')
    calls=read('frozen/calls.csv')
    mins=read('prices/bars.csv.gz')
    parts={(v,t):g[list('tohlc')].to_numpy() for (v,t),g in mins.groupby(['venue','bar_ms'])}
    assert set(parts)==set(zip(src.venue[src.status=='ok'],src.bar_ms[src.status=='ok']))
    book=[]
    for v,start,b in tapes():
        for r in calls[(calls.venue==v)&(calls.start==start)].itertuples(index=False):
            d=r._asdict()
            p=b[r.i,4]
            a=b[r.i+1:r.i+13,:5]
            exp=next((int(np.sign(c-p)) for c in a[:,4] if abs(c/p-1)>=.005-1e-12),0)
            x=parts.get((v,r.t))
            if x is not None:
                np.testing.assert_array_equal(x[:,0],r.t+np.arange(60)*60000)
                y=x.reshape(12,5,5)
                agg=np.c_[y[:,0,0],y[:,0,1],y[:,:,2].max(1),y[:,:,3].min(1),y[:,-1,4]]
                np.testing.assert_array_equal(agg,a)
            else:
                x=a
            d.update(mins=len(x)==60,expansion=exp,hit=abs(exp),coarse=label(a,p,exp,15)[1])
            for sec in (0,15,89,90):
                d['state'+str(sec)],d['y'+str(sec)]=label(x,p,exp,sec)
            for lag in (1,2,5,10):
                if lag<5 and len(x)!=60: continue
                entry=x[lag,1] if lag<5 else a[lag//5,1]
                end=a[-1,4]
                move=r.wick*(end/entry-1)*1e4
                d['gross'+str(lag)]=move
                for name,fee,slip in [('net',5,2),('stress',10,5)]:
                    buy=entry*(1+r.wick*slip/1e4)
                    sell=end*(1-r.wick*slip/1e4)
                    d[name+str(lag)]=(r.wick*1e4*(sell-buy)-fee*(buy+sell))/entry
            book.append(d)
    g=pd.DataFrame(book)
    assert len(g)==247 and len(src)==247
    base=read('../pd09-ny/results/ledger.csv')
    old=base[base.wick!=0].set_index(['venue','decision_ms']).loc[list(zip(g.venue,g.t))]
    np.testing.assert_array_equal(g[['expansion','coarse','y15']],old[['expansion','y','minute']])
    g['market']=old.market.to_numpy()
    g['right']=(g.y15==g.wick).astype(int)
    g['wrong']=(g.y15==-g.wick).astype(int)
    for rule in rules:
        g['bs_'+rule]=(g[rule]-g.hit)**2
    return g,base


def intervals(g):
    rng=np.random.default_rng(1010)
    samples=np.zeros((10000,4))
    for a,d in g.groupby('start'):
        start=pd.Timestamp(str(int(a[:4])+1)+'-03-21').value//10**6
        week=(d.t-start)//604800000
        assert week.min()>=0 and week.max()<39
        mat=d.assign(n=1).groupby(week)[['bs_rate','bs_vol','bs_full','n']].sum().reindex(range(39),fill_value=0)
        samples+=mat.to_numpy()[rng.integers(39,size=(10000,39))].sum(1)
    rows=[]
    for j,rule in enumerate(rules[:2]):
        delta=(samples[:,2]-samples[:,j])/samples[:,3]
        rows.append(dict(compare=rule,diff=(g.bs_full-g['bs_'+rule]).mean(),low=np.quantile(delta,.025),high=np.quantile(delta,.975)))
    return rows


def main(out):
    check('FROZEN','PRICES','PRIOR')
    assert not out.exists()
    g,base=compute()
    market=read('../pd08-timing/results/market.csv').query("policy=='NY'")
    rows,perf,delay,bs=[],[],[],[]
    for (v,start),raw in [('all all'.split(),g),*g.groupby(['venue','start'])]:
        cols=dict(venue=v,start=start)
        ref=base if v=='all' else base[(base.venue==v)&(base.start==start)]
        events=market if v=='all' else market[(market.venue==v)&(market.start==start)]
        for side in [0,1,-1]:
            a=raw if not side else raw[raw.wick==side]
            cols['side']=side
            bs.append(dict(**cols,n=len(a),hits=a.hit.sum(),**{k:a['bs_'+k].mean() for k in rules}))
            early=sum(ref.minute!=0 if not side else ref.minute==side)
            total=len(events) if not side else sum(events.side==side)
            for name in ['all','vol','full']:
                keep=pd.Series(True,index=a.index) if name=='all' else a[name+'_send']==1
                d=a[keep]
                weight=keep.groupby([a.venue,a.start,a.wick]).transform('mean')
                n=len(d)
                assert np.isclose(weight.sum(),n)
                info=dict(**cols,rule=name,n=n)
                def expected(k):
                    return (a[k]*weight).sum()
                rows.append(dict(**info,expanded=sum(d.hit),false=n-sum(d.hit),quiet=sum(d.state15=='quiet'),
                    fast=sum(d.state15=='fast'),reversal=sum(d.state15=='reversal'),uncertain=d.state15.isin(['both','uncertain']).sum(),
                    right=d.right.sum(),wrong=d.wrong.sum(),random_right=expected('right'),random_expand=expected('hit'),
                    trend=sum((d.y15!=0)&(d.y15==d.trend)),reverse=sum((d.y15!=0)&(d.y15==-d.trend)),
                    always_long=sum(d.y15==1),always_short=sum(d.y15==-1),
                    eligible=early,miss=early-d.right.sum(),events=total,market_right=sum(d.market==d.wick),
                    market_miss=total-sum(d.market==d.wick)))
                for lag in (1,2,5,10):
                    k=str(lag)
                    perf.append(dict(**info,lag=lag,priced=d['net'+k].count(),expiry_correct=sum(d['gross'+k]>0),
                        gross=d['gross'+k].mean(),net=d['net'+k].mean(),stress=d['stress'+k].mean(),
                        random_net=expected('net'+k)/n if n and a['net'+k].notna().all() else np.nan))
                for sec in (0,15,89,90):
                    y=d['y'+str(sec)]
                    delay.append(dict(**info,sec=sec,expired=sum(d['state'+str(sec)]=='expired'),
                        early=sum(y!=0),right=sum(y==d.wick),wrong=sum(y==-d.wick)))
    out.mkdir()
    for name,data in [('ledger',g),('brier',bs),('intervals',intervals(g)),('quality',rows),('cost',perf),('delay',delay)]:
        pd.DataFrame(data).to_csv(out/(name+'.csv'),index=False)


if __name__=='__main__':
    main(Path(sys.argv[1]))
