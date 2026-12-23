"""Read locked forecasts, reconstruct each venue's own outcomes and compare identical clocks."""
from lock_mix import np,pd,HERE,old,REV,Path,sys,check,read,METHODS,GZIP,MARKETS
from score_reversal import book,WEEK
from sklearn.metrics import roc_auc_score

PERIODS = {'main':[2024,2025],'2024':[2024],'2025':[2025],'2026':[2026]}
CONTROLS = ['fade','trend','plain']
EQUAL = ['away','guard','direct','mix']


def settle(k,y,q,w):
    b,m,v,_ = old.data(k,y)
    columns = ['venue','year','j','day','t','u','raw_direct','p_launch','score_mix']
    items = [q.loc[q[key]!=0,columns].assign(method=key,side=q.loc[q[key]!=0,key].to_numpy()) for key in METHODS]
    issued = pd.concat(items,ignore_index=True)
    assert len(issued)==int(q[METHODS].ne(0).sum().sum()) and issued.side.ne(0).all()
    f = book(k,y,b,m,v,issued.assign(hour='sent',expiry='none',joint='none',combined='none'),w)
    f = f.drop(columns=['hour','expiry','joint','combined'])
    j = f.j.values
    f['exit'] = m[j*5+64,3].astype('int64')
    for d,n in [('89',2),('15',1)]:
        entry = m[j*5+5+n,0].astype('int64')
        f['entry'+d] = entry
        move = f.exit-entry
        f['gain'+d] = f.complete&(200*f.side*move>=entry)
        f['loss'+d] = f.complete&(200*f.side*move<=-entry)
        f['launch'+d] = f.j.isin(w.j[w.ready&w['valid'+d]])
        for key,side in zip(CONTROLS,[-f.u,f.u,f.raw_direct],strict=True):
            f[key+d] = f.complete&(side*move>0)
        assert (f['correct'+d]==(f.complete&(f.side*move>0))).all()
    return f


def summaries(f,w):
    for d in ['89','15']:
        eligible = w[w.ready&w['valid'+d]]
        for side in [0,1,-1]:
            q = f if not side else f[f.side==side]
            possible = set(eligible.wave if not side else eligible.wave[eligible.side==side])
            base = set(q.wave[q.method.eq('away')&q['early'+d]])
            for method in METHODS:
                a = q[q.method==method]
                r = a['correct'+d]
                event = a['launch'+d]
                caught = set(a.wave[a['early'+d]])
                assert caught<=possible
                yield dict(side=side,delay=int(d),method=method,n=len(a),right=int(r.sum()),accuracy=r.mean(),
                           unknown=sum(~a.complete),gain50=sum(a['gain'+d]),loss50=sum(a['loss'+d]),
                           onsets=int(event.sum()),onset_right=int(sum(event&r)),rest_right=int(sum(~event&r)),
                           held=sum(a['held'+d]),joint=sum(a['joint'+d]),caught=len(caught),available=len(possible),
                           missed=len(possible-caught),lost=len(base-caught),new=len(caught-base),
                           gross=a['gross'+d].mean(),fund=a['funding'+d].mean(),net=a['net'+d].mean(),
                           stress=a['stress'+d].mean(),positive=sum(a['net'+d]>0))


