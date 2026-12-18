"""Score a frozen, label-free prediction grid against fixed early opportunities."""
from pathlib import Path
import argparse
import subprocess
from split import HERE,PD4,tapes,np,pd,LO,N,D,universe,check
from clock03 import match,metrics,settle

RULES = ['original','reverse','ridge','count','split','selective']


def opportunities(pool,grid,dense):
    choices = []
    consumed = set()
    indices = set(grid.index)
    for e,s,first,slots in pool:
        valid = [i for i in slots if first-i>=3 and i in indices and i not in consumed]
        if not valid:
            continue
        i = valid[0]
        if not dense:
            consumed.add(i)
        choices.append(dict(e=e,side=s,first=first,i=i,lead_s=(first-i)*300-15))
    return pd.DataFrame(choices).join(grid.drop(columns=['venue','start']),on='i',validate='m:1')


def counts(g,label,scope,den):
    out = []
    for s in [0,1,-1]:
        part = g if not s else g[g.side==s]
        pick = part[label]
        right = pick==part.side
        abstain = pick==0
        out.append(dict(scope=scope,rule=label,actual_side=s,events=den[s],eligible=len(part),
            right=right.sum(),wrong=(pick==-part.side).sum(),abstain=abstain.sum(),
            share=right.mean(),accuracy=right.sum()/(~abstain).sum() if (~abstain).any() else np.nan,
            recall=right.sum()/den[s],missed=den[s]-right.sum(),
            corrected=(right&(part.original!=part.side)).sum(),lost=((~right)&(part.original==part.side)).sum(),
            avoided=(abstain&(part.split==-part.side)).sum(),given_up=(abstain&(part.split==part.side)).sum()))
    return out


def paired(g,scope):
    idx = np.random.default_rng(1912051).integers(0,270,(10000,39))
    ix = ((idx[:,:,None]+np.arange(7))%270).reshape(10000,-1)[:,:270]
    days = g.e.to_numpy()//D-95
    n = np.bincount(days,minlength=270)[ix].sum(1)
    for label in ['reverse','count']:
        diff = (g.split==g.side).astype(int)-(g[label]==g.side).astype(int)
        totals = np.bincount(days,weights=diff,minlength=270)[ix].sum(1)
        sims = totals[n>0]/n[n>0]
        lo,hi = np.quantile(sims,[.003125,.996875])
        yield dict(scope=scope,control=label,n=len(g),delta=diff.mean(),lo=lo,hi=hi,
            valid=len(sims),passed=scope=='alerts' and len(g)>=30 and len(sims)>=9900 and lo>0)


def score(k,start,b,grid,orig):
    grid = grid.set_index('i',verify_integrity=True)
    alerts = grid.loc[orig.i].copy()
    np.testing.assert_array_equal(alerts.original,orig.original)
    np.testing.assert_array_equal(alerts.decision_ms,orig.decision_ms)
    alerts['ridge'] = orig.ridge.to_numpy()
    alerts['beijing'] = orig.beijing.to_numpy()
    assert alerts.ready.all()
    pool = universe(b,LO,N)
    den = {s:sum(not s or d==s for e,d,f,slots in pool) for s in (0,1,-1)}
    groups,tests,paired_rows = [],[],[]
    for scope,part in [('alerts',alerts),('shadow',grid[grid.ready])]:
        g = opportunities(pool,part,scope=='shadow')
        for label in RULES:
            if label in part:
                groups.extend(counts(g,label,scope,den))
        tests.extend(paired(g,scope))
        paired_rows.append(g.assign(scope=scope))
    signal,costs,cash = [],[],[]
    for label in RULES:
        sent = {i:int(v) for i,v in alerts[label].items() if v!=0}
        ledger = settle(b,sent)
        cash.append(ledger.assign(rule=label))
        events = match(pool,sent,True)
        record = metrics(events,len(sent),15)
        signal.append(dict(rule=label,kept=len(sent),unsigned=len(alerts)-len(sent),**record))
        for lag,part in ledger.groupby('delay_min'):
            for side in [0,1,-1]:
                h = part if side==0 else part[part.side==side]
                costs.append(dict(rule=label,delay=lag,side=side,n=len(h),invalid=(~h.valid).sum(),
                    hits=h.correct.sum(),accuracy=h.correct.mean(),gross=h.bp0.mean(),
                    net=h.bp7.mean(),stress=h.bp15.mean()))
    return dict(summary=pd.DataFrame(groups),tests=pd.DataFrame(tests),paired=pd.concat(paired_rows),
                ledger=pd.concat(cash),costs=pd.DataFrame(costs),rematched=pd.DataFrame(signal),
                decisions=alerts.reset_index())


def main(dest):
    if not __debug__ or dest.exists():
        raise RuntimeError('Use assertions and a new destination')
    check()
    subprocess.run(['sha256sum','--quiet','-c','PREDICTIONS.sha256'],cwd=HERE,check=True)
    forecasts = pd.read_csv(HERE/'predictions/scores.csv.gz',float_precision='round_trip')
    prior = pd.read_csv(PD4/'results/signals.csv')
    output = {}
    for k,start,b in tapes():
        part = lambda t:t[(t.venue==k)&(t.start==start)]
        result = score(k,start,b,part(forecasts),part(prior))
        for name,frame in result.items():
            output.setdefault(name,[]).append(frame.assign(venue=k,start=start))
    dest.mkdir(parents=True)
    for name,parts in output.items():
        pd.concat(parts,ignore_index=True).to_csv(dest/(name+'.csv'),index=False)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('dest',type=Path)
    main(p.parse_args().dest)
