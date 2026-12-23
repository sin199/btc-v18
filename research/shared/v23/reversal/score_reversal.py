"""Evaluate the frozen clocks on the same calendar, including windows they never selected."""
from freeze import (HERE,WAVE,Path,sys,read,np,pd,check,CASES,GZIP,D,H,STEP,MINUTE,
                    START,RULES,data,gather,cluster,classify)
from waves import windows
sys.path.insert(0,str(HERE.parent/'payoff'))
from score_payoff import cashflows

WEEK = 7*D*STEP


def opportunity(k,y,b,m,v,x,members):
    if y>=2022:
        return members.query('venue==@k and year==@y').copy()
    w = windows(b,m,v,x)
    start = cluster(w,30)
    w['wave'] = w.side*start
    for d,lag in [(15,1),(89,2)]:
        w['valid'+str(d)] = (w.t+(lag+10)*MINUTE<=start)&(w['second'+str(d)]==w.side)
    return w.assign(venue=k,year=y)


def book(k,y,b,m,v,c,w):
    q = c[c[RULES].eq('sent').any(axis=1)].copy()
    j = q.j.to_numpy()
    np.testing.assert_array_equal(q.t,b.t.values[j])
    q['complete'] = v[j]
    r = w.set_index('j').reindex(j)
    q['wave'] = r.wave.fillna(0).astype(np.int64).to_numpy()
    if y<2022:
        rates = read(gather.DATA/'funding.csv').set_index('stamp').rate
        flows = (b.set_index('t').close.reindex(rates.index)*rates).dropna().to_dict()
    else:
        flows = cashflows(k,y,b,q.t)
    ts = np.array(sorted(flows),np.int64)
    dollars = np.r_[0.,np.cumsum([flows[t] for t in ts])]
    due = q.t.to_numpy()+60*MINUTE
    idx = (j+1)*5
    s = q.side.to_numpy()
    pos = [m[idx+offset,3].astype(np.int64) for offset in (29,44,59)]
    first = np.full(len(q),np.nan)
    if v[j].any():
        first[v[j]] = classify(m,j[v[j]],0,0)[1]
    q['touch_min'] = first
    for d,lag in [(15,1),(89,2)]:
        p = m[idx+lag,0].astype(np.int64)
        p[~v[j]] = 1
        payment = dollars[np.searchsorted(ts,due,'right')]-dollars[
            np.searchsorted(ts,q.t.to_numpy()+lag*MINUTE,'right')]
        a,h,end = [s*(z-p) for z in pos]
        gross = end*1e4/p
        fund = s*payment*1e8/p
        fee_units = 1+pos[-1]/p
        early = r['valid'+str(d)].eq(True).to_numpy()&(r.side.to_numpy()==s)
        held = (a>0)&(h>0)&(end>0)
        for name,value in dict(gross=gross,funding=fund,net=gross-fund-7*fee_units,
                               stress=gross-fund-15*fee_units,mid30=a*1e4/p,mid45=h*1e4/p).items():
            q[name+str(d)] = np.where(v[j],value,np.nan)
        for name,value in dict(correct=end>0,faded=((a>0)|(h>0))&(end<=0),held=held,
                               early=early,joint=early&held&(end*5000>7*p)).items():
            q[name+str(d)] = value & v[j]
    return q


def summarize(f,members):
    counts = {}
    for delay in [15,89]:
        d = str(delay)
        m = members[members.ready & members['valid'+d]]
        for s in [0,1,-1]:
            denominator = set(m.wave if not s else m.wave[m.side==s])
            for rule in RULES:
                q = f[(f[rule]=='sent')&((f.side==s) if s else True)]
                got = set(q.wave[q['early'+d]])
                assert got<=denominator
                counts[rule] = got
                net = q['net'+d]
                right = q['correct'+d]
                yield dict(rule=rule,delay=delay,side=s,sent=len(q),priced=int(q.complete.sum()),
                      right=int(right.sum()),accuracy=right.mean(),held=int(q['held'+d].sum()),
                      faded=int(q['faded'+d].sum()),early=int(q['early'+d].sum()),
                      joint=int(q['joint'+d].sum()),fast=int(sum(q.touch_min.between(0,10+(delay==89)))),
                      no_touch=int(sum(q.touch_min==-1)),waves=len(got),available=len(denominator),
                      missed=len(denominator-got),new=len(got-counts['hour']),lost=len(counts['hour']-got),
                      positive=int(sum(net>0)),right_unpaid=int(sum(right&(net<=0))),
                      gross=q['gross'+d].mean(),funding=q['funding'+d].mean(),
                      net=net.mean(),stress=q['stress'+d].mean())


