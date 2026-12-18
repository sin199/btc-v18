"""Replay V21 on frozen clocks. Write a new offline ledger, summaries and controls."""
import argparse
from pathlib import Path
import subprocess

from market21 import (BAR_MS, D, HERE, MINUTE, T, market, net_bp,
                      np, pd, settlement, signals)
from rules21 import ENTRIES, EXITS, confirmation, risk, simulate

GROUP = ['venue', 'source', 'period']
STRATEGY = GROUP + ['entry_rule', 'exit_rule']
ROW = GROUP + ['i']
PRICES = ['close', 'distance', 'trigger', 'entry', 'initial', 'target', 'be', 'stop', 'exit_price']
COMPRESS = dict(method='gzip', compresslevel=5, mtime=0)


def save(table, path):
    table.to_csv(path, index=False, float_format='%.12g',
                 compression=COMPRESS if path.suffix == '.gz' else None)


def ledger(rows, bars, ticks, tape, wait, collect_changes=False):
    records, updates = [], []
    for call in rows.itertuples():
        i, side = call.i, call.side
        distance = risk(ticks, i)
        for entry_rule in ENTRIES:
            decision, trigger = confirmation(ticks, i, side, distance, entry_rule)
            key = dict(venue=call.venue, source=call.source, period=call.period, i=i,
                       side=side, entry_rule=entry_rule)
            base = dict(**key, close=ticks[i][3], distance=distance, trigger=trigger,
                        decision=decision)
            for rule in EXITS:
                if decision is None:
                    records.append(dict(**base, exit_rule=rule, reason='skip'))
                    continue
                start = decision + 1 + wait
                result, changes = simulate(ticks, tape, i, start, side, distance, rule)
                records.append(dict(**base, exit_rule=rule, **result))
                if collect_changes:
                    for bar, peak, stop, why in changes:
                        updates.append(dict(**key, exit_rule=rule, active_i=bar,
                                            extreme=peak/10, stop=stop/10, reason=why))
    df = pd.DataFrame(records)
    df[PRICES] = df[PRICES] / 10
    df['signal_ms'] = T + (df.i+1)*BAR_MS
    df['entry_ms'] = T + df.start*BAR_MS
    df['exit_ms'] = T + df.exit_i*BAR_MS + df.offset*MINUTE
    df['exit_end_ms'] = df.exit_ms + df.width*MINUTE - (df.width > 0).astype(int)
    # Serialize timestamps as integers so a minute's final millisecond survives CSV export.
    for col in ('entry_ms', 'exit_ms', 'exit_end_ms'):
        df[col] = df[col].astype('Int64')
    for col in ('dual_bar', 'double', 'gap'):
        df[col] = df[col].astype('boolean')
    df['filled'] = df.reason != 'skip'
    df['gross_bp'] = df.side * (df.exit_price/df.entry-1) * 10000
    df['net_bp'] = net_bp(df.entry, df.exit_price, df.side, 5, 2)
    df['per_signal_bp'] = df.net_bp.fillna(0)
    use = df.filled
    assert df.loc[use, 'net_bp'].notna().all()
    assert (df.loc[use, 'entry_ms'] < df.loc[use, 'exit_end_ms']).all()
    assert (df.loc[use, 'exit_end_ms'] <= df.loc[use, 'signal_ms']+60*MINUTE).all()
    df.loc[use, 'funding_bp'] = settlement(rows.venue.iloc[0], bars, df.loc[use, 'start'].to_numpy(int),
        df.loc[use, 'exit_end_ms'].to_numpy('int64'), df.loc[use, 'side'].to_numpy(), df.loc[use, 'entry'].to_numpy())
    df['funded_bp'] = df.net_bp + df.funding_bp
    df['expiry_bp'] = net_bp(df.entry, bars[df.i+12, 4], df.side, 5, 2)
    assert not df.duplicated(STRATEGY + ['i']).any()
    return df, pd.DataFrame(updates)


def reconcile(df, calls):
    actual = df.query("entry_rule=='Direct' and exit_rule=='Hold'").set_index(ROW)
    expected = calls.set_index(ROW)
    assert actual.index.equals(expected.index)
    for left, right in [('entry', 'entry'), ('exit_price', 'finish'), ('side', 'side'),
                        ('close', 'close'), ('net_bp', 'net_bp'), ('funded_bp', 'funded_net_bp')]:
        known = expected[right].notna()
        np.testing.assert_allclose(actual.loc[known, left], expected.loc[known, right],
                                   rtol=0, atol=1e-7)


