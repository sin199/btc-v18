"""Settle only the frozen predictions. Block-bootstrap all comparisons on the same weeks."""
from freeze_risk import (np,pd,HERE,FIRST,REV,old,pin,read,Path,sys,RULES,GZIP,MARKETS,decide)
sys.path.insert(0,str(FIRST))
import settle

TEST = [(k,y) for k,y in MARKETS if y>=2024]
PERIODS = {'main':[2024,2025],'2024':[2024],'2025':[2025],'2026':[2026]}
MATCH = {'all_five':['base','quiet','regime','direction','guard'],'two':['base','guard']}
CONTROLS = ['base','direction','quiet']


def summary(f,w):
    for d in ['89','15']:
        eligible = w[w.ready&w['valid'+d]]
        for s in [0,1,-1]:
            q = f if not s else f[f.side==s]
            possible = set(eligible.wave if not s else eligible.wave[eligible.side==s])
            original = set(q.wave[q['early'+d]])
            assert original<=possible
            for rule in RULES:
                if rule=='receipt' and d=='15':
                    continue
                a = q[q[rule]]
                good = a['correct'+d]
                large = a['large'+d]
                n = int(a.complete.sum())
                got = set(a.wave[a['early'+d]])
                net = a['net'+d]
                yield dict(side=s,delay=int(d),rule=rule,sent=len(a),withheld=len(q)-len(a),
                           right=int(good.sum()),accuracy=good.mean(),priced=n,unknown=len(a)-n,
                           large=int(large.sum()),large_rate=large.sum()/n if n else np.nan,
                           toward=int(a['toward'+d].sum()),previous=int(a['old'+d].sum()),
                           touched=int(sum(a.complete&~a['untouched'+d])),
                           clear_right=int(sum(good&a['clear'+d])),held=int(a['held'+d].sum()),
                           caught=len(got),available=len(possible),missed=len(possible-got),
                           lost=len(original-got),retained=len(got)/len(original) if original else np.nan,
                           joint=int(a['joint'+d].sum()),positive=int(sum(net>0)),
                           gross=a['gross'+d].mean(),fund=a['funding'+d].mean(),net=net.mean(),
                           stress=a['stress'+d].mean())


def interval(arr):
    clean = arr[np.isfinite(arr)]
    return np.percentile(clean,[2.5,97.5]) if len(clean) else (np.nan,np.nan)


def paired(f,begin,end):
    total = (end-begin+settle.WEEK-1)//settle.WEEK
    ids = np.random.default_rng(2317).integers(total,size=(10000,total))
    mult = np.array([np.bincount(i,minlength=total) for i in ids])
    for s in (0,1,-1):
        q = f if not s else f[f.side==s]
        rates,draws = {},{}
        for name in ['guard',*CONTROLS]:
            a = q[q[name]]
            week = (a.t.to_numpy()-1-begin)//settle.WEEK
            counts = np.zeros((total,4))
            np.add.at(counts,week,np.column_stack([a.correct89,np.ones(len(a)),a.large89,a.complete]))
            stats = mult@counts
            with np.errstate(invalid='ignore'):
                rates[name] = counts.sum(0)[::2]/counts.sum(0)[1::2]
                draws[name] = stats[:,::2]/stats[:,1::2]
        a = q[q.guard]
        lo,hi = interval(draws['guard'][:,0])
        err_lo,err_hi = interval(draws['guard'][:,1])
        result = dict(side=s,n=len(a),accuracy=rates['guard'][0],lo=lo,hi=hi,
                      large_rate=rates['guard'][1],err_lo=err_lo,err_hi=err_hi,
                      net=a.net89.mean(),joint=int(a.joint89.sum()))
        for name in CONTROLS:
            for i,metric in enumerate(['acc','large']):
                key = name+'_'+metric
                diff = draws['guard'][:,i]-draws[name][:,i]
                left,right = interval(diff)
                result[key] = rates['guard'][i]-rates[name][i]
                result[key+'_low'] = left
                result[key+'_high'] = right
                result[key+'_n'] = int(np.isfinite(diff).sum())
        result['passed'] = bool(len(a)>=40 and result['accuracy']>=.70 and lo>.60 and result['net']>0 and
                                result['joint']>0 and all(result[n+'_acc_low']>0 and result[n+'_large_high']<0
                                                        for n in ['base','direction']))
        yield result


