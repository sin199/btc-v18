"""Direct row sums, stratified expectation and resampled weekly totals from verified inputs."""
from collections import defaultdict
from fractions import Fraction
from reach_data import np,pd,HERE,sys,Path,read,check,old
from audit_paths import eq

PERIODS = {'main':(2024,2025),'2024':(2024,),'2025':(2025,),'2026':(2026,),'extra':(1222,)}
WEEK = 604800000
START,STOP = 1726531200000,1789171200000


def selected(f,r):
    return [z for z in f if z.venue==r.venue and z.clock==r.clock and z.year in PERIODS[r.period]]


def cohort(rows,key,side,keep):
    answer = []
    for a in rows:
        if key in ('strict','withheld') and (a.venue,a.clock,a.t) in keep:
            if key=='withheld':
                continue
        elif key=='strict':
            continue
        s = a.reach if key in ('strict','withheld','full') else getattr(a,key)
        if side in (0,s):
            answer.append((a,s))
    return answer


def numbers(records,d):
    stats = defaultdict(int)
    times = set()
    for a,s in records:
        stats['n'] += 1
        if not a.complete:
            stats['unknown'] += 1
            continue
        def val(name):
            return getattr(a,name+str(d))
        p = val('entry')
        move = s*(a.exit-p)
        gross = 10000*move/p
        fund = s*val('longFund')
        fees = (p+a.exit)/p
        net = gross-fund-7*fees
        early = val('earlySide')==s
        if early:
            times.add(a.wave)
        for name,value in dict(right=move>0,held=val('heldSide')==s,early=early,
                joint=early and val('heldSide')==s and 5000*move>7*p,positive=net>0,gross=gross,
                fund=fund,net=net,stress=gross-fund-15*fees,precontact=val('code')==0,
                never=val('code')==1,never_right=val('code')==1 and move>0,
                reversal=val('reversal'),reversal_wrong=val('reversal') and move<=0).items():
            stats[name] += value
    n = stats['n']
    priced = n-stats['unknown']
    stats['accuracy'] = stats['right']/n if n else np.nan
    for name in ('gross','fund','net','stress'):
        stats[name] = stats[name]/priced if priced else np.nan
    return stats,times


def summary(f,keep):
    sets = defaultdict(set)
    for file in (old.WAVE/'results/members.csv.gz',HERE/'round1/extra_waves.csv.gz'):
        for r in read(file).itertuples():
            if r.ready:
                for delay in (15,89):
                    if getattr(r,'valid'+str(delay)):
                        for s in (r.side,0):
                            sets[r.venue,r.year,delay,s].add(r.wave)
    counts = []
    for folder,baseline in [('round1','away'),('round2','full')]:
        data = read(HERE/folder/'summary.csv')
        for r in data.itertuples():
            possible = set().union(*(sets[r.venue,y,r.delay,r.side] for y in PERIODS[r.period]))
            q = selected(f,r)
            scores,waves = numbers(cohort(q,r.method,r.side,keep),r.delay)
            _,ref = numbers(cohort(q,baseline,r.side,keep),r.delay)
            assert waves<=possible
            scores.update(caught=len(waves),new=len(waves-ref),lost=len(ref-waves),
                          possible=len(possible),missed=len(possible-waves))
            names = data.columns[6:]
            eq([getattr(r,k) for k in names],[scores[k] for k in names])
        counts.append(len(data))
    return counts


