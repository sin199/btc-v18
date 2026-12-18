"""W03 reproducible replay. Labels are accessed for scoring after all forecasts."""
from collections import defaultdict
from itertools import product
from pathlib import Path
import argparse
import math
from baseline import (HERE,W01,ROOT,PERIODS,N,T,F,D,np,pd,bars,reference,neutral,build,checks,old)
from forecast import FILTERS,METHODS,features,issue,outcomes
import run as ledger
from sklearn.metrics import roc_auc_score,average_precision_score


def funding(k,n):
    raw = [pd.read_csv(ROOT/f'codex-b/data/{k}-funding.csv')]
    for f in [ROOT/'codex-b/versions/last-funding.csv',W01/'inputs/settlements.csv',
              HERE/'inputs/settlements.csv']:
        x = pd.read_csv(f)
        raw.append(x[x.venue==k])
    frame = pd.concat(raw,ignore_index=True)
    slots = np.rint((frame.ts_ms.to_numpy()-T)/(96*F)).astype(int)*96
    assert (abs(slots*F+T-frame.ts_ms.values)<=1000).all() and (np.diff(slots)==96).all()
    amounts = np.zeros(n)
    missing = np.zeros(n,int)
    missing[95*D+95::96] = 1
    mark = np.memmap(ROOT/'okx.bin',mode='r',dtype='<f8',shape=(N,9))[:,-1]
    for j,row in zip(slots,frame.itertuples()):
        if j>95*D:
            assert missing[j-1]==1
            price = row.mark if np.isfinite(row.mark) else mark[j-1]
            amounts[j-1] = row.rate*price
            missing[j-1] = 0
    assert not missing[275*D:].any()
    return np.r_[0,amounts.cumsum()],np.r_[0,missing.cumsum()]


def forecast_quality(y,p):
    enough = len(y)>0 and len(np.unique(y))==2
    return dict(n=len(y),observed=y.mean() if len(y) else np.nan,
         predicted=p.mean() if len(y) else np.nan,brier=((y-p)**2).mean() if len(y) else np.nan,
         auc=roc_auc_score(y,p) if enough else np.nan,
         ap=average_precision_score(y,p) if enough else np.nan)


def evaluate_scores(table,rec,k,phase,days):
    s = rec.Neutral.values
    for name,model,target in [('Vol','vol','event'),('Event','event','event'),('Room','room','room'),
                              ('Race','race','race'),('Risk','risk','risk'),('Win','win','win')]:
        if model in ('race','risk','win'):
            p = np.where(s>0,rec['p_'+model+'L'],rec['p_'+model+'S'])
            y = np.where(s>0,rec[target+'L'],rec[target+'S'])
        else:
            p,y = rec['p_'+model].values,rec[target].values
        for d in [0,*days]:
            for label,side in ledger.SIDES.items():
                take = ((d==0)|(rec.seg.values==d))&((side==0)|(s==side))
                table['forecasts'].append(dict(venue=k,phase=phase,seg=d,side=label,model=name,
                                  **forecast_quality(y[take].astype(float),p[take])))


def blocked(table,rec,k,phase):
    for m in FILTERS:
        for keep in [True,False]:
            a = rec[(rec[m]!=0)==keep]
            s = a.Neutral.to_numpy()
            mean = lambda name:np.where(s>0,a[name+'L'],a[name+'S']).mean() if len(a) else np.nan
            table['gate'].append(dict(venue=k,phase=phase,method=m,kept=keep,n=len(a),
                      no_event=(~a.event).sum(),room=a.room.mean(),race=mean('race'),risk=mean('risk'),
                      favorable_bp=mean('favorable'),adverse_bp=mean('adverse'),net_bp=mean('net'),
                      original_hits=a.original_hit.sum(),original_early=a.original_early.sum()))


def random_curve(g,events):
    # Direction-preserving baseline alerts cannot qualify for two separate same-side
    # events: same-side endpoints are at least 13 bars apart, and eligibility spans 11.
    sent = dict(zip(g.i,g.Neutral))
    n = int((g.Neutral!=0).sum())
    counts = []
    for e,s,first,slots in events:
        members = [j for j in slots if sent.get(j)==s]
        counts.append([len(members),sum(j+2<=first for j in members)])
    def expected(r):
        # Hypergeometric probability that the subset contains >= 1 eligible alert.
        if not counts or not n:
            return 0.,0.
        ans = []
        for col in zip(*counts):
            ans.append(sum(1-math.prod((n-r-h)/(n-h) for h in range(m)) for m in col if m))
        return ans
    return expected