def matched(f):
    q = f.assign(block=(f.day-275)//90)
    keys = ['year','block','side']
    for scheme,names in MATCH.items():
        groups = {}
        for name in names:
            a = q[q[name]]
            groups[name] = a.groupby(keys).agg(n=('j','size'),right=('correct89','sum'),
                large=('large89','sum'),known=('complete','sum'),net=('net89','sum'))
        budget = pd.concat([g.n for g in groups.values()],axis=1).fillna(0).min(axis=1)
        for s in (0,1,-1):
            take = budget if not s else budget[budget.index.get_level_values('side')==s]
            for name,g in groups.items():
                part = g.reindex(take.index,fill_value=0)
                w = (take/part.n).fillna(0)
                expected = part.mul(w,axis=0).sum()
                yield dict(scheme=scheme,side=s,rule=name,n=int(part.n.sum()),kept=int(take.sum()),
                           dropped=int(part.n.sum()-take.sum()),strata=int(sum(take>0)),
                           expected_known=expected.known,expected_right=expected.right,expected_large=expected.large,
                           accuracy=expected.right/expected.n if expected.n else np.nan,
                           large_rate=expected.large/expected.known if expected.known else np.nan,
                           net=expected.net/expected.known if expected.known else np.nan)


def cancel(f):
    for s in [0,1,-1]:
        a = f if not s else f[f.side==s]
        q = a[a.guard&~a.receipt]
        yield dict(side=s,guard=int(a.guard.sum()),cancelled=len(q),touched=int(q.first_minute.eq('hit').sum()),
                   bad=int(q.first_minute.eq('bad').sum()),right=int(q.correct89.sum()),
                   large=int(q.large89.sum()),net_positive=int(sum(q.net89>0)),joint=int(q.joint89.sum()),
                   remaining_touched=int(sum(a.receipt&a.complete&~a.untouched89)))


def run(out):
    pin('FORECAST')
    decision = read(HERE/'locked/predictions.csv.gz')
    calendar = read(REV/'results/calendar.csv')
    members = read(old.WAVE/'results/members.csv.gz')
    rows = []
    for k,y in TEST:
        q = decision[(decision.venue==k)&(decision.year==y)]
        w = members[(members.venue==k)&(members.year==y)]
        f = settle.evaluate(k,y,q,w)
        for lag in ['89','15']:
            entry = f['entry'+lag]
            move = (f.exit-entry)*f.side
            f['large'+lag] = f.complete&(move*200<=-entry)
            f['old'+lag] = f.complete&((f.exit-entry)*f.previous>0)
            np.testing.assert_array_equal(f['correct'+lag],f['away'+lag])
        rows.append(f)
        print(k,y,len(q),flush=True)
    ledger = pd.concat(rows,ignore_index=True)
    tables = {n:[] for n in ['summary','paired','matched','cancel']}
    for k in ['bn','okx']:
        for tag,years in PERIODS.items():
            def part(data):
                return data[(data.venue==k)&data.year.isin(years)]
            def add(key,items):
                tables[key].extend(dict(venue=k,period=tag,**row) for row in items)
            f,cal = part(ledger),part(calendar)
            add('summary',summary(f,part(members)))
            add('cancel',cancel(f))
            if tag=='main':
                add('paired',paired(f,cal.begin.min(),cal.end.max()))
                add('matched',matched(f))
    out.mkdir(exist_ok=False)
    ledger.to_csv(out/'ledger.csv.gz',index=False,compression=GZIP)
    for name,rows in tables.items():
        pd.DataFrame(rows).to_csv(out/(name+'.csv'),index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
