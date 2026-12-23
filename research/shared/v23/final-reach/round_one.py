"""Grade every frozen time. Per-side results use the actual direction of each comparator."""
from reach_data import (pd,np,HERE,REV,old,read,sys,Path,check,STATES,market,CASES,
                        MIN,TAIL,outcomes,funding,GZIP)
from score_reversal import opportunity,cashflows,WEEK

METHODS = ['reach','distance','slow','away','toward']
DATES = dict(main=[2024,2025],extra=[TAIL])
DATES.update({str(y):[y] for y in [2024,2025,2026]})


def settle(k,y,c,members):
    b,m,v,x = market(k,y)
    w = opportunity(k,y,b,m,v,x,members)
    flows = funding(k,b) if y==TAIL else cashflows(k,y,b,c.t)
    f = c.copy()
    j = f.j.values
    ix = 5*(j+1)
    np.testing.assert_array_equal(f.t,b.t.values[j])
    ref = w.set_index('j').reindex(j)
    f['wave'] = ref.wave.fillna(0).astype('int64').values
    f['complete'] = v[j]
    f['exit'] = end = m[ix+59,3].astype('int64')
    for d,offset in [('89',2),('15',1)]:
        code,sign,rev = outcomes(f,m,offset)
        f['code'+d] = np.where(v[j],code,-1)
        f['reversal'+d] = rev&v[j]
        f['entry'+d] = p = np.where(v[j],m[ix+offset,0].astype('int64'),1)
        f['earlySide'+d] = np.where(ref.ready.eq(True)&ref['valid'+d].eq(True),ref.side,0)
        stamps = np.array(sorted(flows),np.int64)
        balance = np.r_[0.,np.cumsum([flows[a] for a in stamps])]
        payment = balance[stamps.searchsorted(f.t.values+60*MIN,'right')]-balance[
            stamps.searchsorted(f.t.values+offset*MIN,'right')]
        f['units'+d] = np.where(v[j],1+end/p,np.nan)
        f['longGross'+d] = np.where(v[j],10000*(end-p)/p,np.nan)
        f['longFund'+d] = np.where(v[j],1e8*payment/p,np.nan)
        f['heldSide'+d] = np.where(v[j]&(np.sign(m[ix+29,3]-p)==np.sign(end-p))&
                                   (np.sign(m[ix+44,3]-p)==np.sign(end-p)),np.sign(end-p),0)
        assert (sign[v[j]]==np.sign(end-p)[v[j]]*f.u.values[v[j]]).all()
        f.loc[~f.complete,'entry'+d] = 0
    f.loc[~f.complete,'exit'] = 0
    return f,w


def mark(a,tag,d):
    s = a[tag]
    q = a[['venue','year','clock','j','t','complete','wave','u']].copy()
    q['side'] = s
    q['gross'] = s*a['longGross'+d]
    q['fund'] = s*a['longFund'+d]
    q['net'] = q.gross-q.fund-7*a['units'+d]
    q['stress'] = q.gross-q.fund-15*a['units'+d]
    q['correct'] = q.gross.gt(0)
    q['early'] = a['earlySide'+d].eq(s)&q.complete
    q['held'] = a['heldSide'+d].eq(s)&q.complete
    q['joint'] = q.held&q.early&q.gross.gt(14)
    q['reversal'] = a['reversal'+d]
    q['miss'] = a['code'+d].eq(1)
    q['touched'] = a['code'+d].eq(0)
    return q


def sided(a,s):
    return a if s==0 else a[a.side==s]


def stats(w,a,base,d,s):
    q = sided(a,s)
    b = sided(base,s)
    got = set(q.wave[q.early])
    possible = set(sided(w[w.ready&w['valid'+d]],s).wave)
    assert got<=possible
    ref = set(b.wave[b.early])
    return dict(delay=int(d),side=s,n=len(q),right=sum(q.correct),accuracy=q.correct.mean(),
                unknown=sum(~q.complete),held=sum(q.held),joint=sum(q.joint),positive=sum(q.net>0),
                gross=q.gross.mean(),fund=q.fund.mean(),net=q.net.mean(),stress=q.stress.mean(),
                early=sum(q.early),caught=len(got),possible=len(possible),missed=len(possible-got),
                new=len(got-ref),lost=len(ref-got),precontact=sum(q.touched),
                never=sum(q.miss),never_right=sum(q.miss&q.correct),
                reversal=sum(q.reversal),reversal_wrong=sum(q.reversal&~q.correct))