def compare(f,begin,end):
    n = (end-begin+WEEK-1)//WEEK
    rng = np.random.default_rng(2321)
    indices = rng.integers(n,size=(10000,n))
    count = np.vstack([np.bincount(x,minlength=n) for x in indices])
    def span(x):
        return np.quantile(x,[.025,.975]) if len(x) else (np.nan,np.nan)
    for s in [0,1,-1]:
        q = f if not s else f[f.side==s]
        a = np.zeros((n,7))
        for rule,offset in [('combined',0),('hour',2)]:
            records = q[q[rule]=='sent']
            week = (records.t.to_numpy()-1-begin)//WEEK
            np.add.at(a[:,offset],week,1)
            np.add.at(a[:,offset+1],week,records.correct89.to_numpy())
            if rule=='combined':
                np.add.at(a[:,4:],week,np.c_[records.complete,records.net89.fillna(0),records.joint89])
        sent,wins,base,bwin,priced,net,joint = a.sum(axis=0)
        size,w,b,t,p,profit,_ = (count@a).T
        good = (size>0)&(b>0)
        minacc,maxacc = span(w[size>0]/size[size>0])
        low,high = span(w[good]/size[good]-t[good]/b[good])
        lnet,hnet = span(profit[p>0]/p[p>0])
        acc = wins/sent if sent else np.nan
        delta = acc-bwin/base if base else np.nan
        pass_gate = sent>=40 and acc>=.7 and minacc>.60 and low>0 and net>0 and joint>0
        yield dict(side=s,sent=int(sent),weeks=int(sum(a[:,0]>0)),right=int(wins),
                   accuracy=acc,low=minacc,high=maxacc,baseline=int(base),base_right=int(bwin),
                   delta=delta,delta_low=low,delta_high=high,net=net/priced if priced else np.nan,
                   net_low=lnet,net_high=hnet,joint=int(joint),trials=int(sum(good)),passed=pass_gate)


def sections(book,calendar,members):
    for k in ['bn','okx']:
        for period in ['main','2026','early','2020','2021','2022','2023','2024','2025']:
            years = {'main':[2022,2023,2024,2025],'early':[2020,2021]}.get(period)
            if not years:
                years = [int(period)]
            def choose(q):
                return q[(q.venue==k)&q.year.isin(years)]
            cal = choose(calendar)
            if not len(cal):
                continue
            yield dict(venue=k,period=period),choose(book),choose(members),int(cal.begin.min()),int(cal.end.max())


def run(out):
    check('ACTIONS')
    old = read(WAVE/'results/members.csv.gz')
    actions = read(HERE/'predictions/actions.csv.gz')
    issues,calendar,extra = [],[],[]
    for k,y in CASES:
        b,m,v,x = data(k,y)
        members = opportunity(k,y,b,m,v,x,old)
        if y<2022:
            extra.append(members)
        c = actions.query('venue==@k and year==@y')
        ledger = book(k,y,b,m,v,c,members)
        issues.append(ledger)
        calendar.append(dict(venue=k,year=y,begin=b.t.iat[START]-STEP,end=b.t.iat[-1],
                             windows=len(members),issued=len(ledger),missing=sum(~ledger.complete)))
        print(k,y,len(ledger),flush=True)
    ledger = pd.concat(issues,ignore_index=True)
    bounds = pd.DataFrame(calendar)
    members = pd.concat([old,*extra],ignore_index=True)
    summaries,pairs = [],[]
    for meta,f,w,start,stop in sections(ledger,bounds,members):
        summaries.extend(dict(**meta,**row) for row in summarize(f,w))
        if meta['period'] in ['main','early','2026']:
            pairs.extend(dict(**meta,**row) for row in compare(f,start,stop))
    out.mkdir(exist_ok=False,parents=True)
    pd.DataFrame(summaries).to_csv(out/'summary.csv',index=False)
    pd.DataFrame(pairs).to_csv(out/'paired.csv',index=False)
    bounds.to_csv(out/'calendar.csv',index=False)
    ledger.to_csv(out/'ledger.csv.gz',index=False,compression=GZIP)
    pd.concat(extra,ignore_index=True).to_csv(out/'early_windows.csv.gz',index=False,compression=GZIP)


if __name__=='__main__':
    run(Path(sys.argv[1]))
