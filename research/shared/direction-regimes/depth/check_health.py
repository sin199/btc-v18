"""Independent archive decoder and vectorized rolling check of the one-sided hold diagnostic."""
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile
import csv
import gzip
import json
import sys
import math
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
MIDNIGHT = pd.Timestamp('2023-01-01', tz='UTC').value//1_000_000


def day(args):
    cache,rec = args
    q = np.full((2880,8),np.nan)
    bits = np.zeros(2880,dtype='uint8')
    if rec['status']!='ok':
        return q,bits
    src = cache/('BTCUSDT-bookDepth-'+rec['day']+'.zip')
    assert sha256(src.read_bytes()).hexdigest()==rec['sha256']
    groups = {}
    with ZipFile(src) as archive:
        data = archive.read(src.stem+'.csv').splitlines()
    for line in data[1:]:
        stamp,field,a,b = line.split(b',')
        level = float(field)
        if abs(level) not in (1,5):
            continue
        d = groups.setdefault(stamp,{})
        d[level] = None if level in d else (float(a),float(b))
    for stamp,depth in sorted(groups.items()):
        if len(depth)<4 or not all(depth.values()):
            continue
        if min(min(pair) for pair in depth.values())<=0 or not all(math.isfinite(x)
                                                    for pair in depth.values() for x in pair):
            continue
        h,m,s = map(int,stamp[11:].split(b':'))
        pos = 120*h+2*m+s//30
        sample = depth[-1]+depth[1]
        a = depth[-1][1]/depth[-1][0] >= depth[1][1]/depth[1][0]
        b = (depth[-1][0]>depth[-5][0]) or (depth[1][0]>depth[5][0])
        bits[pos] = (bits[pos]&8)+1+2*a+4*b
        q[pos,:4] = sample
        if not a and not b:
            bits[pos] |= 8
            q[pos,4:] = sample
    return q,bits


def rolling(a,n):
    total = np.r_[0,np.cumsum(a)]
    return total[n:]-total[:-n]


def scan(book,bits):
    for offset,flag in [(0,16),(4,64)]:
        a = book[:,offset:offset+4]
        complete = rolling(np.isfinite(a[:,0]),10)==10
        changes = a[1:]!=a[:-1]
        left = rolling(changes[:,0]|changes[:,1],9)
        right = rolling(changes[:,2]|changes[:,3],9)
        bits[9:] |= ((left==0)&(right>=4)&complete).astype('uint8')*flag
        bits[9:] |= ((right==0)&(left>=4)&complete).astype('uint8')*(2*flag)
    return bits


def main(cache, reported, output):
    with (ROOT/'sources.csv').open() as f:
        records = list(csv.DictReader(f))
    size = len(records)*2880
    values = np.empty((size,8))
    bits = np.empty(size,dtype='uint8')
    with ProcessPoolExecutor(2) as pool:
        for n,(v,b) in enumerate(pool.map(day,[(cache,r) for r in records],chunksize=8)):
            ix = slice(n*2880,n*2880+2880)
            values[ix] = v
            bits[ix] = b
            if n%300==299:
                print(n+1,'days',flush=True)
    data = scan(values,bits)
    assert data.tobytes()==gzip.decompress((reported/'flags.u8.gz').read_bytes())
    stats = pd.read_csv(reported/'days.csv')
    assert stats.day.tolist()==[r['day'] for r in records]
    def total(mask):
        return mask.reshape(-1,2880).sum(1)
    for k,code in [('present',1),('crossed',2),('invalid_size',4),('accepted',8),
                   ('bid',16),('ask',32),('kept_bid',64),('kept_ask',128)]:
        np.testing.assert_array_equal(stats[k],total((bits&code)!=0))
    bad = bits&6>0
    stuck = bits&48>0
    np.testing.assert_array_equal(stats.flagged_and_bad,total(bad&stuck))
    np.testing.assert_array_equal(stats.bad_only,total(bad&~stuck))
    np.testing.assert_array_equal(stats.flagged_pass,total(stuck&~bad))
    window = pd.read_csv(reported/'per_input.csv.gz')
    old = pd.read_csv(ROOT/'inputs/availability.csv.gz')
    np.testing.assert_array_equal(window[['t','eligible']],old[['t','usable']])
    last = ((window.t.values-MIDNIGHT)//30000)-5
    for label,tag in [('raw',48),('used',192),('structural',6)]:
        counts = rolling(bits&tag>0,60)
        for when,delay in [('today',0),('previous',2880)]:
            np.testing.assert_array_equal(window[when+'_'+label],counts[last-59-delay])
    current = pd.read_csv(ROOT/'locked/calls.csv.gz')
    sheet = current.merge(window,on='t',validate='one_to_one')
    cond = {'G_full':'G_act==1','G_fixed':'G_act==1 and eligible==1',
            'G_missing':'G_act==1 and eligible==0','D_own':'D_act==1','eligible':'eligible==1'}
    exposure = pd.read_csv(reported/'exposure.csv')
    for row in exposure.itertuples():
        subset = sheet.query(cond[row.clock])
        assert len(subset)==row.n
        this,prior = (subset[name+'_'+row.type].values>0 for name in ('today','previous'))
        assert this.sum()==row.today and prior.sum()==row.previous and (this|prior).sum()==row.either
    check = dict(slots=size,days=len(stats),windows=len(window),exposures=len(exposure),
                 decisions=len(sheet),confirmed=sha256(bits.tobytes()).hexdigest())
    print(check)
    with output.open('x') as f:
        print(json.dumps(check,indent=2,sort_keys=True),file=f)


if __name__=='__main__':
    assert __debug__
    main(*map(Path,sys.argv[1:]))