def weights():
    cal = read(REV/'results/calendar.csv')
    cal = cal[cal.year.isin([2024,2025])]
    start = int(cal.begin.min())
    n = int((cal.end.max()-start+WEEK-1)//WEEK)
    draws = np.random.default_rng(2377).integers(n,size=(10000,n))
    return start,np.vstack([np.bincount(z,minlength=n) for z in draws])


def block(q,start,counts):
    w = (q.t.values-1-start)//WEEK
    assert ((w>=0)&(w<counts.shape[1])).all()
    data = np.zeros((counts.shape[1],4))
    np.add.at(data,w,np.c_[np.ones(len(q)),q.correct,q.complete,q.net.fillna(0)])
    n,h,p,r = (counts@data).T
    def divide(a,b):
        return np.divide(a,b,out=np.full(len(a),np.nan),where=b>0)
    return divide(h,n),divide(r,p),len(set(w))


def ci(z):
    good = z[np.isfinite(z)]
    return np.percentile(good,[2.5,97.5]) if good.size else (np.nan,np.nan)


def pairs(a,start,counts):
    q = mark(a,'reach','89')
    for s in [0,1,-1]:
        z = sided(q,s)
        acc,net,weeks = block(z,start,counts)
        low,high = ci(acc)
        row = dict(side=s,n=len(z),weeks=weeks,right=sum(z.correct),accuracy=z.correct.mean(),
                   low=low,high=high,net=z.net.mean(),net_low=ci(net)[0],net_high=ci(net)[1])
        for key in METHODS[1:]:
            b = mark(a.loc[z.index],key,'89')
            delta = acc-block(b,start,counts)[0]
            info = dict(right=sum(b.correct),flips=sum(b.side!=z.side),
                        fixed=sum(z.correct&~b.correct),spoiled=sum(b.correct&~z.correct),
                        delta=z.correct.mean()-b.correct.mean(),low=ci(delta)[0],high=ci(delta)[1])
            row.update({key+'_'+name:t for name,t in info.items()})
        yield row


def probability(a):
    for u in [0,1,-1]:
        q = a[a.complete] if not u else a[a.complete&(a.u==u)]
        y = q.code89.ne(1).astype(float)
        for key in ['fraction','distance','reach','slow']:
            p = q.fraction if key=='fraction' else 1-q[key+'_miss']
            row = dict(u=u,method=key,n=len(q),contact=sum(y),mean=p.mean(),brier=((p-y)**2).mean())
            if key!='fraction':
                errors = []
                for i,name in enumerate(STATES):
                    r = q.code89.eq(i).astype(float)
                    row[name+'_n'] = int(r.sum())
                    row[name+'_brier'] = ((q[key+'_'+name]-r)**2).mean()
                    errors.append(row[name+'_brier'])
                row['four_sum'] = sum(errors)
            yield row


def groups(f,w):
    for (k,clock),a in f.groupby(['venue','clock']):
        for period,years in DATES.items():
            if period=='extra' and clock!='0h':
                continue
            yield (dict(venue=k,clock=clock,period=period),a[a.year.isin(years)],
                   w[(w.venue==k)&w.year.isin(years)])


def run(out):
    check('FORECAST','STRICT')
    c = read(HERE/'locked/calls.csv.gz')
    w = read(old.WAVE/'results/members.csv.gz')
    parts = [settle(k,y,c[(c.venue==k)&(c.year==y)],w) for k,y in CASES if y>=2024 or y==TAIL]
    f,members = [pd.concat(g,ignore_index=True) for g in zip(*parts)]
    bootstrap = weights()
    tables = dict(summary=[],paired=[],states=[])
    for ids,a,w in groups(f,members):
        for d in ('89','15'):
            base = mark(a,'away',d)
            for key in METHODS:
                q = mark(a,key,d)
                tables['summary'].extend(dict(**ids,method=key,**stats(w,q,base,d,s)) for s in [0,1,-1])
        if ids['period']=='main':
            tables['paired'].extend(dict(**ids,**row) for row in pairs(a,*bootstrap))
        tables['states'].extend(dict(**ids,**row) for row in probability(a))
    out.mkdir(exist_ok=False)
    f.to_csv(out/'ledger.csv.gz',index=False,compression=GZIP)
    members[members.year==TAIL].to_csv(out/'extra_waves.csv.gz',index=False,compression=GZIP)
    for tag,rows in tables.items():
        pd.DataFrame(rows).to_csv(out/(tag+'.csv'),index=False)
    print(len(f),{k:len(v) for k,v in tables.items()})


if __name__=='__main__':
    run(Path(sys.argv[1]))
