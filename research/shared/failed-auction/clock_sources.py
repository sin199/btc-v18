"""FA06 source pass. Request only the four minutes around each precommitted S event."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

from individual import job
from market import ROOT, MIN, utc
from anchor import DAY, CUT


def schedule():
    subprocess.run(['sha256sum','--quiet','-c','RECEIVED-LOCK.sha256'],cwd=ROOT,check=True)
    calls=pd.read_csv(ROOT/'received.csv',usecols=['t'])
    assert len(calls)==1155 and (calls.t<CUT).sum()==798
    assert np.all(np.diff(calls.t)>=60*MIN)
    minutes=np.sort((calls.t.values[:,None]+np.array([0,1,30,31])*MIN).ravel())
    assert len(np.unique(minutes))==4*len(calls)
    table=pd.DataFrame(dict(day=minutes//DAY,minute=minutes))
    assert minutes[0]>=utc('2023-12-01') and minutes[-1]<utc('2026-12-01')
    return table


def acquire(cache,out,workers):
    table=schedule()
    assert table.equals(pd.read_csv(ROOT/'clock_minutes.csv'))
    todo={int(day):z.minute.to_numpy() for day,z in table.groupby('day') if day*DAY<CUT}
    assert len(todo)==487
    folder=cache/'clock_fills'
    folder.mkdir(parents=True,exist_ok=True)
    stats=[]
    bad=[]
    with ThreadPoolExecutor(workers) as pool:
        running={pool.submit(job,folder,cache/'individual',day,needs):day for day,needs in todo.items()}
        for i,fut in enumerate(as_completed(running),1):
            day=running[fut]
            try:
                stats.append(fut.result())
            except Exception as err:
                label=str(pd.Timestamp(day*DAY,unit='ms').date())
                print(label,type(err).__name__,str(err)[:120],flush=True)
                bad.append(label)
            if i%25==0 or i==len(todo):
                print('checked',len(stats),'of',i,'rows',sum(r['rows'] for r in stats),flush=True)
                if not stats or len(bad)>15:
                    for f in running:
                        f.cancel()
                    raise ValueError('Verify format and availability')
    if bad:
        raise ValueError(bad)
    old=pd.read_csv(ROOT/'fill_sources.csv')
    new=pd.DataFrame(stats)[old.columns].sort_values('day')
    assert new.requested.sum()==len(table[table.minute<CUT])
    assert new.sha256.nunique()==len(todo) and new.day.is_unique
    new.to_csv(out,mode='x',index=False)
    print(new[['rows','requested','saved']].sum())


if __name__=='__main__':
    assert __debug__
    if len(sys.argv)==2:
        schedule().to_csv(sys.argv[1],mode='x',index=False)
    else:
        acquire(Path(sys.argv[1]),Path(sys.argv[2]),int(sys.argv[3]))
