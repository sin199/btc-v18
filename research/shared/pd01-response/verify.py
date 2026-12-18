"""Rebuild PD-01 clocks with UTC joins, vectorized thresholds and independent payoff algebra."""
from pathlib import Path
import argparse
import subprocess
import pandas as pd
import numpy as np
from response import decide

ROOT = Path(__file__).resolve().parent
STEP = 300000


def test_edges():
    prev = np.tile([0.,95,100,90,95,1],(288,1))
    same = prev.copy()
    assert decide(prev,same)['state']=='quiet'
    same[-1,2] = 101
    assert decide(prev,same)['state']=='late'
    same[3,2] = 101
    assert decide(prev,same[:4])['state']=='waiting'
    assert decide(prev,same)['signal']==-1
    same[4,4] = 100
    assert decide(prev,same)['state']=='equal'
    same[4,2] = same[4,4] = 102
    assert decide(prev,same)['signal']==1
    same[4,3] = 88
    assert decide(prev,same)['state']=='opposite'
    same[3,3] = 88
    assert decide(prev,same)['state']=='both'
    same[3,2] = 100
    same[4,2:5] = [99,88,89]
    assert decide(prev,same)['signal']==-1
    same[4,4] = 95
    assert decide(prev,same)['signal']==1
    same[4,5] = 0
    assert decide(prev,same)['state']=='bad_prefix'
    assert decide(prev,prev[:1])['state']=='quiet'


def decisions(b):
    hi = b[:,2].reshape(-1,288)
    lo = b[:,3].reshape(-1,288)
    for d in range(1,364):
        h,l = hi[d-1].max(),lo[d-1].min()
        pos = np.flatnonzero((hi[d]>h)|(lo[d]<l))
        if not len(pos) or pos[0]>=287:
            continue
        j = 288*d+pos[0]
        if np.min(b[(d-1)*288:j+2,5])<=0:
            continue
        u,v = max(b[j:j+2,2])>h,min(b[j:j+2,3])<l
        c = b[j+1,4]
        if u==v or c in (h,l):
            continue
        held = not l<c<h
        breach = 1 if u else -1
        yield d,int(b[j+2,0]),breach,breach if held else -breach


def verify(b,calls,paper,stats):
    keys = list(decisions(b))
    a = calls.dropna(subset=['signal'])
    np.testing.assert_array_equal(keys,a[['day','decision_ms','breach','signal']])
    assert not paper.duplicated(['day','policy','delay']).any()
    assert len(paper)==len(keys)*12 and paper.valid.all()
    ix = pd.DataFrame(keys,columns=['day','clock','br','pred']).set_index('day')
    g = paper.join(ix,on='day',validate='many_to_one')
    assert (g.state==np.where(g.br==g.pred,'held','returned')).all()
    assert (g.side==np.select([g.policy=='response',g.policy=='fade'],[g.pred,-g.br],default=g.br)).all()
    assert (g.entry_ms==g.clock+g.delay*60000-(g.policy=='first').astype(int)*STEP).all()
    assert (g.expiry_ms==g.clock+14400000).all()
    clear = (g.clock-1)//28800000==g.expiry_ms//28800000
    assert (clear==g.clear).all()
    tape = pd.DataFrame(b,index=b[:,0].astype('int64'))
    entry = tape.loc[g.entry_ms,1].to_numpy()
    exit_ = tape.loc[g.expiry_ms-STEP,4].to_numpy()
    np.testing.assert_array_equal(entry,g.entry)
    np.testing.assert_array_equal(exit_,g.exit)
    ratio = exit_/entry
    assert (g.correct==(g.side*(ratio-1)>0)).all()
    for f,s in [(0,0),(5,2),(10,5)]:
        val = (ratio-1)*g.side*1e4*(1+f*s*1e-8)-(ratio+1)*(f+s)
        np.testing.assert_allclose(val,g['bp'+str(f+s)],atol=1e-10,rtol=0)
    core = g[clear&(g.delay==5)].pivot(index='day',columns='policy',values='bp7')
    # Use day-frequency matrices, including zero-alert days.
    rng = np.random.default_rng(191201)
    idx = rng.integers(0,363,(10000,52))
    freq = np.zeros((10000,363),dtype=np.int16)
    for j in range(363):
        np.add.at(freq,(np.arange(len(idx)),(idx[:,j//7]+j%7)%363),1)
    weights = freq[:,core.index.to_numpy()-1]
    counts = weights.sum(axis=1)
    assert counts.min()>0
    for row in stats.itertuples():
        diff = core.response-(0 if row.control=='flat' else core[row.control])
        boot = (weights*diff.to_numpy()).sum(axis=1)/counts
        bounds = np.percentile(boot,[5/24,100-5/24])
        np.testing.assert_allclose([diff.mean(),*bounds],[row.delta,row.lo,row.hi],rtol=0,atol=1e-9)
        assert row.n==len(core) and row.valid==len(boot) and row.passed==(len(core)>=60 and bounds[0]>0)
    return dict(days=len(calls),calls=len(keys),legs=len(g),tested=len(core),comparisons=len(stats))


def main(out):
    if not __debug__ or out.exists():
        raise RuntimeError('Use assertions and a new file')
    test_edges()
    for manifest in ['INPUTS.sha256','SHA256SUMS']:
        subprocess.run(['sha256sum','--quiet','-c',manifest],check=True,cwd=ROOT)
    def read(path):
        return pd.read_csv(ROOT/path,float_precision='round_trip')
    old = read('../w11-expansion/inputs/earlier.csv.gz')
    days,ledger,tests = [read('results/'+n+'.csv') for n in ('days','ledger','tests')]
    rows = []
    for (venue,start),calls in days.groupby(['venue','start']):
        if start=='2024-12-16':
            b = old.loc[old.venue==venue,['t','o','h','l','c','v']].to_numpy()
        else:
            name = 'binance' if venue=='bn' else 'okx'
            b = np.fromfile(ROOT/f'../../{name}.bin',dtype='<f8').reshape(105120,-1)
        sub = lambda x:x[(x.venue==venue)&(x.start==start)]
        rows.append(dict(venue=venue,start=start,**verify(b,calls,sub(ledger),sub(tests))))
    assert len(rows)==4
    pd.DataFrame(rows).to_csv(out,index=False)


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('out',type=Path)
    main(parser.parse_args().out)
