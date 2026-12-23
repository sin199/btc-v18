"""Simulated receipts, outcomes and paired score changes. No refitting."""
from lock_paths import (HERE,old,read,REV,LABELS,METHODS,labels,check,CASES,pd,np,sys,Path,GZIP,json)
from score_reversal import book,WEEK
from sklearn.metrics import roc_auc_score

DATES = {'main':[2024,2025],'2024':[2024],'2025':[2025],'2026':[2026]}
BASE = ['away','binary','toward','shape']


def settle(k,y,c,w):
    b,m,valid,_ = old.data(k,y)
    raw = c.copy()
    raw['same'] = c.t.isin(c.t[c.clock=='0h'])&c.t.isin(c.t[c.clock=='12h'])
    wanted = ['venue','year','clock','t','j','level','u','reason','same']+METHODS
    f = pd.concat([raw[wanted].assign(method=tag,side=raw[tag]) for tag in METHODS],ignore_index=True)
    f = book(k,y,b,m,valid,f.assign(combined='sent',hour='none',joint='none',expiry='none'),w)
    f.drop(columns=['combined','hour','joint','expiry'],inplace=True)
    idx = (f.j.values+1)*5
    f['exit'] = m[idx+59,3].astype('int64')
    for d,offset in [('89',2),('15',1)]:
        f['entry'+d] = price = m[idx+offset,0].astype('int64')
        f['state'+d] = np.where(f.complete,labels(f,m,offset),np.nan)
        near = np.where(f.u.values[:,None]>0,m[idx[:,None]+np.arange(offset),1],
                        m[idx[:,None]+np.arange(offset),2]).astype('int64')
        f['touched'+d] = f.complete&(f.u.values[:,None]*(near-f.level.values[:,None])>=0).any(1)
        assert (f['correct'+d]==(f.complete&(f.side*(f.exit-price)>0))).all()
    return f


def summarize(f,w):
    for d in ['89','15']:
        available = w[w.ready&w['valid'+d]]
        for side in [0,1,-1]:
            q = f if not side else f[f.side==side]
            possible = set(available.wave if not side else available.wave[available.side==side])
            ref = set(q.wave[(q.method=='away')&q['early'+d]])
            for tag in METHODS:
                a = q[q.method==tag]
                right = a['correct'+d]
                got = set(a.wave[a['early'+d]])
                assert got<=possible
                net = a['net'+d]
                yield dict(delay=int(d),side=side,method=tag,n=len(a),right=sum(right),accuracy=right.mean(),
                           unknown=sum(~a.complete),touched=sum(a['touched'+d]),clear_right=sum(right&~a['touched'+d]),
                           gross=a['gross'+d].mean(),fund=a['funding'+d].mean(),net=net.mean(),positive=sum(net>0),
                           stress=a['stress'+d].mean(),held=sum(a['held'+d]),joint=sum(a['joint'+d]),
                           caught=len(got),possible=len(possible),missed=len(possible-got),new=len(got-ref),lost=len(ref-got))