def stats(df):
    trades = df[df.filled]
    n = len(trades)
    values = trades.net_bp
    tail = values.nsmallest((n+19)//20)
    return dict(signals=len(df), trades=n, skipped=len(df)-n, participation=n/len(df),
                win_rate=(values>0).mean(), gross_bp=trades.gross_bp.mean(), trade_bp=values.mean(),
                signal_bp=df.per_signal_bp.mean(), tail5_bp=tail.mean(),
                ex_best_bp=(values.sum()-values.max())/(n-1) if n>1 else np.nan,
                funding_unknown=trades.funded_bp.isna().sum(), funded_bp=trades.funded_bp.mean(skipna=False),
                vs_expiry_bp=(values-trades.expiry_bp).mean(), recovered=(values>trades.expiry_bp).sum(),
                cut_winners=((trades.expiry_bp>0)&(values<trades.expiry_bp)).sum(),
                gaps=trades.gap.sum(), dual_bars=trades.dual_bar.sum(), ambiguous=trades.double.sum(),
                fallback_trades=(trades.fallback>0).sum())


def sequential(df):
    free = 0
    keep = []
    for row in df[['signal_ms', 'filled', 'exit_end_ms']].itertuples():
        if row.signal_ms >= free:
            keep.append(row.Index)
            free = row.exit_end_ms if row.filled else row.signal_ms + 15*MINUTE
    return keep


def breakdown(df):
    summary, serial, exits, segments = [], [], [], []
    df['accepted_serial'] = False
    for key, group in df.groupby(STRATEGY, sort=False):
        tag = dict(zip(STRATEGY, key))
        keep = sequential(group)
        df.loc[keep, 'accepted_serial'] = True
        serial.append(dict(**tag, busy=len(group)-len(keep), **stats(group.loc[keep])))
        for side in (0, 1, -1):
            part = group[group.side == side] if side else group
            if len(part):
                summary.append(dict(**tag, side=side, **stats(part)))
        for reason, part in group.groupby('reason'):
            exits.append(dict(**tag, reason=reason, count=len(part), trade_bp=part.net_bp.mean(),
                              vs_expiry_bp=(part.net_bp-part.expiry_bp).mean()))
        for seg, part in group.groupby((group.i//D-95)//30):
            segments.append(dict(**tag, start_day=95+30*seg, signals=len(part), trades=part.filled.sum(),
                                 trade_bp=part.net_bp.mean(), signal_bp=part.per_signal_bp.mean()))
    return {'summary': pd.DataFrame(summary), 'serial': pd.DataFrame(serial),
            'exits': pd.DataFrame(exits), 'segments': pd.DataFrame(segments)}


def pressure(df, delayed, coarse):
    cases = {}
    for fee, slip in [(0, 0), (2, 0), (5, 2), (10, 5)]:
        cases[f'cost_{fee}_{slip}'] = net_bp(df.entry, df.exit_price, df.side, fee, slip)
    # A double touch always terminates the trade on that same bar in either order.
    take_first = df.exit_price.mask(df.double.eq(True), df.target)
    cases['target_first'] = net_bp(df.entry, take_first, df.side, 5, 2)
    for name, alt in [('extra_5m', delayed), ('five_minute', coarse)]:
        assert df[STRATEGY+['i','side','decision']].equals(alt[STRATEGY+['i','side','decision']])
        cases[name] = alt.net_bp
    result = []
    for name, values in cases.items():
        data = df[STRATEGY].assign(trade_bp=values, signal_bp=values.fillna(0),
                                   changed=(values-df.net_bp).abs()>1e-8)
        g = data.groupby(STRATEGY, sort=False)
        result.append(g.agg(trades=('trade_bp','count'), trade_bp=('trade_bp','mean'),
                            signal_bp=('signal_bp','mean'), changed=('changed','sum'))
                      .reset_index().assign(scenario=name))
    return pd.concat(result, ignore_index=True)


def paired(days, values):
    # Include all 90 days, including days without alerts.
    offsets = days-275
    counts = np.bincount(offsets, minlength=90)
    totals = np.bincount(offsets, weights=values, minlength=90)
    starts = np.random.default_rng(210001).integers(90, size=(10000, 13, 1))
    draws = ((starts + np.arange(7)) % 90).reshape(10000, -1)[:, :90]
    den = counts[draws].sum(axis=1)
    sample = totals[draws].sum(axis=1)[den > 0]/den[den > 0]
    lo, hi = np.quantile(sample, [.00625, .99375])
    return dict(valid=len(sample), lo=lo, hi=hi)


def compare(df):
    tests, effects = [], []
    for key, rows in df.groupby(GROUP):
        tag = dict(zip(GROUP, key))
        direct = rows.query("entry_rule=='Direct' and exit_rule=='Runner'").set_index('i')
        hold = rows.query("entry_rule=='Direct' and exit_rule=='Hold'").set_index('i')
        assert direct.index.equals(hold.index)
        days = direct.index.to_numpy()//D
        reference = direct.net_bp.groupby([(days-95)//30, direct.side]).transform('mean')
        for entry in ENTRIES:
            candidate = rows[(rows.entry_rule == entry) & (rows.exit_rule == 'Runner')].set_index('i')
            assert candidate.index.equals(direct.index)
            taken = candidate.filled
            skipped = ~taken
            delta = candidate.per_signal_bp-direct.net_bp
            saved = -direct.net_bp.where(skipped, 0)
            shift = (candidate.expiry_bp-hold.net_bp).fillna(0)
            exits = ((candidate.net_bp-candidate.expiry_bp)-(direct.net_bp-hold.net_bp)).fillna(0)
            np.testing.assert_allclose(saved+shift+exits, delta, rtol=0, atol=1e-8)
            random_bp = reference.where(taken, 0).mean()
            effects.append(dict(**tag, entry_rule=entry, took=taken.sum(),
                avoided=(direct.net_bp[skipped]<0).sum(), forgone=(direct.net_bp[skipped]>0).sum(),
                skip_bp=saved.mean(), entry_bp=shift.mean(), exit_bp=exits.mean(),
                delta_bp=delta.mean(), random_bp=random_bp,
                over_random_bp=candidate.per_signal_bp.mean()-random_bp))
            if entry == 'Pullback':
                continue
            baseline = hold if entry == 'Direct' else direct
            difference = candidate.per_signal_bp - baseline.net_bp
            base_stats, cand_stats = stats(baseline), stats(candidate)
            record = dict(**tag, test='exit' if entry=='Direct' else 'entry',
                          trades=cand_stats['trades'], delta=difference.mean(),
                          signal_bp=cand_stats['signal_bp'], trade_bp=cand_stats['trade_bp'],
                          ex_best=cand_stats['ex_best_bp'], tail_delta=cand_stats['tail5_bp']-base_stats['tail5_bp'],
                          beats_random=entry=='Direct' or candidate.per_signal_bp.mean()>random_bp)
            if key[1:] == ('Clean','main'):
                record.update(paired(days, difference.to_numpy()))
            tests.append(record)
    table = pd.DataFrame(tests)
    for idx, row in table.query("period=='main' and source=='Clean'").iterrows():
        prior = table[(table.venue==row.venue) & (table.source=='Clean') &
                      (table.test==row.test) & (table.period=='prior')].iloc[0]
        table.loc[idx, 'prior_delta'] = prior.delta
        table.loc[idx, 'prior_trade_bp'] = prior.trade_bp
        table.loc[idx, 'passed'] = bool(row.valid>=9900 and row.lo>0 and prior.delta>0 and
            row.trades>=100 and row.trade_bp>0 and prior.trade_bp>0 and row.ex_best>0
            and row.tail_delta>=0 and row.beats_random)
    return table, pd.DataFrame(effects)


def run(out):
    if out.exists() or not __debug__:
        raise ValueError('Use a fresh output folder and enable assertions')
    subprocess.run(['sha256sum', '--quiet', '-c', 'INPUTS.sha256'], cwd=HERE, check=True)
    calls = signals()
    books, moves, checks, stress = [], [], [], []
    for venue, subset in calls.groupby('venue'):
        bars, ticks, tape, coverage = market(venue, subset)
        prices = ticks.tolist()
        df, changes = ledger(subset, bars, prices, tape, 1, True)
        reconcile(df, subset)
        delayed, _ = ledger(subset, bars, prices, tape, 2)
        coarse, _ = ledger(subset, bars, prices, {}, 1)
        stress.append(pressure(df, delayed, coarse))
        checks.append(coverage)
        books.append(df)
        moves.append(changes)
        print(venue, len(subset), 'signals, minute coverage', coverage.minute_ok.mean(), flush=True)
    all_rows = pd.concat(books, ignore_index=True)
    tables = breakdown(all_rows)
    tables['tests'], tables['attribution'] = compare(all_rows)
    tables.update(trades=all_rows, moves=pd.concat(moves), coverage=pd.concat(checks),
                  stress=pd.concat(stress))
    out.mkdir(parents=True)
    for name, frame in tables.items():
        ext = '.csv.gz' if name in ('trades', 'moves', 'coverage') else '.csv'
        save(frame, out / (name + ext))
    print(tables['tests'].query("period=='main' and source=='Clean'").to_string(index=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    run(parser.parse_args().output.resolve())
