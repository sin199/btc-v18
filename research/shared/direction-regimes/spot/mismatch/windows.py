"""Associate independent feed mismatches with fixed features, path, prices and wave labels."""
from pathlib import Path
import sys

import pandas as pd
import numpy as np

from spot.source import require, TEST, GAP, DAY, STEP
from spot.quality.reconcile import minute
from spot.mismatch.minutes import LOC, ROOT, FIELDS, references, pairs
from spot.prints.collect import windows
from spot.prints.quote import LAGS
from spot.judgment import marks, read_pinned, WAVES
from spot.prints.effects import side_terms

H = LOC.parent
PACK = {'method':'gzip', 'mtime':0, 'compresslevel':8}


def tail_violations(last, ref):
    """Necessary but not sufficient checks when only seconds 0..9 were collected."""
    if last[-1] == 0:
        return np.zeros(7, dtype=bool)
    bad = np.array([last[0] != ref[0], last[1] > ref[1], last[2] < ref[2],
                    not ref[2] <= last[3] <= ref[1], last[4] > ref[4] or last[4]-last[5] > ref[4]-ref[5],
                    last[5] > ref[5], last[6] > ref[6]])
    if last[6] == ref[6]:
        bad |= last != ref
    return bad


def seconds_evidence(cache, monthly, daily):
    alarms, seconds = windows(cache, H/'prints/rollup.csv', 'perp', 2170)
    t = np.array(alarms)
    stamps = t[:,None] + np.arange(37)*STEP
    expected = references(monthly, stamps.ravel()).to_numpy().reshape(len(t), 37, 7)
    raw = np.array([[minute(b[j:j+60]) for j in range(0,2170,60)] for b in seconds])
    flags = raw != expected
    for i in range(len(t)):
        flags[i, -1] = tail_violations(raw[i, -1], expected[i, -1])
    daily_bars = pd.read_csv(daily/'minute.csv.gz').set_index('ms')
    known = np.isin(stamps, daily_bars.index)
    matched = known.copy()
    matched[:, -1] = False
    require(np.array_equal(raw[matched], daily_bars.loc[stamps[matched]].values), 'full-day readback')
    # On the 14 complete days, include any mismatch found after the first 10 seconds too.
    final = known[:, -1]
    full_tail = daily_bars.loc[stamps[final,-1]].values
    require(not any(tail_violations(a,b).any() for a,b in zip(raw[final,-1], full_tail)), 'tail readback')
    flags[final,-1] |= full_tail != expected[final,-1]
    raw[final,-1] = full_tail
    diffs = []
    for i, j in np.argwhere(flags.any(2)):
        row = dict(t=t[i], offset=j, ms=stamps[i,j], seconds=10 if j == 36 and not final[i] else 60,
                   differences='|'.join(np.array(FIELDS)[flags[i,j]]))
        diffs.append({**row, **dict(zip(FIELDS, raw[i,j]-expected[i,j]))})
    diff = pd.DataFrame(diffs, columns=['t','offset','ms','seconds','differences',*FIELDS])
    bad_dates = [pd.Timestamp(k, tz='UTC').value//1000000//DAY for k, _ in pairs()]
    flagged = np.isin(stamps//DAY, bad_dates)
    faults = flags.any(2)
    lines = []
    for d in LAGS:
        entry, end = d//60, (d+1800)//60
        row = pd.DataFrame(dict(t=t, lag=d, split=np.select([t<GAP,t<TEST], ['train','gap'], 'test'),
                    input=faults[:,:2].any(1), start=faults[:,entry], finish=faults[:,end],
                    endpoints=faults[:,entry] | faults[:,end],
                    path=faults[:,:end+1].any(1), outlier=flagged[:,:end+1].any(1),
                    day36=flagged.any(1), complete_terminal=(end != 36) | final))
        lines.append(row)
    status = pd.concat(lines, ignore_index=True)
    counters = dict(full_minutes=36*len(t), first_ten_seconds=len(t), fully_recovered=int(final.sum()),
                    double_checked=int(matched.sum()), mismatched_full=int(faults[:,:36].sum()),
                    flagged_last=int(faults[:,36].sum()), affected_clocks=int(faults.any(1).sum()))
    return status, diff, pd.DataFrame([counters])


def wave_exposure(daily, detail):
    raw = pd.read_csv(daily/'delta.csv.gz')
    changed = np.unique(np.r_[raw.loc[raw.kind == 'trades', 'ms'].values, detail.ms.values.astype('int64')])
    dates = np.unique(changed//DAY)
    outliers = [pd.Timestamp(k, tz='UTC').value//1000000//DAY for k, _ in pairs()]
    waves = read_pinned(ROOT/'observed/primary_waves.csv.gz', WAVES)
    w = waves.loc[waves.touch >= TEST]
    # Conservative: use all 31 minutes, including the minute of the terminal open.
    index = w.anchor.values[:,None] + np.arange(31)*STEP
    rev = np.isin(index, changed).any(1)
    price = raw[(raw.kind == 'trades') & raw[FIELDS[:4]].ne(0).any(axis=1)]
    p2 = detail[detail.differences.str.contains('open|high|low|close', na=False)]
    bad_px = np.unique(np.r_[price.ms.values, p2.ms.values.astype('int64')])
    affected = np.isin(index, bad_px).any(1)
    z = np.isin(index//DAY, outliers).any(1)
    any_day = np.isin(index//DAY, dates).any(1)
    result = w.assign(any_delta=rev, price_delta=affected, outlier=z, day_with_delta=any_day)
    return result[result.any_delta | result.outlier | result.day_with_delta]


def sensitivity(status):
    base = pd.read_csv(H/'locked/decisions.csv')
    audit = pd.read_csv(H/'quality/locked/decisions.csv')
    require(base.t.equals(audit.t) and base.G.equals(audit.G), 'immutable reference')
    quotes = pd.read_csv(H/'prints/results/quote.csv.gz', float_precision='round_trip')
    rows = []
    for d in (150,330,180,360):
        q = quotes[(quotes.t >= TEST) & (quotes.lag == d)].reset_index(drop=True)
        st = status[(status.lag == d) & (status.split == 'test')].reset_index(drop=True)
        require(base.t.equals(q.t) and base.t.equals(st.t), d)
        primary = d in (150,330)
        source = base if primary else audit
        methods = ['G','X','X_keep'] if primary else ['G','A','B','G_on_B','A_on_B','B_on_B']
        for model in methods:
            signal = np.sign(source[model[0]].values)
            keep = (np.ones(len(base), bool) if len(model) == 1 else
                    source['X_keep' if primary else 'B_keep'].values == 1)
            for ref, outcome in [('any', marks(signal,q)),('side',side_terms(q,signal))]:
                good = outcome['right']
                for side, code in [('all',0),('long',1),('short',-1)]:
                    use = keep if not code else keep & (signal == code)
                    for test in ['day36', 'outlier', 'path', 'endpoints']:
                        hit = st[test].values
                        left = use & ~hit
                        n = int(use.sum())
                        low = int((good & left).sum())
                        tagged = int((hit & use).sum())
                        rows.append(dict(lag=d, model=model, side=side, reference=ref, rule=test, n=n,
                                         right=int((good & use).sum()), affected=tagged, retained=n-tagged,
                                         clean_right=low, clean_rate=low/(n-tagged) if n>tagged else np.nan,
                                         worst=low/n, best=(low+tagged)/n,
                                         net_clean=np.nanmean(outcome['net_bp'][left])))
    return pd.DataFrame(rows)


def run(cache, monthly, daily, out):
    status, detail, counts = seconds_evidence(cache, monthly, daily)
    exposure = wave_exposure(daily, detail)
    table = sensitivity(status)
    out.mkdir()
    status.to_csv(out/'exposure.csv.gz', index=False, compression=PACK)
    detail.to_csv(out/'exceptions.csv', index=False)
    exposure.to_csv(out/'waves.csv', index=False)
    counts.to_csv(out/'checks.csv', index=False)
    table.to_csv(out/'sensitivity.csv', float_format='%.12g', index=False)
    print(counts.to_string(index=False))
    print(table.query("reference=='any' and rule=='day36' and side=='all'")[
            ['lag','model','n','right','affected','retained','clean_right','clean_rate']].to_string(index=False))


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
