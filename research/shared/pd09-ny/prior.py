"""Resolve PD-08B's outstanding runtime checks in clean outputs."""
from pathlib import Path
import sys,subprocess,tempfile
import numpy as np,pandas as pd
H=Path(__file__).resolve().parent
P=H.parent/'pd08-timing'
sys.path.insert(0,str(P))
import ew01 as ew


def main(output):
    if output.exists() or not __debug__: raise ValueError('New output and assertions required')
    def run(*args):
        return subprocess.check_output(args,cwd=P)
    for name in ['INPUTS','FROZEN','RESULTS','CHECKS','ARCHIVE']:
        run('sha256sum','--quiet','-c',name+'.sha256')
    with tempfile.TemporaryDirectory() as home:
        d=Path(home)
        run('node','replay.cjs',d/'js')
        assert (d/'js/summary.csv').read_bytes()==(P/'history-js/summary.csv').read_bytes()
        run('node','verify-history.cjs')
        for script,name in [('weekday','weekday'),('cost-check','costs')]:
            assert run('node',script+'.cjs')==(P/('history-js/'+name+'.csv')).read_bytes()
        run(sys.executable,'-B','history.py',d/'py')
        py=pd.read_csv(d/'py/days.csv')
        js=pd.read_csv(d/'js/daily.csv')
    eq=np.testing.assert_array_equal
    for name,key in [('valid','valid'),('decision_ms','decision'),('paired_day','common'),('side','signal'),
                     ('target','y15'),('event','event15')]:
        eq(py[name].to_numpy(),js[key].to_numpy())
    for key in [col for col in js if col.startswith(('right','raw','net','stress'))]:
        np.testing.assert_allclose(py[key],js[key],atol=1e-8,equal_nan=True)
    raw=pd.read_csv(P/'archive/ny.csv.gz',float_precision='round_trip')
    bars={int(x.t):dict(o=x.o,h=x.h,l=x.l,c=x.c,v=x.v) for x in raw.itertuples()}
    policy=ew.Policy()
    checks=[]
    for year,block in py.groupby('year'):
        processed=0
        for row in block[block.valid].itertuples():
            now=int(row.decision_ms)
            t=now-ew.F
            # First possible endpoint t+2, W09 warm-up t-22.
            view={k:bars[k] for k in range(t-24*ew.F,t+13*ew.F,ew.F) if k in bars}
            p=ew.path(view,'bn',t)
            assert ew.classify(p,now+15000,policy)==row.state
            pool,_=ew.event_pool(view,'bn',t-10*ew.F,t+13*ew.F,{})
            event=next((e['side'] for e in pool if ew.edge(e,t,now+15000,view,policy)=='confirmed'),0)
            assert event==row.event
            processed+=1
        checks.append(dict(year=year,python_node=len(block),ew_valid=processed,incomplete=len(block)-processed,status='PASS'))
    pd.DataFrame(checks).to_csv(output,index=False)


if __name__=='__main__':
    main(Path(sys.argv[1]))
