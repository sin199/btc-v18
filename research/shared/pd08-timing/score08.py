"""Offline primary outcome. Do not use model directions in event matching."""
from predict import H,HEADS,check,tapes,np,pd,D,N,Path,sys
from clock03 import LO,settle
from first import labels
from numpy.lib.stride_tricks import sliding_window_view as win


def pool(b):
    c = b[:,4]
    complete = np.r_[np.zeros(24,bool),win(b[:,5],25).min(1)>0]
    e = np.arange(LO+12,N)
    shock = np.zeros(N,int)
    shock[12:] = np.where(abs(c[12:]/c[:-12]-1)>=.01-1e-12,np.sign(c[12:]-c[:-12]),0)
    keep = complete[e]&(shock[e]!=0)&(win(shock,12)[e-12]!=shock[e,None]).all(1)
    ends = e[keep]
    path = labels(b,ends-12)
    events = []
    for end,r in zip(ends,path.itertuples()):
        side = shock[end]
        free = []
        if r.expansion==r.side==side:
            free = [j for j in range(end-12,min(end-1,N-12))
                    if side*(c[end]/c[j]-1)>=.0075-1e-12 and side*(c[end]/b[j+2,1]-1)>=.005-1e-12]
        events.append((end,side,end-12+r.bar,free))
    return events,e[~complete[e]]


def pair(events,sent,delay):
    used = set()
    rows = []
    for e,y,first,valid in events:
        slots = [j for j in valid if (first-j-1)*300-delay>=600 and delay<90]
        j = next((j for j in slots if j in sent and j not in used),-1)
        if j>=0:
            used.add(j)
        rows.append((e,y,len(slots),j))
    return pd.DataFrame(rows,columns=['e','side','slots','matched'])


def tests(g,counts):
    starts = np.random.default_rng(191208).integers(270,size=(10000,39))
    idx = ((starts[:,:,None]+np.arange(7))%270).reshape(10000,-1)[:,:270]
    def measure(data):
        def count(a):
            d = np.bincount(a//D-95,minlength=270)
            return np.r_[len(a),d[idx].sum(1)]
        return 2*count(data.e[data.matched>=0].to_numpy())/(count(data.e.to_numpy())+count(counts[data.policy.iloc[0]]))
    week = measure(g[g.policy=='Week'])
    for rule in ['NY','Pool','Clock1']:
        diff = week-measure(g[g.policy==rule])
        lo,hi = np.quantile(diff[1:],[.05/24,1-.05/24])
        yield dict(control=rule,delta=diff[0],lo=lo,hi=hi,positive=lo>0)


def evaluate(out):
    check('FROZEN')
    assert not out.exists()
    calls = pd.concat([pd.read_csv(H/f) for f in ['frozen/calls.csv','capped.csv']],ignore_index=True)
    ledgers,markets,summary,directions,costs,stats = [],[],[],[],[],[]
    for venue,start,b in tapes():
        info = dict(venue=venue,start=start)
        events,gaps = pool(b)
        group = calls[(calls.venue==venue)&(calls.start==start)]
        market,counts = [],{}
        for policy,a in group.groupby('policy'):
            context = dict(**info,policy=policy)
            a = a.sort_values('i').reset_index(drop=True)
            i = a.i.to_numpy()
            counts[policy] = i
            assert min(np.diff(i))>6 and (b[i+1,0]==a.decision_ms).all()
            if policy!='ClockFull':
                assert len(set(a.day))==len(i)
            for delay in [0,15,89,90]:
                p = pair(events,set(i),delay)
                lab = labels(b,i,delay)
                marked = p[p.matched>=0].set_index('matched')
                n = len(marked)
                states = {key:int(sum(lab.state==key)) for key in
                      ['fast','uncertain','early','both','small','reversal','missing','quiet','expired']}
                summary.append(dict(**context,delay=delay,alerts=len(i),events=len(p),gaps=len(gaps),
                                    feasible=sum(p.slots>0),hits=n,missed=len(p)-n,unmatched=len(i)-n,
                                    f1=2*n/(len(i)+len(p)),**states))
                if delay!=15:
                    continue
                market.append(p.assign(**context))
                w = a.merge(lab,on='i',validate='1:1')
                w['event'] = w.i.map(marked.e).fillna(-1).astype(int)
                w['event_y'] = w.i.map(marked.side).fillna(0).astype(int)
                w['beijing'] = pd.to_datetime(w.decision_ms+15000,unit='ms',utc=True).dt.tz_convert('Asia/Shanghai').dt.strftime('%Y-%m-%d %H:%M:%S')
                ledgers.append(w)
                for rule in HEADS:
                    for mode,y in [('market',w.event_y),('window',w.y)]:
                        for s in [1,-1]:
                            hit = ((w[rule]==s)&(y==s)).sum()
                            total = (p.side==s).sum() if mode=='market' else (y==s).sum()
                            directions.append(dict(**context,rule=rule,mode=mode,side=s,issued=(w[rule]==s).sum(),
                                    actual=total,paired=(y==s).sum(),right=hit,wrong=((w[rule]==-s)&(y==s)).sum(),
                                    silent=((w[rule]==0)&(y==s)).sum(),missed=total-hit))
                    cash = settle(b,{j:s for j,s in zip(i,w[rule]) if s})
                    for lag,h in cash.groupby('delay_min'):
                        for s in [0,1,-1]:
                            q = h if not s else h[h.side==s]
                            costs.append(dict(**context,rule=rule,lag=lag,side=s,n=len(q),missing=(~q.valid).sum(),
                                    correct=q.correct.sum(),gross=q.bp0.mean(),net=q.bp7.mean(),stress=q.bp15.mean()))
        all_events = pd.concat(market,ignore_index=True)
        markets.append(all_events)
        stats.extend(dict(**info,**r) for r in tests(all_events,counts))
    out.mkdir()
    for file,records in [('timing',summary),('directions',directions),('costs',costs),('tests',stats),
                        ('ledger',pd.concat(ledgers)),('market',pd.concat(markets))]:
        pd.DataFrame(records).to_csv(out/(file+'.csv'),index=False)


if __name__=='__main__':
    evaluate(Path(sys.argv[1]))
