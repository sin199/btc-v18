"""Paired clock weights for directional recall. Costs and market coverage keep venue rows."""
from first import H,KEY,RULES,D,require,labels,tapes,np,pd,Path,sys
from clock03 import match,settle,metrics,universe,LO,N


def paired(g):
    # Give a shared decision one unit across venues with a confirmable target.
    early = g[g.y!=0].copy()
    early['w'] = 1/early.groupby('decision_ms').i.transform('size')
    days = early.i.to_numpy()//D-95
    starts = np.random.default_rng(191207).integers(270,size=(10000,39))
    idx = ((starts[:,:,None]+np.arange(7))%270).reshape(10000,-1)[:,:270]
    def counts(z):
        daily = np.bincount(days,weights=z,minlength=270)
        return daily[idx].sum(1)
    for control in ['forward','original','launch']:
        vals = dict(control=control)
        samples,point = [],[]
        delta = (early.touch==early.y).astype(int)-(early[control]==early.y).astype(int)
        for side,key in [(1,'up'),(-1,'down')]:
            mask = early.y==side
            weights = early.w*mask
            vals[key+'_times'] = early.loc[mask,'decision_ms'].nunique()
            vals[key+'_touch'] = np.average(early.touch==side,weights=weights)
            vals[key+'_base'] = np.average(early[control]==side,weights=weights)
            point.append(np.average(delta,weights=weights))
            den = counts(weights)
            samples.append(np.divide(counts(weights*delta),den,out=np.full(len(den),np.nan),where=den>0))
        dist = np.mean(samples,axis=0)
        dist = dist[np.isfinite(dist)]
        lo,hi = np.quantile(dist,[.05/12,1-.05/12])
        yield dict(**vals,delta=np.mean(point),lo=lo,hi=hi,valid=len(dist),
                   passed=lo>0 and len(dist)>=9900 and min(vals['up_times'],vals['down_times'])>=30)


def main(out):
    require('FROZEN')
    assert not out.exists()
    predictions = pd.read_csv(H/'frozen/calls.csv',float_precision='round_trip')
    prev = pd.read_csv(H/'../pd06-forward/paths/paths.csv')
    prev = prev[prev.group=='strict'][KEY+['target']].rename(columns={'target':'old_strict'})
    assert len(prev)==250
    pred = predictions.merge(prev,how='left',on=KEY,validate='1:1').fillna({'old_strict':0})
    ledger,summary,costs,legacy,detail = [],[],[],[],[]
    for v,t,b in tapes():
        info = dict(venue=v,start=t)
        a = pred[(pred.venue==v)&(pred.start==t)].copy()
        i = a.i.to_numpy()
        assert (b[i+1,0]==a.decision_ms).all()
        g = a.merge(labels(b,i),on='i',validate='1:1')
        g['beijing'] = pd.to_datetime(g.decision_ms+15000,unit='ms',utc=True).dt.tz_convert('Asia/Shanghai').dt.strftime('%Y-%m-%d %H:%M:%S')
        g['close_y'] = labels(b,i,closes=True).y
        g['late_y'] = np.where(g.state=='uncertain',g.side,g.y)
        ledger.append(g)
        pool = universe(b,LO,N)
        for rule in RULES:
            sign = g[rule]
            sent = {j:s for j,s in zip(i,sign) if s}
            matches = match(pool,sent,True)
            legacy.append(dict(**info,rule=rule,**metrics(matches,len(sent),15)))
            money = settle(b,sent)
            if rule in ['touch','gated']:
                detail.append(money.assign(**info,rule=rule))
            for lag,h in money.groupby('delay_min'):
                for s in (0,1,-1):
                    part = h if not s else h[h.side==s]
                    costs.append(dict(**info,rule=rule,wait=lag,side=s,n=len(part),missing=(~part.valid).sum(),
                                right=part.correct.sum(),gross=part.bp0.mean(),net=part.bp7.mean(),stress=part.bp15.mean()))
        for sec in [0,15,89,90]:
            lab = labels(b,i,sec)
            for method in (['bound','close','late'] if sec==15 else ['bound']):
                y = lab.y if method=='bound' else g[method+'_y']
                for rule in RULES:
                    for s in (1,-1):
                        actual = y==s
                        sign = g[rule] if sec<90 else g[rule]*0
                        yes = sign==s
                        right = (yes&actual).sum()
                        summary.append(dict(**info,sec=sec,method=method,rule=rule,side=s,sent=yes.sum(),
                              expired=(g[rule]==s).sum() if sec>=90 else 0,events=actual.sum(),right=right,
                              wrong=((sign==-s)&actual).sum(),silent=((sign==0)&actual).sum(),
                              missed=actual.sum()-right,fast=(yes&(lab.state=='fast')).sum(),
                              uncertain=(yes&(lab.state=='uncertain')).sum(),
                              per_alert=right/yes.sum() if yes.any() else np.nan))
    book = pd.concat(ledger,ignore_index=True)
    assert len(book)==1021
    intervals = [dict(start=t,**r) for t,g in book.groupby('start') for r in paired(g)]
    old = book[book.old_strict!=0].copy()
    old['changed'] = (old.y!=0)&(old.old_strict!=old.y)
    audit = old.groupby(['old_strict','state','changed']).size().reset_index(name='n')
    out.mkdir()
    for name,data in [('ledger',book),('directions',summary),('intervals',intervals),('prior',audit),
                      ('costs',costs),('legacy',legacy),('settlements',pd.concat(detail))]:
        pd.DataFrame(data).to_csv(out/(name+'.csv'),index=False)


if __name__=='__main__':
    main(Path(sys.argv[1]))
