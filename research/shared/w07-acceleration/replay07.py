"""Replay a frozen supplement to Neutral using only archived path scores."""

import argparse
from collections import defaultdict
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
W06 = HERE.parent / 'w06-regimes'
sys.path.insert(0, str(W06))

from inputs06 import KEYS, D, bars, checks, ind, log_method, measure, np, old, pd, previous, prior, read_csv
from market import W03, neutral, reference
from baseline import fire
from replay06 import write

METHODS = ('Neutral', 'Accel', 'Control')


def volatility(b):
    returns = pd.Series(np.log(b[:, 4])).diff()
    vol = returns.rolling(12).std()
    high = vol > vol.shift(1).rolling(30 * D).quantile(.95)
    trending = abs(old.roll(returns.to_numpy(), 12, 'sum')) > .5 * old.roll(abs(returns.to_numpy()), 12, 'sum')
    return pd.DataFrame(dict(vol=vol, high=high, trending=trending))


def fold(rows, context, draws, seg):
    rows = rows.copy()
    cal = rows.cal
    assert rows.i[cal].max() + 12 < seg * D <= rows.i[~cal].min()
    floor = rows.score[cal].quantile(.90)
    same = rows.choice.ne(0) & rows.choice.eq(rows.choice.shift()) & rows.choice.eq(rows.choice.shift(2))
    consecutive = rows.i.diff().eq(1) & rows.i.diff(2).eq(2)
    rows['proximate'] = consecutive & same & rows.score.ge(floor) & rows.score.lt(rows.cut)
    previous_jump = rows.score.diff().shift()
    rows['acceleration'] = rows.score.diff() - previous_jump
    rows.loc[~(consecutive & same), 'acceleration'] = np.nan
    threshold = rows.loc[cal & rows.proximate, 'acceleration'].quantile(.98)
    rows['Accel_offer'] = rows.proximate & previous_jump.gt(0) & rows.acceleration.gt(np.maximum(0, threshold))
    vol = context.vol.to_numpy()[rows.i]
    assert np.isfinite(vol).all()
    median = np.median(vol[cal])
    rows['bucket'] = 2 * (rows.i % D // (D // 4)) + (vol > median).astype(int)
    cells = rows.loc[cal & rows.proximate].groupby('bucket').Accel_offer.agg(['size', 'sum'])
    cells = cells.reindex(range(8), fill_value=0).rename(columns={'size': 'cal_n', 'sum': 'cal_accel'})
    cells['probability'] = (cells.cal_accel / cells.cal_n).fillna(0)
    rows['Control_offer'] = rows.proximate & (draws[rows.i] < rows.bucket.map(cells.probability))
    test = rows.loc[~cal].copy()
    for column in ('proximate', 'Accel_offer', 'Control_offer'):
        cells[column] = test.groupby('bucket')[column].sum().reindex(cells.index, fill_value=0)
    cells = cells.rename_axis('bucket').reset_index()
    return test, cells.assign(seg=seg, floor=floor, cutoff=rows.cut.iloc[0], threshold=threshold, vol_median=median)


def replay(trace, context, draws):
    decisions, calibration = [], []
    for seg, rows in trace.groupby('seg'):
        if rows.cal.all():
            continue
        test, cells = fold(rows, context, draws, seg)
        decisions.append(test)
        calibration.append(cells)
    grid = pd.concat(decisions).set_index('i', drop=False)
    grid.index.name = None
    assert grid.index.is_unique and grid.index.is_monotonic_increasing
    grid[['vol', 'high', 'trending']] = context.loc[grid.i]
    over = (grid.choice != 0) & (grid.score >= grid.cut)
    for method in METHODS:
        eligible = over if method == 'Neutral' else over | grid[method + '_offer']
        actual, _ = fire(grid.i.to_numpy(), grid.choice.to_numpy(), eligible.to_numpy(), True)
        if method == 'Neutral':
            np.testing.assert_array_equal(actual, grid.Neutral)
        grid[method] = actual
        last = pd.Series(np.where(actual, grid.i, np.nan), index=grid.index).ffill().shift()
        blocked = eligible & (grid.i - last).le(6)
        np.testing.assert_array_equal(actual != 0, eligible & ~blocked)
        grid[method + '_blocked_by'] = last.where(blocked).astype('Int64')
    return grid, pd.concat(calibration, ignore_index=True)


def verify_prefix(b, trace, grid):
    for _, test in grid.groupby('seg'):
        cutoff = int(test.i.iloc[len(test) // 2])
        prefix = trace[trace.i <= cutoff]
        truncated = b[:cutoff + 1]
        draws = np.random.default_rng(190701).random(len(truncated))
        repeated, _ = replay(prefix, volatility(truncated), draws)
        pd.testing.assert_frame_equal(repeated, grid.loc[:cutoff])


def changes(table, tag, grid, alerts, events, base_alerts, base_events):
    np.testing.assert_array_equal(events.e, base_events.e)
    method = tag['method']
    added = alerts.loc[~alerts.i.isin(base_alerts.i)]
    missing = base_alerts.loc[~base_alerts.i.isin(alerts.i)].copy()
    supplement = alerts.loc[grid.loc[alerts.i, method + '_offer'].to_numpy()]
    missing['blocked_by'] = grid.loc[missing.i, method + '_blocked_by'].to_numpy(dtype=int)
    assert (missing.i - missing.blocked_by).between(1, 6).all()
    table['displaced'].append(missing.assign(**tag))
    table['change'].append(dict(**tag, added=len(added), removed=len(missing),
        supplements=len(supplement), supplement_hits=int(supplement.hit.sum()),
        supplement_early=int(supplement.early.sum()), supplement_net_bp=supplement.net_bp.mean(),
        added_hit=int((events.hit & ~base_events.hit).sum()), lost_hit=int((~events.hit & base_events.hit).sum()),
        added_early=int((events.early & ~base_events.early).sum()),
        lost_early=int((~events.early & base_events.early).sum()),
        removed_alert_hit=int(missing.hit.sum()), removed_alert_early=int(missing.early.sum()),
        extra_unmatched=int((~alerts.hit).sum() - (~base_alerts.hit).sum())))


def f1(alerts, events):
    return 2 * events.early.sum() / (len(alerts) + len(events))


def inference(table, k, main, earlier):
    starts = np.random.default_rng(190707).integers(90, size=(10_000, 13, 1))
    draws = ((starts + np.arange(7)) % 90).reshape(10_000, -1)[:, :90]
    def score(alerts, events):
        def days(rows):
            return np.bincount(rows // D - 275, minlength=90)[draws].sum(axis=1)
        denom = days(alerts.i) + days(events.e)
        return 2 * days(events.loc[events.early, 'e']) / np.where(denom, denom, np.nan)

    alerts, events = main['Accel']
    base, baseline_events = main['Neutral']
    ordinary_ok = events.hit.sum() >= baseline_events.hit.sum()
    early_ok = events.early.sum() >= baseline_events.early.sum()
    false_ok = alerts.hit.mean() >= base.hit.mean()
    count_ok = len(alerts) <= 1.05 * len(base)
    for name in ('Neutral', 'Control'):
        other_alerts, other_events = main[name]
        diff = score(alerts, events) - score(other_alerts, other_events)
        lo, hi = np.nanquantile(diff, [.0125, .9875])
        n = np.isfinite(diff).sum()
        historical = f1(*earlier['Accel']) - f1(*earlier[name])
        table['tests'].append(dict(venue=k, comparator=name, accel=f1(alerts, events),
            control=f1(other_alerts, other_events), delta=f1(alerts, events) - f1(other_alerts, other_events),
            lo=lo, hi=hi, valid=n, earlier_delta=historical, ordinary_ok=ordinary_ok, early_ok=early_ok,
            false_ok=false_ok, count_ok=count_ok,
            passed=n >= 9900 and lo > 0 and historical > 0 and ordinary_ok and early_ok and false_ok and count_ok,
            net_positive=alerts.net_bp.mean() > 0))


def run(out):
    if out.exists():
        raise FileExistsError(out)
    checks()
    subprocess.run(['sha256sum', '-c', '--quiet', 'TIMING.sha256'], cwd=W06, check=True)
    archived = read_csv(W06 / 'timing' / 'summary.csv')
    bank = read_csv(W03 / 'results' / 'paths.csv.gz')
    table = defaultdict(list)
    for k in KEYS:
        b = bars(k)
        context = volatility(b)
        draws = np.random.default_rng(190701).random(len(b))
        truth = dict(ind.events(b))
        cash, gap = prior.funding(k, len(b))
        due = previous.due(k)
        path_archive = reference(k, bank)
        reports = {}
        for phase, (first, end, segments) in prior.PERIODS.items():
            if phase == 'extra':
                first = 365
            trace = neutral(k, path_archive, phase)
            grid, cuts = replay(trace, context, draws)
            verify_prefix(b, trace, grid)
            table['decisions'].append(grid.assign(venue=k, phase=phase))
            table['calibration'].append(cuts.assign(venue=k, phase=phase))
            universe = [row for row in old.targets(b[:, 4], b[:, 1], end * D) if row[0] >= first * D + 12]
            raw = {i: event for i, event in truth.items() if first * D + 12 <= i < end * D}
            ledgers = {}
            for method in METHODS:
                alerts, events = measure(b, grid, method, universe, cash)
                alerts.loc[gap[alerts.i + 13] > gap[alerts.i + 2], 'funded_bp'] = np.nan
                tag = dict(venue=k, phase=phase, method=method)
                log_method(b, alerts, events, table, tag, segments)
                ind.reconcile(grid, alerts, events, raw, method)
                ind.accounts(b, due, alerts, pd.DataFrame(table['stress'][-36:]))
                ind.totals(alerts, events, pd.DataFrame(table['summary'][-3:]), None)
                if method == 'Neutral':
                    baseline = archived.query('venue == @k and phase == @phase and method == "Neutral"')
                    assert len(baseline) == 3
                    ind.totals(alerts, events, baseline, None)
                    base_alerts, base_events = alerts, events
                else:
                    changes(table, tag, grid, alerts, events, base_alerts, base_events)
                ledgers[method] = alerts, events
            reports[phase] = ledgers
        inference(table, k, reports['main'], reports['earlier'])
    write(out, table)
    print(pd.DataFrame(table['tests']).to_string(index=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    run(parser.parse_args().output.resolve())
