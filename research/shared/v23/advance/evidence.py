"""Resolve only lead-boundary candles, never use them as model inputs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from pathlib import Path
import subprocess
import sys

from model import ROOT, END, STEP, guard, market, first_touch, pd
sys.path.insert(0, str(ROOT.parent/'minute'))
from collect import COLUMNS, MINUTE, download


def read(path):
    return pd.read_csv(path, float_precision='round_trip', keep_default_na=False)


def calls():
    guard()
    subprocess.run(['sha256sum', '--quiet', '-c', 'FROZEN.sha256'], cwd=ROOT, check=True)
    return read(ROOT/'forecasts/calls.csv')


def boundaries(df):
    cohort = {}
    for (year, venue), rows in df.groupby(['year','venue']):
        b = market(year, venue, END)
        step, side = first_touch(b)
        for r in rows.itertuples():
            k = step[r.i]
            if k == 3 or (k > 3 and side[r.i] == 2):
                key = (venue, int(r.t + (k-1)*STEP))
                cohort[key] = b.iloc[r.i+k, 1:5].to_numpy()
    return cohort


def get(out):
    need = boundaries(calls())
    old = ROOT.parent/'minute/prices'
    src = read(old/'sources.csv')
    have = {(r.venue, r.parent):r._asdict() for r in src.itertuples(index=False) if r.status == 'ok'}
    bars = dict(tuple(read(old/'bars.csv').groupby(['venue','parent'])))
    missing = sorted(set(need)-set(have))
    print('Required/reused/new', len(need), len(need)-len(missing), len(missing), flush=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        fresh = dict(zip(missing, pool.map(download, missing)))
    out.mkdir(parents=True, exist_ok=False)
    info = []
    with (out/'bars.csv').open('x', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(COLUMNS)
        for key in sorted(need):
            if key in fresh:
                source, records = fresh[key]
            else:
                source, records = have[key], bars[key].values.tolist()
            info.append(dict(**source, reused=key in have))
            writer.writerows(records)
    sources = pd.DataFrame(info)
    sources.to_csv(out/'sources.csv', index=False)
    print(sources.groupby(['venue','status']).size())


def validated(folder, need):
    sources = read(folder/'sources.csv')
    bars = dict(tuple(read(folder/'bars.csv').groupby(['venue','parent'])))
    assert sorted(zip(sources.venue, sources.parent)) == sorted(need)
    clean = {}
    reports = []
    for r in sources.itertuples():
        key = r.venue, r.parent
        status = r.status
        if status == 'ok':
            assert len(r.response_sha256) == 64
            assert r.venue != 'bn' or r.response_sha256 == r.official_sha256
            q = bars[key]
            assert list(q.t) == list(range(r.parent, r.parent+STEP, MINUTE))
            assert (q.low.gt(0) & q.low.le(q[['open','close']].min(axis=1))
                    & q.high.ge(q[['open','close']].max(axis=1))).all()
            prices = q.open.iat[0], q.high.max(), q.low.min(), q.close.iat[-1]
            if max(abs(need[key]-prices)) <= 1.e-8:
                clean[key] = q
            else:
                status = 'ohlc_mismatch'
        else:
            assert key not in bars
        reports.append((*key, status))
    assert set(bars) == set(zip(sources.venue[sources.status=='ok'], sources.parent[sources.status=='ok']))
    return clean, pd.DataFrame(reports, columns=['venue','parent','status'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    get(args.out)
    print(validated(args.out, boundaries(calls()))[1].status.value_counts())
