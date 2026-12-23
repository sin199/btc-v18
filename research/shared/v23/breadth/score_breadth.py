"""Fixed-expiry and wave accounting. No fitting or rule selection."""
from freeze_breadth import (HERE,WAVE,Path,sys,read,market,
                             check,GROUPS,GZIP,np,pd,NAMES,D,STEP)
sys.path.insert(0,str(HERE.parent/'payoff'))
from score_payoff import book

FIRST = 1689379200000  # 2023-07-15 UTC, prior precision comparison
WEEK = 7*D*STEP
RULES = ('old',*NAMES,'same_btc','same_hour')


def price(k,y,q,members):
    b,m,v,_ = market(k,y)
    z = q.copy()
    z['old'] = z.old.ne(0)
    # Map only the issued rows to the existing, verified T+60 accounting.
    z['rank'],z['worth'],z['free'] = q.btc,q.breadth,q.stale
    out = book(k,y,b,m,v,z,members).drop(columns=['rank','worth','free'])
    out['old'] = q.loc[out.index,'old']
    return out


def scheduled(frame,rule):
    if rule=='old':
        q = frame[frame.old.ne(0)].copy()
        side = q.old
    elif rule in NAMES:
        q = frame[frame[rule]=='sent'].copy()
        side = q[rule+'_raw']
    else:
        q = frame[frame.breadth=='sent'].copy()
        side = np.sign(q.btc_score) if rule=='same_btc' else q.hour
    assert side.abs().eq(1).all()
    return q.assign(side=side.astype(int))


def stats(q,members):
    for delay in (15,89):
        y = 'y'+str(delay)
        m = members[members.ready & members[f'valid{delay}']]
        base = q.old.ne(0)&q[y].eq(q.old)
        old = set(q.wave_id[base])
        for rule in RULES:
            w = scheduled(q,rule)
            for s in (0,1,-1):
                f = w if not s else w[w.side==s]
                denom = set(m.wave if not s else m.wave[m.side==s])
                hit = f[y].eq(f.side)
                caught = set(f.wave_id[hit])
                assert caught<=denom
                g = f[f'gross{delay}']*f.side
                result = g-f[f'fund{delay}']*f.side
                net = result-f[f'fee{delay}']
                yield dict(rule=rule,side=s,delay=delay,sent=len(f),known=int(f.complete.sum()),
                           right=int(sum(g>0)),accuracy=g.gt(0).mean(),flat=int(sum(g==0)),
                           gross=g.mean(),net=net.mean(),stress=(result-f[f'stress{delay}']).mean(),
                           net_positive=int(sum(net>0)),early=int(sum(hit)),waves=len(caught),
                           eligible=len(denom),missed=len(denom-caught),lost=len((old&denom)-caught),
                           gained=len(caught-old))


def intervals(q,start,stop):
    end = (stop-start+WEEK-1)//WEEK
    indices = np.random.default_rng(2320).integers(end,size=(10000,end))
    counts = np.array([np.bincount(x,minlength=end) for x in indices],float)
    for s in (0,1,-1):
        f = scheduled(q,'breadth')
        if s:
            f = f[f.side==s]
        bins = np.zeros((end,6))
        g = f.gross89
        yes = g*f.side>0
        control = g*np.sign(f.btc_score)>0
        net = (g-f.fund89)*f.side-f.fee89
        week = (f.t-1-start)//WEEK
        np.add.at(bins,week,np.c_[np.ones(len(f)),yes,control,net.fillna(0),f.complete,
                                  f.side*f.hour<0])
        totals = counts@bins
        n,correct,ctrl,total,known,_ = totals.T
        ok = n>0
        low,high = np.quantile(np.c_[correct[ok],correct[ok]-ctrl[ok]]/n[ok,None],
                               [.025,.975],axis=0) if ok.any() else [[np.nan]*2]*2
        a = known>0
        lnet,hnet = np.quantile(total[a]/known[a],[.025,.975]) if a.any() else (np.nan,np.nan)
        delta = yes.mean()-control.mean()
        passed = len(f)>=40 and yes.mean()>=.7 and low[0]>.6 and low[1]>0 and net.mean()>0
        yield dict(side=s,sent=len(f),weeks=week.nunique(),right=int(sum(yes)),accuracy=yes.mean(),
                   low=low[0],high=high[0],same_btc_right=int(sum(control)),delta=delta,delta_low=low[1],
                   delta_high=high[1],fixed=int(sum(yes&~control)),spoiled=int(sum(~yes&control)),
                   net=net.mean(),net_low=lnet,net_high=hnet,draws=int(sum(ok)),passed=passed)


def run(out):
    check('ACTIONS')
    a = read(HERE/'predictions/actions.csv.gz')
    mem = read(WAVE/'results/members.csv.gz')
    periods = read(WAVE/'results/data.csv')
    issued = []
    for k,y in GROUPS:
        f = price(k,y,a.query('venue==@k and year==@y'),mem.query('venue==@k and year==@y'))
        issued.append(f)
        print(k,y,len(f),flush=True)
    ledger = pd.concat(issued,ignore_index=True)
    raw = read(HERE.parent/'payoff/results/issues.csv.gz').query('old')
    cols = ['venue','year','j','t','wave_id','y15','y89','gross15','gross89','fund15','fund89']
    pd.testing.assert_frame_equal(ledger.loc[ledger.old.ne(0),cols].reset_index(drop=True),
                                  raw[cols].reset_index(drop=True))
    summaries,paired = [],[]
    for k in ('bn','okx'):
        q = ledger[ledger.venue==k]
        for period in ('main','prior','2022','2023','2024','2025','2026'):
            cal = periods[periods.venue==k]
            cal = cal[cal.year<int(2026)] if period in ('main','prior') else cal[cal.year==int(period)]
            start = FIRST if period=='prior' else int(cal.start_ms.min())
            stop = int(cal.end_ms.max())
            f = q[(q.t>start)&(q.t<=stop)]
            m = mem[(mem.venue==k)&(mem.t>start)&(mem.t<=stop)]
            if period=='prior':
                assert sum(f.old.ne(0))==dict(bn=2329,okx=2223)[k]
            meta = dict(venue=k,period=period)
            summaries.extend(dict(**meta,**record) for record in stats(f,m))
            if period in ('main','prior','2026'):
                paired.extend(dict(**meta,**record) for record in intervals(f,start,stop))
    out.mkdir(parents=True,exist_ok=False)
    ledger.to_csv(out/'ledger.csv.gz',index=False,compression=GZIP)
    pd.DataFrame(summaries).to_csv(out/'summary.csv',index=False)
    pd.DataFrame(paired).to_csv(out/'paired.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
