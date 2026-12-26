"""Independent RG08 review and an in-memory stress test. Never writes to a historical input."""
import csv
import json
import shutil
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryFile
from zipfile import ZipFile

import numpy as np
import pandas as pd

from spot.prints.audit import matched
from spot.prints.rebuild import series
from spot.verify_raw import M, START, END, TEST, integer, find_waves
from spot.verify_score import scalar, close

PATH = Path(__file__).resolve().parent
S = PATH.parent
ROOT = S.parent
DATA = PATH/'daily'
RESULT = PATH/'results'
NS = ['open', 'high', 'low', 'close', 'volume', 'taker_buy', 'count']


def parsed(f):
    for row in f:
        c = row.rstrip().split(b',')
        if c[0].isdigit():
            stamp = int(c[0])
            assert stamp % M == 0 and int(c[6]) == stamp+M-1
            yield stamp, [integer(c[j], k) for j,k in
                          [(1,100), (2,100), (3,100), (4,100), (5,1000), (9,1000), (8,1)]]


def read_monthly(cache):
    arr = np.full(((END-START)//M, 7), -1, np.int64)
    with (ROOT/'sources.csv').open() as f:
        for rec in csv.DictReader(f):
            if rec['tag'] != 'perp' or rec['month'] < '2023-12':
                continue
            path = cache/('perp-'+rec['month']+'.zip')
            assert sha256(path.read_bytes()).hexdigest() == rec['sha256']
            with ZipFile(path) as z, z.open(z.namelist()[0]) as infile:
                for ts, ohlc in parsed(infile):
                    i = (ts-START)//M
                    assert START <= ts < END and arr[i,0] < 0
                    arr[i] = ohlc
    assert (arr >= 0).all() and ((arr[:,4]>0) == (arr[:,6]>0)).all()
    return arr


def compress(x):
    """Per-second integers -> complete minutes, with gaps excluded from minimum and open."""
    b = x.reshape(-1,60,14)
    present = b[:,:,7] > 0
    assert present.any(1).all()
    i = np.arange(len(b))
    return np.c_[b[i, present.argmax(1),1], b[:,:,2].max(1),
                 np.where(present, b[:,:,3], 10**12).min(1), b[i, 59-present[:,::-1].argmax(1),4],
                 b[:,:,5:7].sum((1,2)), b[:,:,5].sum(1), b[:,:,7].sum(1)]


def decode(exe, stream, midnight, kind):
    # In this parser 'spot' denotes the two-ID aggregate record layout. UM uses millisecond time.
    agg = kind == 'aggTrades'
    mode = 'spot' if agg else 'perp'
    with TemporaryFile() as tmp:
        cmd = [str(exe.resolve()), mode, str(midnight), '1', '0', '86400']
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=tmp, stderr=subprocess.PIPE) as p:
            with p.stdin:
                shutil.copyfileobj(stream, p.stdin)
            err = p.stderr.read()
            assert p.wait() == 0, err
        tmp.seek(0)
        sec = np.fromfile(tmp, dtype='<i8').reshape(86400,14)
        if agg:
            assert (sec[:,5:7] % 100000 == 0).all()
            sec[:,5:7] //= 100000
    return compress(sec)


def review_day(exe, cache, month):
    meta = pd.read_csv(DATA/'days.csv').set_index(['day','kind'])
    differences = pd.read_csv(DATA/'delta.csv.gz')
    regenerated = pd.read_csv(DATA/'minute.csv.gz').set_index('ms')
    altered = month.copy()
    checks = 0
    raw_indices = []
    for rec in pd.read_csv(PATH/'sources.csv').itertuples():
        p = cache/rec.url.split('/')[-1]
        assert sha256(p.read_bytes()).hexdigest() == rec.sha256
        start = pd.Timestamp(rec.day,tz='UTC').value//1000000
        times = start+np.arange(1440)*M
        idx = (times-START)//M
        with ZipFile(p) as z, z.open(z.namelist()[0]) as stream:
            if rec.kind == '1m':
                pairs = list(parsed(stream))
                np.testing.assert_array_equal(times, [key for key,_ in pairs])
                est = np.array([row for _,row in pairs])
            else:
                est = decode(exe, stream, start, rec.kind)
        observed = meta.loc[rec.day,rec.kind]
        assert observed.records == est[:,6].sum()
        if rec.kind == 'trades':
            np.testing.assert_array_equal(est, regenerated.loc[times].to_numpy())
            altered[idx] = est
            raw_indices.extend(idx)
        k = 6 if rec.kind == 'aggTrades' else 7
        gap = est[:,:k] - month[idx,:k]
        change = np.any(gap != 0, axis=1)
        details = differences[(differences.day == rec.day) & (differences.kind == rec.kind)]
        np.testing.assert_array_equal(details.ms, times[change])
        np.testing.assert_array_equal(details[NS[:k]], gap[change])
        assert observed.mismatches == change.sum() and observed.ohlc == (gap[:,:4] != 0).any(1).sum()
        assert (observed.delta_qty,observed.delta_taker) == tuple(gap[:,4:6].sum(0))
        if k == 7:
            assert observed.delta_count == gap[:,6].sum()
        checks += len(details)
    assert len(raw_indices) == len(set(raw_indices)) == 14*1440 and checks == len(differences)
    return altered, checks, np.array(raw_indices)


def audit_windows(cache, raw, changed, reread):
    t, blocks = series(cache, S/'prints/readback.csv')
    obs = compress(blocks[:,:2160])
    k = (t-START)//M
    ix = (k[:,None]+np.arange(36)).ravel()
    np.testing.assert_array_equal(obs, raw[ix])
    np.testing.assert_array_equal(obs, changed[ix])
    for i, a in zip(k, blocks[:,2160:], strict=True):
        ref = raw[i+36]
        b = a[a[:,7]>0]
        if len(b):
            assert b[0,1] == ref[0] and b[:,2].max() <= ref[1] and b[:,3].min() >= ref[2]
            assert b[:,5].sum() <= ref[5] and b[:,6].sum() <= ref[4]-ref[5] and b[:,7].sum() <= ref[6]
    assert (raw[k+36] == changed[k+36]).all()
    assert pd.read_csv(RESULT/'exceptions.csv').empty
    changes = (raw != changed).any(1)
    pre = changes[k[:,None]+np.arange(-10,2)].any(1)
    dates = np.unique((START+np.flatnonzero(changes)*M)//(1440*M))
    status = pd.read_csv(RESULT/'exposure.csv.gz')
    for d, scope in status.groupby('lag'):
        np.testing.assert_array_equal(scope.t, t)
        np.testing.assert_array_equal(scope.day36, np.isin(t//(1440*M), dates) | np.isin((t+36*M)//(1440*M), dates))
        np.testing.assert_array_equal(scope.outlier, np.isin(t//(1440*M),dates) | np.isin((t+d*1000+30*M)//(1440*M),dates))
        assert not scope[['input','start','finish','path','endpoints']].to_numpy().any()
        np.testing.assert_array_equal(scope.complete_terminal, (d != 360) | np.isin(k+36, reread))
    return dict(full_inputs=int(len(ix)), short_tails=len(t), complete_tail_rechecks=int(np.isin(k+36,reread).sum()),
                previous_ten_or_two_inputs_on_changed_minutes=int(pre.sum()))


def instruments(d):
    alt = d in [150,330]
    file = S/('locked' if alt else 'quality/locked')/'decisions.csv'
    f = pd.read_csv(file)
    keys = ['G','X','X_keep'] if alt else ['G','A','B','G_on_B','A_on_B','B_on_B']
    gate = f['X_keep' if alt else 'B_keep'].eq(1).values
    for k in keys:
        yield k, f.t.to_numpy(), np.sign(f[k[0]].values), gate if '_' in k else np.ones(len(f),bool)


def bounds():
    impact = pd.read_csv(RESULT/'exposure.csv.gz')
    reports = pd.read_csv(RESULT/'sensitivity.csv')
    quotes = pd.read_csv(S/'prints/results/quote.csv.gz')
    count = 0
    for d in [150,330,180,360]:
        q = list(quotes[(quotes.lag == d) & (quotes.t >= TEST)].itertuples())
        flags = impact[(impact.lag == d)&(impact.t >= TEST)]
        for name, tick, s, take in instruments(d):
            assert flags.t.tolist() == list(tick) == [x.t for x in q]
            for kind, method in [('any',scalar), ('side',matched)]:
                obs = pd.DataFrame([method(z, v) for z,v in zip(s,q,strict=True)])
                g = obs.right.to_numpy(bool)
                rows = reports[(reports.model == name) & (reports.reference == kind) & (reports.lag == d)]
                for r in rows.itertuples():
                    side = {'long':1,'short':-1,'all':0}[r.side]
                    use = take & ((s==side) if side else True)
                    keep = use & ~flags[r.rule].values
                    a = sum(keep & g)
                    assert (r.n,r.right,r.retained,r.clean_right,r.affected) == (
                        sum(use),sum(use & g),sum(keep),a,sum(use & ~keep))
                    close([r.clean_rate,r.worst,r.best,r.net_clean],[
                        a/sum(keep),a/sum(use),(a+sum(use & ~keep))/sum(use),obs.net_bp[keep].mean()])
                    count += 1
    assert count == len(reports) == 432
    return count


def wave_stress(raw, altered):
    def data(bars):
        return np.column_stack([bars[:,:4], (bars[:,4] > 0).astype(int)])
    original = find_waves(data(raw))
    # Independent loop: stop at the first crossing, then apply a global cooldown after sorting.
    rows = []
    for i in range(0,len(altered)-30,5):
        e = altered[i,0]
        if (altered[i:i+31,4] == 0).any():
            continue
        for j in range(i,i+30):
            u = int(altered[j,1]*500 >= e*501)
            l = int(altered[j,2]*500 <= e*499)
            if u or l:
                if j>=i+5 and (u-l)*(altered[i+30,0]-e)*500 >= e:
                    rows.append((j,i,u-l))
                break
    keep, wait = [], -1
    for j,i,s in sorted(rows):
        if j >= wait:
            if START+j*M >= TEST:
                keep.append((START+i*M,s,START+j*M))
            wait = j+60
    other = pd.DataFrame(keep, columns=original.columns)
    changes = original.merge(other, how='outer', indicator=True).query("_merge!='both'").copy()
    changes['variant'] = np.where(changes._merge == 'left_only','archived_only','substituted_only')
    changes = changes.drop(columns=['_merge'])
    report = []
    for d in [150,330,180,360]:
        for name, t, s, take in instruments(d):
            clocks = t[take]+d*1000
            for label, w in [('archived',original),('substituted',other)]:
                for shift in [0,59]:
                    at = w.touch.values + shift*1000
                    j = np.searchsorted(clocks, at-5*M,side='right')-1
                    outcome = np.where((j>=0) & (clocks[j] >= at-30*M), s[take][j]*w.side.values, 0)
                    for side in [0,1,-1]:
                        x = outcome if side == 0 else outcome[w.side.values == side]
                        report.append(dict(variant=label, lag=d, model=name, shift=shift, market=side,
                                           waves=len(x), aligned=sum(x>0), opposite=sum(x<0), missed=sum(x==0)))
    report = pd.DataFrame(report)
    source = pd.read_csv(S/'quality/results/recall.csv')
    for r in report.query("variant=='archived' and lag in [180,360]").itertuples():
        k = ['all','long','short'][r.market]
        obs = source[(source.lag==r.lag)&(source.model==r.model)&(source['shift']==r.shift)&(source.market==k)]
        assert len(obs) == 1
        assert obs[['waves','aligned','opposite','miss']].values[0].tolist() == [r.waves,r.aligned,r.opposite,r.missed]
    return report, changes


def run(exe, daily, minute, seconds, out):
    if not __debug__:
        raise RuntimeError('checks must be enabled')
    for manifest in ['MISMATCH_DAILY', 'MISMATCH_EXPOSURE', 'MISMATCH_RESULTS']:
        for row in (S/(manifest+'.sha256')).read_text().splitlines():
            digest, p = row.split()
            assert sha256((S/p).read_bytes()).hexdigest() == digest
    raw = read_monthly(minute)
    changed, n, keys = review_day(exe,daily,raw)
    checks = audit_windows(seconds,raw,changed,keys)
    checks.update(sensitivity_rows=bounds(), daily_difference_rows=n, daily_bars=len(keys),
                  changes=int((raw != changed).any(1).sum()), monthly_bars=len(raw),
                  price_changes=int((raw[:,:4] != changed[:,:4]).any(1).sum()),
                  zero_to_live=int(((raw[:,4] == 0) & (changed[:,4] > 0)).sum()))
    report, changes = wave_stress(raw,changed)
    checks.update(wave_changes=len(changes), test_wave_count=int(report.waves.iloc[0]),
                  substituted_count=int(report.loc[report.variant=='substituted','waves'].iloc[0]))
    out.mkdir()
    report.to_csv(out/'recall.csv',index=False)
    changes.to_csv(out/'changed_waves.csv',index=False)
    (out/'checks.json').write_text(json.dumps(checks, indent=2, sort_keys=True)+'\n')
    print(checks)


if __name__ == '__main__':
    run(*map(Path,sys.argv[1:]))