def contrasts(f,cal):
    start = int(cal.begin.min())
    n = int((cal.end.max()-start+WEEK-1)//WEEK)
    draws = np.random.default_rng(2370).integers(n,size=(10000,n))
    multiplicity = np.vstack([np.bincount(row,minlength=n) for row in draws])
    def ci(a):
        return np.percentile(a,[2.5,97.5]) if len(a) else (np.nan,np.nan)
    for side in [0,1,-1]:
        q = f[f.method=='mix']
        if side:
            q = q[q.side==side]
        data = np.zeros((n,5))
        ix = (q.t.values-1-start)//WEEK
        np.add.at(data,ix,np.column_stack([np.ones(len(q)),q.correct89,*[q[c+'89'] for c in CONTROLS]]))
        sims = multiplicity@data
        sims = sims[sims[:,0]>0]
        p = sims[:,1:]/sims[:,0,None]
        lo,hi = ci(p[:,0])
        r = q.correct89
        row = dict(side=side,n=len(q),right=int(sum(r)),accuracy=r.mean(),lo=lo,hi=hi,
                   weeks=sum(data[:,0]>0),draws=len(sims),net=q.net89.mean(),joint=sum(q.joint89))
        for i,key in enumerate(CONTROLS,1):
            v = q[key+'89']
            lower,upper = ci(p[:,0]-p[:,i])
            row.update({key+'_right':sum(v),key+'_gain':sum(r&~v),key+'_lost':sum(~r&v),
                        key+'_delta':r.mean()-v.mean(),key+'_low':lower,key+'_high':upper})
        row['passed'] = bool(len(q)>=40 and r.mean()>=.70 and lo>.60 and row['fade_low']>0 and
                             row['plain_low']>0 and row['net']>0 and row['joint']>0)
        yield row


def matching(f):
    q = f.assign(block=(f.day-275)//90)
    g = q[q.method.isin(EQUAL)].groupby(['year','block','side','method'])
    stats = g.agg(n=('j','size'),right=('correct89','sum'),known=('complete','sum'),net=('net89','sum'),
                  large_gain=('gain89','sum'),large_loss=('loss89','sum')).unstack(fill_value=0)
    for side in [0,1,-1]:
        a = stats if not side else stats[stats.index.get_level_values('side')==side]
        common = a['n'].min(axis=1)
        for key in EQUAL:
            table = a.xs(key,axis=1,level='method')
            exp = table.mul((common/table.n).fillna(0),axis=0).sum()
            yield dict(side=side,method=key,n=int(table.n.sum()),kept=int(common.sum()),
                       lost=int(table.n.sum()-common.sum()),strata=sum(common>0),
                       expected_right=exp.right,accuracy=exp.right/exp.n if exp.n else np.nan,
                       expected_gain=exp.large_gain,expected_loss=exp.large_loss,
                       net=exp.net/exp.known if exp.known else np.nan)


def ranking(f):
    for method in ['away','mix']:
        a = f[(f.method==method)&f.complete]
        for key in ['launch','direction']:
            y = a.launch89 if key=='launch' else a.correct89
            p = a.p_launch if key=='launch' else a.score_mix
            if key=='direction' and method!='mix':
                continue
            yield dict(method=method,target=key,n=len(a),positive=int(y.sum()),mean_score=p.mean(),
                       frequency=y.mean(),auc=roc_auc_score(y,p) if y.nunique()==2 else np.nan)


def run(out):
    check('FORECAST')
    calls = read(HERE/'locked/calls.csv.gz')
    calendar = read(REV/'results/calendar.csv')
    members = read(old.WAVE/'results/members.csv.gz')
    pieces = []
    for k,y in MARKETS:
        if y<2024:
            continue
        q = calls[(calls.venue==k)&(calls.year==y)]
        w = members[(members.venue==k)&(members.year==y)]
        pieces.append(settle(k,y,q,w))
    ledger = pd.concat(pieces,ignore_index=True)
    tables = {name:[] for name in ['summary','paired','matched','ranking']}
    for k in ['bn','okx']:
        for tag,years in PERIODS.items():
            def part(df):
                return df[(df.venue==k)&df.year.isin(years)]
            def add(name,items):
                tables[name].extend(dict(venue=k,period=tag,**row) for row in items)
            f = part(ledger)
            add('summary',summaries(f,part(members)))
            add('ranking',ranking(f))
            if tag=='main':
                add('paired',contrasts(f,part(calendar)))
                add('matched',matching(f))
    out.mkdir(exist_ok=False)
    ledger.to_csv(out/'ledger.csv.gz',index=False,compression=GZIP)
    for name,records in tables.items():
        pd.DataFrame(records).to_csv(out/(name+'.csv'),index=False)
    print({k:len(rows) for k,rows in tables.items()})


if __name__=='__main__':
    run(Path(sys.argv[1]))
