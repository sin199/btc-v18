"""Causal single-side freeze check on raw and structurally screened half-minute snapshots."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import csv
import gzip
from hashlib import sha256
from pathlib import Path
import sys
from zipfile import ZipFile
import numpy as np
import pandas as pd
from inputs import PRIMARY, DAY, MIN, PACK
from depth.parse import EPOCH, K
from market import ROOT, utc

HERE = ROOT/'depth'
# Raw candidate, crossed averages, non-nested depth, eligible candidate,
# raw bid or ask warning, screened bid or ask warning.
RAW, CROSS, SHAPE, VALID, BID, ASK, USED_BID, USED_ASK = [1<<j for j in range(8)]


class SideWatch:
    """Feed completed 30s cells in order. The return is 0, 1 (bid stale) or 2 (ask stale)."""
    def __init__(self):
        self.previous = None
        self.changes = deque(maxlen=9)
        self.last = None

    def update(self, slot, current):
        # current = (bid quantity, bid notional, ask quantity, ask notional) or None.
        if self.last is not None and slot<=self.last:
            raise ValueError('out of order or duplicated clock cell')
        if self.previous is None or slot!=self.last+1 or current is None:
            self.changes.clear()
        else:
            self.changes.append(int(current[:2]!=self.previous[:2])+2*int(current[2:]!=self.previous[2:]))
        self.previous,self.last = current,slot
        if len(self.changes)<9:
            return 0
        n0 = self.changes.count(0)
        if n0>5:
            return 0
        if self.changes.count(2)==9-n0:
            return 1
        if self.changes.count(1)==9-n0:
            return 2
        return 0


def snapshot(cache,record,meta):
    flags = np.zeros(2880,dtype=np.uint8)
    day = record['day']
    empty = np.full((2880,4),np.nan)
    if record['status']!='ok':
        return flags,empty,empty.copy()
    path = cache/Path(record['url']).name
    assert sha256(path.read_bytes()).hexdigest()==record['sha256']
    with ZipFile(path) as z, z.open(path.stem+'.csv') as f:
        data = pd.read_csv(f,float_precision='round_trip')
    selected = data[data.percentage.isin([-1,1,-5,5])]
    ix = pd.MultiIndex.from_frame(selected[['timestamp','percentage']])
    unique = ~ix.duplicated(keep=False)
    pivot = selected[unique].set_index(['timestamp','percentage']).unstack()
    q = pivot.depth.reindex(columns=[-1,1,-5,5]).values
    v = pivot.notional.reindex(columns=[-1,1,-5,5]).values
    t = pd.to_datetime(pivot.index,utc=True).asi8//1_000_000
    cell = (t-utc(day))//K
    complete = (np.isfinite(q)&np.isfinite(v)&(q>0)&(v>0)).all(1)
    crossed = v[:,0]*q[:,1]>=v[:,1]*q[:,0]
    bad_shape = (q[:,2:]<q[:,:2]).any(1)
    def last(mask):
        pos = np.flatnonzero(mask)
        return pos[np.r_[np.diff(cell[pos])>0,True]] if len(pos) else pos
    r = last(complete)
    m = last(complete&~crossed&~bad_shape)
    flags[cell[r]] = RAW+CROSS*crossed[r]+SHAPE*bad_shape[r]
    flags[cell[m]] |= VALID
    verify = np.full((2880,5),np.nan,dtype='<f8')
    verify[cell[m]] = np.column_stack([t[m],q[m]])
    assert sha256(verify.tobytes()).hexdigest()==meta['normalized'], day
    def packed(indices):
        book = empty.copy()
        book[cell[indices]] = np.column_stack([q[indices,0],v[indices,0],q[indices,1],v[indices,1]])
        return book
    return flags,packed(r),packed(m)


def flag_all(cache, out):
    with (HERE/'sources.csv').open() as f, (HERE/'inputs/quality.csv').open() as g:
        files = list(zip(csv.DictReader(f),csv.DictReader(g)))
    assert len(files)==1430
    watches = [SideWatch(),SideWatch()]
    records,days = [],[]
    with ThreadPoolExecutor(2) as pool:
        for j,(base,raw,used) in enumerate(pool.map(lambda pair:snapshot(cache,*pair), files)):
            for w,(book,required) in enumerate(((raw,RAW),(used,VALID))):
                cells = np.flatnonzero(base&required)
                evidence = [watches[w].update(j*2880+int(i),tuple(row))
                            for i,row in zip(cells,book[cells].tolist())]
                base[cells] |= np.asarray(evidence,dtype=np.uint8)<<(4+2*w)
            records.append(base)
            flagged = (base&(BID|ASK))>0
            wrong = (base&(CROSS|SHAPE))>0
            count = lambda bits:int(np.count_nonzero(base&bits))
            days.append(dict(day=files[j][0]['day'],present=count(RAW),crossed=count(CROSS),
                       invalid_size=count(SHAPE),accepted=count(VALID),bid=count(BID),ask=count(ASK),
                       flagged_and_bad=int((flagged&wrong).sum()),bad_only=int((~flagged&wrong).sum()),
                       flagged_pass=int((flagged&~wrong).sum()),kept_bid=count(USED_BID),
                       kept_ask=count(USED_ASK)))
            if (j+1)%300==0:
                print('audited',j+1,flush=True)
    daily = pd.DataFrame(days)
    daily.to_csv(out/'days.csv',index=False)
    print(daily.sum(numeric_only=True).to_dict(),flush=True)
    stream = np.concatenate(records)
    (out/'flags.u8.gz').write_bytes(gzip.compress(stream.tobytes(),mtime=0))
    return stream


def windows(flags, t):
    end = (t-2*MIN-EPOCH)//K
    ix = end[:,None]+np.arange(-60,0)
    assert ix.min()>=0 and ix.max()<len(flags)
    values = flags[ix]
    counts = {}
    for name,flag in [('raw',BID|ASK),('structural',CROSS|SHAPE),('used',USED_BID|USED_ASK)]:
        counts[name] = np.count_nonzero(values&flag,axis=1)
    return counts


def impact(flags,out):
    c = pd.read_csv(HERE/'locked/calls.csv.gz')
    a = pd.read_csv(HERE/'inputs/availability.csv.gz')
    current = windows(flags,a.t.values)
    prior = windows(flags,a.t.values-DAY)
    report = pd.DataFrame(dict(t=a.t,eligible=a.usable,
                  **{'today_'+k:v for k,v in current.items()},**{'previous_'+k:v for k,v in prior.items()}))
    report.to_csv(out/'per_input.csv.gz',index=False,compression=PACK)
    test = report[report.t>=PRIMARY].reset_index(drop=True)
    np.testing.assert_array_equal(test.t,c.t)
    np.testing.assert_array_equal(test.eligible,c.available)
    rows = []
    for name,base in [('G_full',c.G_act==1),('G_missing',(c.G_act==1)&(c.available==0)),
                      ('G_fixed',(c.G_act==1)&(c.available==1)),('D_own',c.D_act==1),
                      ('eligible',c.available==1)]:
        for metric in ('raw','structural','used'):
            today = test['today_'+metric]>0
            yesterday = test['previous_'+metric]>0
            rows.append(dict(clock=name,type=metric,n=int(base.sum()),today=int((base&today).sum()),
                        previous=int((base&yesterday).sum()),either=int((base&(today|yesterday)).sum())))
    table = pd.DataFrame(rows)
    table.to_csv(out/'exposure.csv',index=False)
    print(table.to_string(index=False))


if __name__=='__main__':
    assert __debug__
    cache,output = map(Path,sys.argv[1:])
    output.mkdir(exist_ok=False)
    impact(flag_all(cache,output),output)
