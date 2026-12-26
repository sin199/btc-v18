"""Stream the original text files in workers, independently resolve duplicates and check all slots."""
import csv
from concurrent.futures import ProcessPoolExecutor
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import sys
from zipfile import ZipFile
import numpy as np
import pandas as pd

DAY = 86_400_000
START = (date(2023,1,1)-date(1970,1,1)).days*DAY


def decode(args):
    cache, rec, daily = args
    blank = np.full((2880,5), np.nan, dtype='<f8')
    slots = {}
    day = rec['day']
    midnight = (date.fromisoformat(day)-date(1970,1,1)).days*DAY
    if rec['status']=='ok':
        filename = f'BTCUSDT-bookDepth-{day}.zip'
        assert Path(rec['url']).name==filename
        path = cache/filename
        assert hashlib.sha256(path.read_bytes()).hexdigest()==rec['sha256']
        assert path.with_suffix('.zip.CHECKSUM').read_text().split()[0]==rec['sha256']
        with ZipFile(path) as z:
            contents = z.read(filename[:-4]+'.csv').splitlines()
        assert contents[0].strip()==b'timestamp,percentage,depth,notional'
        assert len(contents)-1==int(daily['rows'])
        for raw in contents[1:]:
            stamp, level, quantity, money = raw.split(b',')
            d = slots.setdefault(stamp,{})
            pos = float(level)
            if abs(pos) in (1.,5.):
                d[pos] = None if pos in d else (float(quantity),float(money))
    assert len(slots)==int(daily['snapshots'])
    accepted = 0
    for stamp, q in slots.items():
        if len(q)!=4 or not all(q.values()):
            continue
        if not all(math.isfinite(x) and x>0 for item in q.values() for x in item):
            continue
        if q[-1][0]>q[-5][0] or q[1][0]>q[5][0] or q[-1][1]/q[-1][0]>=q[1][1]/q[1][0]:
            continue
        accepted += 1
        assert stamp[:10].decode()==day and len(stamp)==19
        hour,minute,sec = map(int,stamp[11:].split(b':'))
        time = (hour*60+minute)*60+sec
        now = midnight+time*1000
        j = time//30
        if np.isnan(blank[j,0]) or now>blank[j,0]:
            blank[j,:] = [now,q[-1][0],q[1][0],q[-5][0],q[5][0]]
    assert hashlib.sha256(blank.tobytes()).hexdigest()==daily['normalized'],day
    assert np.isfinite(blank[:,0]).sum()==int(daily['kept'])==accepted-int(daily['collisions'])
    assert len(slots)-accepted==int(daily['rejected'])
    return blank


def calculate(when, book, market_flow):
    pos = (when-START)//30000
    slots = np.lib.stride_tricks.sliding_window_view(book[:,0],60)[pos-64]
    filled = np.isfinite(slots)
    n = filled[:,-10:].sum(1)
    m = filled[:,:50].sum(1)
    why = np.full(len(when),'ready',dtype=object)
    why[m<40]='thin25'
    why[n<8]='thin5'
    why[~np.any(filled[:,-2:],axis=1)]='stale'
    k = pos[why=='ready']
    def window(low, high):
        cells = k[:,None]-np.arange(high,low,-1)
        bid,ask,wide_bid,wide_ask = book[cells,1:].transpose(2,0,1)
        a = np.nanmean(bid/(bid+ask)*2-1,axis=1)
        b = np.nanmean(wide_bid/(wide_bid+wide_ask)*2-1,axis=1)
        c = np.nanmean(np.log(bid+ask),axis=1)
        d = np.nanmean(np.log((bid+ask)/(wide_bid+wide_ask)),axis=1)
        return a,b,c,d
    i,j,c,ratio = window(4,14)
    pre_i,pre_j,pre_c,_ = window(14,64)
    values = np.full((len(when),8),np.nan)
    values[why=='ready'] = np.column_stack([i,j,i-pre_i,j-pre_j,c,c-pre_c,ratio,
                                            (c-pre_c)*market_flow[why=='ready']])
    return why,values


def main(cache, source, locked, derived, outfile):
    with source.open() as f, (locked/'quality.csv').open() as g:
        all_days = list(csv.DictReader(f))
        quality = list(csv.DictReader(g))
    assert len(quality)==len(all_days)==1430
    assert all(row['day']==index['day'] and (date.fromisoformat(row['day'])-date(2023,1,1)).days==i
               for i,(row,index) in enumerate(zip(all_days,quality)))
    book = np.empty((1430*2880,5))
    with ProcessPoolExecutor(3) as pool:
        args = [(cache,row,check) for row,check in zip(all_days,quality)]
        for j,x in enumerate(pool.map(decode,args,chunksize=4)):
            book[j*2880:(j+1)*2880] = x
            if j%300==299:
                print('verified',j+1,'days',flush=True)
    baseline = pd.read_csv(derived/'features.csv.gz',float_precision='round_trip')
    t0 = START+((date(2023,12,1)-date(2023,1,1)).days-301)*DAY
    baseline = baseline[baseline.t>=t0].reset_index(drop=True)
    t = baseline.t.values
    report = pd.read_csv(locked/'availability.csv.gz')
    prior,older = calculate(t-DAY,book,baseline.unet5.values)
    today,recent = calculate(t,book,baseline.unet5.values)
    assert np.array_equal(report.t,t)
    assert np.array_equal(report.previous,prior) and np.array_equal(report.current,today)
    usable = (today=='ready')&(prior=='ready')
    np.testing.assert_array_equal(usable,report.usable)
    dataset = pd.read_csv(derived/'depth.csv.gz',float_precision='round_trip')
    np.testing.assert_array_equal(dataset[baseline.columns].to_numpy(),baseline[usable].to_numpy())
    delta = dataset.iloc[:,-16:].values - np.hstack([recent,older])[usable]
    assert np.max(abs(delta)) < 1e-10
    stats = dict(days=len(all_days),raw_rows=sum(int(r['rows']) for r in quality),
             snapshots_confirmed=int(np.isfinite(book[:,0]).sum()),feature_rows=len(dataset),
             max_error=float(np.max(abs(delta))))
    print(stats)
    with outfile.open('x') as f:
        print(json.dumps(stats,indent=2,sort_keys=True),file=f)


if __name__=='__main__':
    assert __debug__
    main(*map(Path,sys.argv[1:]))