def test(table,k,rec,logs):
    diff = ((rec.event-rec.p_vol)**2-(rec.event-rec.p_event)**2).values
    days = rec.i.to_numpy()//D-275
    rng = np.random.default_rng(190303)
    sample = ((rng.integers(0,90,(10000,13,1))+np.arange(7))%90).reshape(10000,-1)[:,:90]
    n = np.bincount(days,minlength=90)[sample].sum(1)
    u = np.bincount(days,weights=diff,minlength=90)[sample].sum(1)
    draws = u[n>0]/n[n>0]
    lo,hi = np.quantile(draws,[.0125,.9875])
    a,e = logs['Event']
    ref,base = logs['Neutral']
    table['tests'].append(dict(venue=k,n=len(diff),delta=diff.mean(),lo=lo,hi=hi,valid=len(draws),
        improvement=len(draws)>=9900 and lo>0,
        alerts=(~a.hit).sum()<(~ref.hit).sum() and (~a.hit).mean()<(~ref.hit).mean()
        and e.hit.sum()>=base.hit.sum() and e.early.sum()>=base.early.sum(),
        positive=a.net_bp.mean()>0))


def phase_report(table,k,b,cash,missing,phase,signals,rec):
    start,end,folds = PERIODS[phase]
    days = (366,) if phase=='extra' else folds
    label_days = list(days)
    grid = signals.set_index('i',drop=False)
    grid.index.name = None
    # The supplemental day is the second day of the last fold.
    if phase=='extra':
        grid['seg'] = 366
    span = range(start*D,end*D-12)
    trace = grid.drop(columns='i').reindex(span)
    trace.index.name = 'i'
    trace['ready'] = trace.choice.notna()
    table['decisions'].append(trace.reset_index().assign(venue=k,phase=phase))
    universe = [event for event in old.targets(b[:,4],b[:,1],end*D) if event[0]>=start*D+12]
    expected = random_curve(grid,universe)
    selected = rec[~rec.cal&~rec.warm].reset_index(drop=True)
    if phase=='extra':
        selected['seg'] = 366
    y = outcomes(b[:end*D],selected.i.to_numpy())
    scored = pd.concat([selected,y],axis=1)
    evaluate_scores(table,scored,k,phase,label_days)
    logs = {}
    for m in METHODS:
        a,e = ledger.measure(b,grid,m,universe,cash)
        unknown = (missing[a.i+13]-missing[a.i+2])>0
        a.loc[unknown,'funded_bp'] = np.nan
        a['funding_known'] = ~unknown
        logs[m] = a,e
        tag = dict(venue=k,phase=phase,method=m)
        ledger.log_method(b,a,e,table,tag,label_days)
        for r in table['summary'][-3:]:
            side = ledger.SIDES[r['side']]
            subset = a if not side else a[a.s==side]
            r['n_funded'] = int(subset.funding_known.sum())
            r['net_positive_rate'] = (subset.net_bp>0).mean()
            r['per_original_bp'] = ledger.divide(subset.net_bp.sum(),len(scored)) if not side else np.nan
        orig,ref = logs['Neutral']
        gain,early = expected(len(a)) if m in [*FILTERS,'Neutral'] else (np.nan,np.nan)
        if m=='Neutral':
            np.testing.assert_array_equal(a.i,scored.i)
            np.testing.assert_allclose([gain,early],[e.hit.sum(),e.early.sum()])
            scored['original_hit'] = a.hit
            scored['original_early'] = a.early
        table['changes'].append(dict(**tag,blocked=len(orig)-len(a),
            flips=(grid[m]*grid.Neutral<0).sum(),false_removed=(~orig.hit).sum()-(~a.hit).sum(),
            new_hits=(e.hit&~ref.hit).sum(),lost_hits=(~e.hit&ref.hit).sum(),
            new_early=(e.early&~ref.early).sum(),lost_early=(~e.early&ref.early).sum(),
            expected_random_hits=gain,expected_random_early=early))
    blocked(table,scored,k,phase)
    table['scored'].append(scored)
    if phase=='main':
        test(table,k,scored,logs)

def study(out):
    if out.exists():
        raise FileExistsError('Use a fresh output directory')
    build(out/'paths.csv.gz')
    bank = pd.read_csv(out/'paths.csv.gz')
    table = defaultdict(list)
    for k in ['bn','okx']:
        b = bars(k)
        x = features(b)
        ref = reference(k,bank)
        cash,missing = funding(k,len(b))
        for phase in PERIODS:
            print(k,phase,flush=True)
            base = neutral(k,ref,phase)
            signals,records,periods = issue(k,b,x,base,phase)
            table['folds'].extend(periods)
            table['candidates'].append(records)
            phase_report(table,k,b,cash,missing,phase,signals,records)
    for name,rows in table.items():
        data = pd.DataFrame(rows) if isinstance(rows[0],dict) else pd.concat(rows,ignore_index=True)
        gz = name in ('alerts','events','candidates','scored','decisions')
        data.to_csv(out/(name+('.csv.gz' if gz else '.csv')),index=False,float_format='%.17g',
                    compression={'method':'gzip','mtime':0} if gz else None)
    print(pd.DataFrame(table['tests']).to_string(index=False))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    study(parser.parse_args().output)