def matches(f,keep):
    table = read(HERE/'round2/same_times.csv')
    for r in table.itertuples():
        q = [a for a in selected(f,r) if r.side in (0,a.reach)]
        def chosen(a):
            return (a.venue,a.clock,a.t) in keep
        def correct(a,tag):
            return a.complete and getattr(a,tag)*(a.exit-getattr(a,'entry'+str(r.delay)))>0
        bins = defaultdict(list)
        for a in q:
            bins[a.year,(a.j-79200)//25920,a.reach].append(a)
        matched = sum(Fraction(sum(chosen(a) for a in group),len(group))*
                      sum(correct(a,'reach') for a in group) for group in bins.values())
        active = [a for a in q if chosen(a)]
        removed = [a for a in q if not chosen(a)]
        hit = sum(correct(a,'reach') for a in removed)
        eq([r.n,r.right,r.withheld_right,r.withheld_wrong,r.matched_right,r.matched_accuracy],
           [len(active),sum(correct(a,'reach') for a in active),hit,len(removed)-hit,float(matched),
            float(matched)/len(active) if active else np.nan])
        for tag in ('away','distance'):
            result,_ = numbers([(a,getattr(a,tag)) for a in active],r.delay)
            eq([getattr(r,tag+'_'+k) for k in ['right','net','fixed','spoiled']],
               [result['right'],result['net'],sum(correct(a,'reach') and not correct(a,tag) for a in active),
                sum(correct(a,tag) and not correct(a,'reach') for a in active)])
    return len(table)


def diagnostics(rows,keep):
    states = read(HERE/'round1/states.csv')
    for r in states.itertuples():
        q = [a for a in selected(rows,r) if a.complete and r.u in [0,a.u]]
        assert len(q)==r.n and sum(a.code89!=1 for a in q)==r.contact
        if not q:
            assert np.isnan(r.brier)
            continue
        if r.method=='fraction':
            probabilities = [a.fraction for a in q]
        else:
            probs = [[getattr(a,r.method+'_'+s) for s in ('early','miss','hold','other')] for a in q]
            probabilities = [p[0]+p[2]+p[3] for p in probs]
            full = sum((v-int(a.code89==i))**2 for p,a in zip(probs,q) for i,v in enumerate(p))
            eq(r.four_sum,full/len(q))
        eq([r.mean,r.brier],[sum(probabilities)/len(q),
           sum((p-int(a.code89!=1))**2 for p,a in zip(probabilities,q))/len(q)])
    extra = []
    for venue in ('bn','okx'):
        for chosen in (True,False):
            q = [a for a in rows if a.venue==venue and a.clock=='0h' and a.year in (2024,2025)
                 and ((venue,a.clock,a.t) in keep)==chosen]
            flips = [a for a in q if a.reach==a.u]
            n = sum(a.complete and a.u*(a.exit-a.entry89)>0 for a in flips)
            extra.append(dict(venue=venue,selected=chosen,calls=len(q),toward=len(flips),
                              toward_right=n,away=len(q)-len(flips)))
    return pd.DataFrame(extra)


def bootstrap(rows,keep):
    report = read(HERE/'round2/paired.csv')
    first = read(HERE/'round1/paired.csv')
    verified = []
    for r in report.itertuples():
        q = cohort(selected(rows,r),'full',r.side,keep)
        n = (STOP-START+WEEK-1)//WEEK
        wk = np.zeros((n,12))
        for a,s in q:
            v = wk[(a.t-1-START)//WEEK]
            right = a.complete and s*(a.exit-a.entry89)>0
            v[0] += 1
            v[1] += right
            strict = (a.venue,a.clock,a.t) in keep
            if strict:
                v[2] += 1
                v[3] += right
            if a.complete:
                net = (s*10000*(a.exit-a.entry89)-7*(a.exit+a.entry89))/a.entry89-s*a.longFund89
                if strict:
                    v[4:6] += [1,net]
                v[6:8] += [1,net]
                for i,tag in enumerate(['away','toward','distance','slow']):
                    v[8+i] += getattr(a,tag)*(a.exit-a.entry89)>0
        rng = np.random.default_rng(2377)
        z = np.vstack([wk[rng.integers(n,size=(250,n))].sum(1) for _ in range(40)])
        def interval(values):
            return np.quantile(values[np.isfinite(values)],[.025,.975])
        with np.errstate(invalid='ignore'):
            ref,acc,pnl,full = [z[:,i+1]/z[:,i] for i in (0,2,4,6)]
            eq([r.low,r.high,r.delta_low,r.delta_high,r.net_low,r.net_high],
               [*interval(acc),*interval(acc-ref),*interval(pnl)])
            a = first[(first.venue==r.venue)&(first.clock==r.clock)&(first.side==r.side)].iloc[0]
            eq([a.low,a.high,a.net_low,a.net_high],[*interval(ref),*interval(full)])
            for i,tag in enumerate(['away','toward','distance','slow']):
                eq([a[tag+'_low'],a[tag+'_high']],interval(ref-z[:,8+i]/z[:,0]))
        scores,_ = numbers(cohort(selected(rows,r),'strict',r.side,keep),89)
        eq([r.n,r.right,r.net,r.joint,r.weeks,r.draws,r.base,r.base_right,r.accuracy,r.delta],
           [scores['n'],scores['right'],scores['net'],scores['joint'],sum(wk[:,2]>0),
            sum(np.isfinite(acc)),len(q),wk[:,1].sum(),scores['accuracy'],scores['accuracy']-wk[:,1].sum()/len(q)])
        passed = r.delta_low>0 if not r.side else (
            r.n>=40 and r.right*10>=r.n*7 and r.low>.60 and r.net>0 and r.joint>=1)
        assert r.passed==passed
        if r.clock=='0h':
            verified.append(passed)
    assert len(verified)==6
    verdict = 'candidate' if all(verified) else 'retired'
    assert (HERE/'round2/decision.txt').read_text().strip()==verdict
    return len(report),verdict


def run():
    check('FORECAST','STRICT','ROUND1','ROUND2')
    f = list(read(HERE/'round1/ledger.csv.gz').itertuples())
    keep = {(r.venue,r.clock,r.t) for r in read(HERE/'strict/decisions.csv.gz').itertuples() if r.selected}
    diagnostics(f,keep).to_csv(Path(sys.argv[1]).parent/'flips.csv',index=False)
    first,second = summary(f,keep)
    same = matches(f,keep)
    n,decision = bootstrap(f,keep)
    return pd.DataFrame([dict(calls=len(f),selected=len(keep),round1=first,round2=second,
                              matched=same,paired=n,verdict=decision)])


if __name__=='__main__':
    a = run()
    print(a.to_string(index=False))
    a.to_csv(Path(sys.argv[1]),index=False)
