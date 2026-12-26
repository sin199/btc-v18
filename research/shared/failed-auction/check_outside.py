"""Independent checks of the frozen X/I inputs from selected public print windows."""
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from check_inputs import M, ROOT, series, utc
DAY = 1440*M
START = utc('2021-11-01')


def source(folder):
    table = pd.read_csv(ROOT/'tick_sources.csv')
    assert len(table)==365 and table.day.is_unique
    np.testing.assert_array_equal(table.day, pd.date_range('2025-12-01','2026-11-30').strftime('%Y-%m-%d'))
    @lru_cache(maxsize=3)
    def load(day):
        date = str(pd.Timestamp(day*DAY,unit='ms').date())
        row = table.iloc[day-utc('2025-12-01')//DAY]
        assert row.day==date
        with np.load(folder/(date+'.npz'),allow_pickle=False) as src:
            tape = src['ticks']
            times=src['times']
        assert sha256(tape.tobytes()).hexdigest()==row.slice_sha256
        assert np.all(np.diff(tape[:,0])>0) and np.all(np.diff(tape[:,1])>=0)
        assert len(tape)==row.saved and len(times)==row.requested
        assert np.all(np.isin(tape[:,4], [-1,1]))
        return tape
    return load


def check_one(day, p, r):
    t=r.t
    k=(t-START)//M
    if (t-5*M)//DAY==(t-1)//DAY:
        tape = day((t-1)//DAY)
        a,b=np.searchsorted(tape[:,1],[t-5*M,t])
        ticks=tape[a:b]
    else:
        left,right=day(t//DAY-1),day(t//DAY)
        ticks=np.vstack((left[left[:,1]>=t-5*M],right[right[:,1]<t]))
    i=int(0)
    reason='valid'
    for j in range(k-5,k):
        end=START+(j+1)*M
        stop=np.searchsorted(ticks[:,1],end)
        z=ticks[i:stop]
        if not len(z):
            reason='empty'
            break
        high,low=z[:,2].max(),z[:,2].min()
        vv=z[:,3].sum()
        buys=(vv+(z[:,4]@z[:,3]))//2
        actual=[z[0,2],high,low,z[-1,2],vv,buys]
        expected=np.rint(p[j,[1,2,3,4,5,7]]*[100,100,100,100,1e6,1e6])
        if not np.array_equal(actual,expected):
            reason='bar_conflict'
            break
        if np.any(np.diff(ticks[max(0,i-1):stop,0])!=1):
            reason='sequence'
            break
        i=stop
    assert r.reason==reason
    if reason!='valid':
        assert not r.X_ok and not r.I_ok
        return
    assert i==len(ticks) and ticks[0,0]==r.first_id and ticks[-1,0]==r.last_id
    # Orient the signed price difference in the predicted reversal direction.
    flow=(ticks[:,2]-r.level_cents)*r.side
    early=ticks[:,1]<t-2*M
    tail=ticks[:,1]>=t-M
    out=flow<0
    hit=(ticks[:,4]==-r.side)&early&out
    q=ticks[:,3]
    long_qty=int(q[hit].sum())
    notional=int(np.sum(ticks[hit,2]*q[hit]))
    assert r.early_cash==notional and r.early_active==long_qty
    assert r.early_total==q[early].sum() and r.early_out==q[early&out].sum()
    assert r.last_total==q[tail].sum() and r.last_out==q[tail&out].sum()
    assert r.close_cents==ticks[-1,2]
    ok=r.early_out>=r.early_total/10 and r.last_out<r.last_total/2 and flow[-1]>0
    assert r.I_ok==int(ok)
    passed=(long_qty>r.early_out-long_qty and
            r.side*(long_qty*r.close_cents*2000-notional*2000)>=notional)
    assert r.X_ok==int(ok and passed)


def run(folder, raw):
    day=source(folder)
    p=series(raw,'perp')
    g=pd.read_csv(ROOT/'outside.csv')
    frozen=pd.read_csv(ROOT/'locked/decisions.csv.gz')
    ref=frozen[frozen.t>=utc('2025-12-01')]
    np.testing.assert_array_equal(g.t,ref.t)
    np.testing.assert_array_equal(g.level_cents,ref.level_cents)
    np.testing.assert_array_equal(g.side,-ref.s)
    last={'I':0,'X':0}
    for r in g.itertuples():
        check_one(day,p,r)
        for col in ['I','X']:
            if getattr(r,col+'_ok') and (r.t-last[col])//M>=60:
                last[col]=r.t
            assert getattr(r,col)==int(last[col]==r.t)
    return dict(rows=len(g),valid=int((g.reason=='valid').sum()),X=int(g.X.sum()),I=int(g.I.sum()),
                last_input_ms=int(g.t.max()-1))


if __name__=='__main__':
    assert __debug__
    result=run(Path(sys.argv[1]),Path(sys.argv[2]))
    with Path(sys.argv[3]).open('x') as out:
        print(json.dumps(result,sort_keys=True,indent=2),file=out)
    print(result)
