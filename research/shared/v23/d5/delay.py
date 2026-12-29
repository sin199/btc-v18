"""Stress test only. Shift both OKX prices by a minute; keep every original decision frozen."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import sys
from d5_model import HERE, d1, np, pd, STEP, HORIZONS
from comparisons import recent
import feeds

MINUTE = 60000
TARGET = HERE/'results/okx/minutes.csv.gz'


def require(ok,why):
    if not ok:
        raise ValueError(why)


def grid():
    bars = recent('okx').iloc[288:].reset_index(drop=True)
    return bars, int(bars.t.iat[0]-STEP), int(bars.t.iat[-1])


def collect(cache, destination, offline=False):
    # Adjacent responses must agree on a shared row (including trade volumes).
    _, start, end = grid()
    cache.mkdir(parents=True,exist_ok=True)
    rows, pages = {}, 0
    while end>start:
        count = min((end-start)//MINUTE,300)
        path = cache/f'{end}.json'
        if not path.exists() and not offline:
            data, _ = feeds._fetch('okx','market/history-candles',instId='BTC-USDT-SWAP',
                                   bar='1m',after=end,limit=count)
            with path.open('x') as f:
                json.dump(data,f,allow_nan=False,separators=(',',':'))
        data = json.loads(path.read_bytes())
        require(len(data)==count,'incomplete page')
        for j,row in enumerate(data):
            t = end-(j+1)*MINUTE
            require(len(row)==9 and row[8]=='1' and int(row[0])==t, 'misaligned or unconfirmed bar')
            require(t not in rows or rows[t]==row,'inconsistent one-minute page seam')
            rows[t] = row
        if t==start:
            break
        end = t+MINUTE
        pages += 1
        if pages%10==0:
            print(len(rows),'verified minute rows',flush=True)
    values = [[t,*map(float,row[1:5]),float(row[6])] for t,row in sorted(rows.items())]
    frame = pd.DataFrame(values,columns=['t','open','high','low','close','volume'])
    checked(frame)
    raw = frame.to_csv(index=False,lineterminator='\n').encode()
    with destination.open('xb') as f:
        f.write(gzip.compress(raw,mtime=0))
    print(len(rows),'minutes,',pages+1,'pages, sha256',hashlib.sha256(raw).hexdigest())


def checked(m):
    bars, start, end = grid()
    require(np.array_equal(m.t,np.arange(start,end,MINUTE)), 'minute clock gap')
    require(np.isfinite(m.to_numpy()).all() and (m.volume>0).all() and (m.low>0).all()
            and (m.low<=m[['open','close']].min(axis=1)).all()
            and (m.high>=m[['open','close']].max(axis=1)).all(),'invalid minute input')
    agg = np.column_stack((m.open[::5], m.high.to_numpy().reshape(-1,5).max(1),
                           m.low.to_numpy().reshape(-1,5).min(1), m.close[4::5],
                           m.volume.to_numpy().reshape(-1,5).sum(1)))
    good = np.isclose(agg,bars.iloc[:,1:].to_numpy(),atol=1e-6,rtol=1e-12).all(1)
    print('5m unmatched:',bars.t[~good].tolist()[:10], 'total', (~good).sum())
    return bars,m.open.to_numpy(),np.repeat(good,5)


def prices(period,path):
    if period=='archive':
        sys.path.insert(0,str(HERE.parent/'d4'))
        from fit_d4 import archive
        bars,_,opens,good,hashes = archive()
        expected = json.loads((HERE.parent/'d4/weights.json').read_bytes())['inputs']
        require(hashes==expected,'changed minute archive')
        return bars,opens,good
    raw = gzip.decompress(path.read_bytes())
    require(hashlib.sha256(raw).hexdigest()=='a2dc1a78e62fc7b12e54e886e33088d0dc3072e2e4d90d153815b62dbe62805a',
            'changed one-minute extension')
    return checked(pd.read_csv(io.BytesIO(raw),float_precision='round_trip'))


def summary(g, period, mask, name):
    part = g.loc[mask]
    a, b = part.d1==part.shifted, part.d5==part.shifted
    old_a, old_b = part.d1==part.actual, part.d5==part.actual
    return dict(period=period,h=int(g.h.iloc[0]),group=name,n=len(part),
                initial_d1=old_a.sum(),initial_d5=old_b.sum(),
                after_d1=a.sum(),after_d5=b.sum(),fixed=(b&~a).sum(),broken=(a&~b).sum(),
                initial_delta=(old_b.sum()-old_a.sum())/len(part),
                after_delta=(b.sum()-a.sum())/len(part),flat=(part.shifted==0).sum(),
                changed_label=(part.shifted!=part.actual).sum())


def compare(folder, minutes, output):
    rows = []
    for period in ('archive','recent'):
        bars,opened,ok = prices(period,minutes)
        frame = pd.read_csv(folder/(period+'.csv.gz'),float_precision='round_trip')
        for h in HORIZONS:
            g = frame[frame.h==h].reset_index(drop=True).copy()
            ix = np.searchsorted(bars.t.to_numpy(),g.t)
            require(np.array_equal(bars.t.to_numpy()[ix],g.t) and np.array_equal(
                bars.close.to_numpy()[ix],g.start) and np.array_equal(
                bars.close.to_numpy()[ix+h//5],g.end), 'frozen coordinates disagree')
            t = 5*(ix+1)+1
            end = t+h
            # Never extend an expiry beyond the end of its own rolling test segment.
            cutoff = g.groupby('fit_end').t.transform('max')+12*STEP
            within = (g.t+(h+1)*MINUTE<cutoff).to_numpy() & (end<len(opened))
            allowed = within.copy()
            allowed[within] &= ok[t[within]] & ok[end[within]]
            g['shifted'] = np.nan
            g.loc[allowed,'shifted'] = np.sign(opened[end[allowed]]-opened[t[allowed]])
            print(period,h,'boundary',sum(~within),'bad minute',sum(within&~allowed))
            for name,mask in (('all',allowed),('strong',allowed&g.strong),
                              ('agreement_strong',allowed&g.strong&(g.d1==g.d5))):
                row = summary(g,period,mask,name)
                if name=='all':
                    row.update(boundary=sum(~within),invalid=sum(within&~allowed))
                rows.append(row)
    pd.DataFrame(rows).to_csv(output,mode='x',index=False,float_format='%.9f')


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    c = p.add_subparsers(dest='mode',required=True)
    a = c.add_parser('collect')
    a.add_argument('cache',type=Path)
    a.add_argument('dest',type=Path)
    a.add_argument('--offline',action='store_true')
    a = c.add_parser('compare')
    a.add_argument('replay_folder',type=Path)
    a.add_argument('output',type=Path)
    a.add_argument('--minutes',type=Path,default=TARGET)
    opts = p.parse_args()
    if opts.mode=='collect':
        collect(opts.cache,opts.dest,opts.offline)
    else:
        compare(opts.replay_folder,opts.minutes,opts.output)
