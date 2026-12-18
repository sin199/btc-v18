"""PD-02. Partner decisions consume only a delayed OHLCV prefix."""
from pathlib import Path
import argparse
import sys
import subprocess
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
PD1 = HERE.parent/'pd01-response'
sys.path.insert(0,str(PD1))
from response import DAY, YEAR, BAR, tapes


def order(prev,prefix,side):
    assert len(prev)==DAY and 0<len(prefix)<DAY and side in (-1,1)
    if (prev[:,5]<=0).any() or (prefix[:,5]<=0).any():
        return 'missing',None
    cross = prefix[:,2]>prev[:,2].max() if side==1 else prefix[:,3]<prev[:,3].min()
    loc = np.flatnonzero(cross)
    if not len(loc):
        return 'pending',None
    return ('same' if loc[0]==len(prefix)-1 else 'earlier'),int(loc[0])


def states():
    for root in [HERE,PD1]:
        subprocess.run(['sha256sum','--quiet','-c','INPUTS.sha256'],cwd=root,check=True)
    subprocess.run(['sha256sum','--quiet','-c','SHA256SUMS'],cwd=PD1,check=True)
    market = {(venue,start):b for venue,start,b in tapes()}
    days = pd.read_csv(PD1/'results/days.csv').dropna(subset=['signal'])
    for r in days.itertuples():
        base = r.day*DAY
        j = base+int(r.offset)
        other = market['okx' if r.venue=='bn' else 'bn',r.start]
        assert j+1==r.i and other[j,0]+2*BAR==r.decision_ms
        state,offset = order(other[base-DAY:base],other[base:j+1],r.breach)
        pred = {'earlier':r.breach,'pending':-r.breach}.get(state,r.signal)
        yield dict(venue=r.venue,start=r.start,day=r.day,utc_day=r.utc_day,
                   decision_ms=int(r.decision_ms),last_other_close=int(other[j,0]+BAR),
                   state=r.state,offset=int(r.offset),partner_offset=offset,sequence=state,
                   clear=bool(r.clear),breach=int(r.breach),baseline=int(r.signal),pred=int(pred))


def accounting(calls):
    book = pd.read_csv(PD1/'results/ledger.csv',float_precision='round_trip')
    key = ['venue','start','day']
    assert book.valid.all() and not book.duplicated(key+['delay','policy']).any()
    follow = book[book.policy=='follow'][key+['delay','entry','exit','bp0','bp7']]
    fade = book[book.policy=='fade'][key+['delay','bp0','bp7']]
    g = calls.merge(follow.merge(fade,on=key+['delay'],suffixes=('_f','_r'),validate='1:1'),
                    on=key,validate='1:m')
    assert len(g)==3*len(calls)
    g['ranked'] = g.sequence.isin(['earlier','pending'])
    g['changed'] = g.pred!=g.baseline
    for k in ['baseline','pred']:
        g[k+'_right'] = (g.exit-g.entry)*g[k]>0
        for fee in [0,7]:
            g[k+str(fee)] = np.where(g[k]==g.breach,g['bp%d_f'%fee],g['bp%d_r'%fee])
    g['bound'] = np.where(g.ranked,np.maximum(0,g[['bp7_f','bp7_r']].max(axis=1)),g.baseline7)
    return g


def describe(g):
    groups = g.groupby(['sequence','state'])[['bp7_f','bp7_r']].sum()
    return dict(n=len(g),ranked=g.ranked.sum(),changed=g.changed.sum(),
                fixed=(g.pred_right&~g.baseline_right).sum(),spoiled=(~g.pred_right&g.baseline_right).sum(),
                ties=(g.changed&(g.entry==g.exit)).sum(),
                acc_before=g.baseline_right.mean(),acc_after=g.pred_right.mean(),
                gross_before=g.baseline0.mean(),gross_after=g.pred0.mean(),
                net_before=g.baseline7.mean(),net_after=g.pred7.mean(),free_bound=g.bound.mean(),
                group_bound=groups.max(axis=1).clip(lower=0).sum()/len(g))


def paired(g):
    n = YEAR-2
    idx = np.random.default_rng(191202).integers(0,n,(10000,(n+6)//7))
    ix = ((idx[:,:,None]+np.arange(7))%n).reshape(10000,-1)[:,:n]
    table = g.set_index('day').reindex(range(1,n+1))
    counts = table.pred7.notna().to_numpy()[ix].sum(1)
    for label,d in [('flat',table.pred7),('baseline',table.pred7-table.baseline7)]:
        total = d.fillna(0).to_numpy()[ix].sum(1)
        sims = total[counts>0]/counts[counts>0]
        a = .05/16
        lo,hi = np.quantile(sims,[a,1-a])
        yield dict(control=label,delta=d.mean(),lo=lo,hi=hi,valid=len(sims),
                   enough=g.ranked.sum()>=30,passed=g.ranked.sum()>=30 and lo>0 and len(sims)>=9900)


def main(out):
    if not __debug__ or out.exists():
        raise RuntimeError('Use assertions and a fresh destination')
    calls = pd.DataFrame(states())
    print(pd.crosstab([calls.venue,calls.start,calls.clear],calls.sequence),flush=True)
    book = accounting(calls)
    summaries,tests,parts = [],[],[]
    for (venue,start),all_rows in book.groupby(['venue','start']):
        meta = dict(venue=venue,start=start)
        for delay,rows in all_rows.groupby('delay'):
            for label,g in [('all',rows),('clear',rows[rows.clear])]:
                summaries.append(dict(**meta,delay=delay,period=label,**describe(g)))
                if delay==5 and label=='clear':
                    tests.extend(dict(**meta,**r) for r in paired(g))
                    for (seq,state),x in g.groupby(['sequence','state']):
                        parts.append(dict(**meta,sequence=seq,state=state,**describe(x)))
    out.mkdir(parents=True)
    for name,df in [('calls',calls),('ledger',book),('summary',pd.DataFrame(summaries)),
                    ('tests',pd.DataFrame(tests)),('groups',pd.DataFrame(parts))]:
        df.to_csv(out/(name+'.csv'),index=False)


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('out',type=Path)
    main(parser.parse_args().out)
