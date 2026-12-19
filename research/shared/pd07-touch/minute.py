"""Resolve first touches with one-minute bounds. Keep the frozen five-minute close expansion."""
from first import H,Path,pd,np,sys,require,tapes,RULES,KEY


def refine(b,r,candles):
    ms = int(b[r.i+r.bar,0])
    ref = b[r.i,4]
    data = candles[(candles.venue==r.venue)&(candles.bar_ms==ms)].sort_values('t')
    out = dict(venue=r.venue,start=r.start,i=r.i,bar_ms=ms,ref=ref,old=r.state)
    if len(data)!=5:
        return dict(**out,status='missing')
    assert data.t.tolist()==list(range(ms,ms+300000,60000))
    prices = np.array([data.o.iloc[0],data.h.max(),data.l.min(),data.c.iloc[-1]])
    if not np.allclose(prices,b[r.i+r.bar,1:5],rtol=0,atol=1e-7):
        return dict(**out,status='revision')
    for m in data.itertuples():
        up = int(m.h/ref-1>=.0025-1e-12)
        down = int(m.l/ref-1<=-.0025+1e-12)
        if up or down:
            s = up-down
            lead = (m.t-r.decision_ms)//1000-15
            status = ('both' if s==0 else 'small' if r.expansion==0 else 'reversal' if s!=r.expansion
                      else 'fast' if lead+60<600 else 'uncertain' if lead<600 else 'early')
            return dict(**out,status=status,first=s,minute=m.t,lower=lead,upper=lead+60)
    raise AssertionError('Absent touch with consistent aggregation')


def main(out):
    require('FROZEN','RESULTS','CANDLES')
    assert not out.exists()
    a = pd.read_csv(H/'results/ledger.csv')
    c = pd.read_csv(H/'inputs/minutes.csv')
    records = []
    for v,t,b in tapes():
        mask = (a.venue==v)&(a.start==t)&a.state.isin(['both','uncertain'])
        records.extend(refine(b,r,c) for r in a[mask].itertuples())
    details = pd.DataFrame(records)
    assert len(details)==119
    g = a.merge(details[KEY+['status']],how='left',on=KEY,validate='1:1')
    g['refined'] = g.status.fillna(g.state)
    g['target'] = (g.refined=='early')*g.expansion
    assert (g.target[g.y!=0]==g.y[g.y!=0]).all()
    rows = []
    for (v,t),part in g.groupby(['venue','start']):
        for s in [1,-1]:
            for rule in RULES:
                actual = part.target==s
                pick = part[rule]==s
                rows.append(dict(venue=v,start=t,side=s,rule=rule,n=pick.sum(),events=actual.sum(),
                            right=sum(pick&actual),new=sum(pick&actual&(part.y==0)),missed=sum(~pick&actual),
                            wrong=sum((part[rule]==-s)&actual),silent=sum((part[rule]==0)&actual)))
    out.mkdir()
    details.to_csv(out/'details.csv',index=False)
    g[KEY+['beijing','decision_ms','old_strict','state','y','refined','target']+RULES].to_csv(out/'review.csv',index=False)
    pd.DataFrame(rows).to_csv(out/'summary.csv',index=False)


if __name__=='__main__':
    main(Path(sys.argv[1]))