def paired(f,cal):
    start = int(cal.begin.min())
    weeks = int((cal.end.max()-start+WEEK-1)//WEEK)
    indices = np.random.default_rng(2362).integers(weeks,size=(10000,weeks))
    multiplicity = np.stack([np.bincount(row,minlength=weeks) for row in indices])
    def ci(z):
        return np.percentile(z,[2.5,97.5]) if len(z) else [np.nan,np.nan]
    for side in [0,1,-1]:
        q = f if not side else f[f.side==side]
        a = q.correct89
        alt = {key:q.complete&(q[key]*(q.exit-q.entry89)>0) for key in BASE}
        data = np.zeros((weeks,2+len(BASE)))
        np.add.at(data,(q.t.values-1-start)//WEEK,np.column_stack([np.ones(len(q)),a,*alt.values()]))
        batch = multiplicity@data
        draws = batch[batch[:,0]>0]
        rates = draws[:,1:]/draws[:,0,None]
        lo,hi = ci(rates[:,0])
        row = dict(side=side,n=len(q),right=sum(a),accuracy=a.mean(),lo=lo,hi=hi,draws=len(draws),
                   weeks=sum(data[:,0]>0),net=q.net89.mean(),joint=sum(q.joint89))
        for i,(key,b) in enumerate(alt.items(),1):
            small,large = ci(rates[:,0]-rates[:,i])
            row.update({key+'_flips':sum(q.side!=q[key]),key+'_right':sum(b),key+'_fixed':sum(a&~b),
                        key+'_spoiled':sum(b&~a),key+'_delta':a.mean()-b.mean(),key+'_lo':small,key+'_hi':large})
        row['target'] = bool(side!=0 and len(q)>=40 and a.mean()>=.70 and lo>.60 and row['net']>0 and row['joint']>0)
        yield row


def states(q,h):
    for u in [0,1,-1]:
        rows = q if not u else q[q.u==u]
        a = rows[rows.complete]
        for value in LABELS:
            obs = a.state89==value
            p = a['p'+str(value)]
            base = np.array([h[f'{r.venue}_{r.u}']['freq'][str(value)] for r in a.itertuples()])
            brier = ((obs.astype(int)-p)**2).mean()
            naive = ((base-obs.astype(int))**2).mean()
            changed = obs&(a.side!=a.away)
            yield dict(u=u,state=value,priced=len(a),count=sum(obs),frequency=obs.mean(),predicted=p.mean(),
                       brier=brier,prior_brier=naive,improvement=naive-brier,
                       auc=roc_auc_score(obs,p) if obs.nunique()==2 else np.nan,
                       reported_toward=sum(changed),toward_total=sum(a.side==a.u),touched=sum(obs&a.touched89),
                       correct=sum(obs&a.correct89),early=sum(obs&a.early89))


def groups(f):
    for tag,mask in [('all',f.t.notna()),('same',f.same),('distinct',~f.same)]:
        a = f[mask]
        b = a.complete&(a.away*(a.exit-a.entry89)>0)
        yield dict(sample=tag,n=len(a),right=sum(a.correct89),accuracy=a.correct89.mean(),away_right=sum(b),
                   away_accuracy=b.mean(),changed=sum(a.side!=a.away),fixed=sum(a.correct89&~b),
                   spoiled=sum(b&~a.correct89),unknown=sum(~a.complete),net=a.net89.mean())


def run(out):
    check('FORECAST')
    c = read(HERE/'locked/calls.csv.gz')
    h = json.loads((HERE/'locked/models.json').read_text())
    w = read(old.WAVE/'results/members.csv.gz')
    cal = read(REV/'results/calendar.csv')
    pieces = []
    for k,y in CASES:
        if y<2024:
            continue
        def part(a):
            return a[(a.venue==k)&(a.year==y)]
        pieces.append(settle(k,y,part(c),part(w)))
    ledger = pd.concat(pieces,ignore_index=True)
    pcols = ['p'+str(i) for i in LABELS]
    path = ledger[ledger.method=='path'].merge(c[['venue','t','clock',*pcols]],on=['venue','clock','t'],
                                             validate='one_to_one')
    records = {tag:[] for tag in ['summary','paired','states','overlap']}
    for k in ['bn','okx']:
        for clock in ['0h','12h']:
            for period,years in DATES.items():
                def subset(a):
                    return a[(a.venue==k)&a.year.isin(years)]
                def add(tag,rows):
                    records[tag].extend(dict(venue=k,clock=clock,period=period,**r) for r in rows)
                f = subset(ledger[ledger.clock==clock])
                a = subset(path[path.clock==clock])
                add('summary',summarize(f,subset(w)))
                add('overlap',groups(a))
                add('states',states(a,h))
                if period=='main':
                    add('paired',paired(a,subset(cal)))
    out.mkdir(exist_ok=False)
    ledger.to_csv(out/'ledger.csv.gz',index=False,compression=GZIP)
    for tag,table in records.items():
        pd.DataFrame(table).to_csv(out/(tag+'.csv'),index=False)
    different = path[path.path!=path.away].copy()
    different['fixed'] = different.correct89
    different['spoiled'] = different.complete&(different.gross89<0)
    different.to_csv(out/'flips.csv',index=False)
    print({key:len(table) for key,table in records.items()},'changes',len(different))


if __name__=='__main__':
    run(Path(sys.argv[1]))
