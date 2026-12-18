"""Rebuild partner clocks independently, check three actions and day-block intervals."""
from pathlib import Path
import argparse
from itertools import product
import subprocess
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
STEP = 300000


def read(name):
    return pd.read_csv(HERE/name,float_precision='round_trip')


def check(g,partner,local,summary,tests):
    assert g.day.is_unique
    partner = partner.set_index('t')
    local = local.set_index('t')
    for row in g.itertuples():
        t = row.decision_ms
        midnight = (t-1)//86400000*86400000
        end = t-2*STEP
        assert row.last_other_close==end+STEP
        prev = partner.loc[midnight-86400000:midnight-STEP]
        cur = partner.loc[midnight:end]
        assert len(prev)==288 and len(cur)==row.offset+1
        if min(prev.v.min(),cur.v.min())==0:
            state = 'missing'
        else:
            crossed = cur.h>prev.h.max() if row.breach==1 else cur.l<prev.l.min()
            state = 'pending' if not crossed.any() else ('same' if crossed.idxmax()==end else 'earlier')
        assert state==row.sequence
        chosen = {'pending':-row.breach,'earlier':row.breach}.get(state,row.baseline)
        assert row.pred==chosen
        assert row.entry==local.at[t+row.delay*60000,'o']
        assert row.exit==local.at[t+47*STEP,'c']
        assert row.clear==((t-1)//28800000==(t+14400000)//28800000)
    move = (g.exit/g.entry-1)*10000
    friction = (2+move/1e4)*7
    pay = lambda side: move*side*(1+1e-7)-friction
    cand,base = pay(g.pred),pay(g.baseline)
    allowed = g.sequence.isin(['earlier','pending'])
    best = np.maximum.reduce([pay(1),pay(-1),np.zeros(len(g))])
    optimum = np.where(allowed,best,base)
    assert (optimum+1e-9>=cand).all()
    np.testing.assert_allclose(g.bound,optimum,atol=1e-9,rtol=0)
    # Exhaustive grouped choices. Each combination picks a single action per cell.
    cells = pd.DataFrame({'follow':pay(g.breach),'fade':pay(-g.breach),'skip':0.}).groupby(
        [g.sequence,g.state]).sum().to_numpy()
    grouped = max(sum(x) for x in product(*cells))/len(g)
    np.testing.assert_allclose([base.mean(),cand.mean(),optimum.mean(),grouped],
        [summary.net_before,summary.net_after,summary.free_bound,summary.group_bound],atol=1e-9,rtol=0)
    if tests is not None:
        rng = np.random.default_rng(191202)
        starts = rng.integers(0,363,(10000,52))
        counts = np.zeros((10000,363),np.int16)
        for bar in range(363):
            np.add.at(counts,(np.arange(len(starts)),(starts[:,bar//7]+bar%7)%363),1)
        w = counts[:,g.day.to_numpy()-1]
        assert w.sum(1).min()>0 and len(tests)==2
        for row in tests.itertuples():
            d = cand if row.control=='flat' else cand-base
            x = (w*d.to_numpy()).sum(1)/w.sum(1)
            low,high = np.percentile(x,[5/16,100-5/16])
            np.testing.assert_allclose([d.mean(),low,high],[row.delta,row.lo,row.hi],atol=1e-9,rtol=0)
            assert row.enough==(allowed.sum()>=30) and row.passed==(row.enough and low>0)


def main(out):
    if not __debug__ or out.exists():
        raise RuntimeError('Enable assertions and supply a new output file')
    for name in ['INPUTS.sha256','SHA256SUMS']:
        subprocess.run(['sha256sum','--quiet','-c',name],cwd=HERE,check=True)
    old = read('../w11-expansion/inputs/earlier.csv.gz')
    tapes = {}
    for venue,file in [('bn','binance.bin'),('okx','okx.bin')]:
        data = np.fromfile(HERE/'../..'/file,dtype='<f8').reshape(105120,-1)
        tapes[venue] = pd.concat([old.loc[old.venue==venue,list('tohlcv')],
                                  pd.DataFrame(data[:,:6],columns=list('tohlcv'))])
        assert (np.diff(tapes[venue].t)==STEP).all()
    ledger = read('results/ledger.csv')
    tests = read('results/tests.csv')
    summary = read('results/summary.csv')
    assert len(ledger)==1174*3 and len(tests)==8 and len(summary)==24
    rows = []
    for r in summary.itertuples():
        v = r.venue
        g = ledger[(ledger.venue==v)&(ledger.start==r.start)&(ledger.delay==r.delay)]
        if r.period=='clear':
            g = g[g.clear]
        main_test = r.period=='clear' and r.delay==5
        subset = tests[(tests.venue==v)&(tests.start==r.start)] if main_test else None
        assert len(g)==r.n
        check(g,tapes['bn' if v=='okx' else 'okx'],tapes[v],r,subset)
        rows.append(dict(venue=v,start=r.start,delay=r.delay,period=r.period,
                         verified=len(g),paired_tests=2 if main_test else 0))
    pd.DataFrame(rows).to_csv(out,index=False)


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('out',type=Path)
    main(parser.parse_args().out)
