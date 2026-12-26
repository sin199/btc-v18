"""Alternate traversal of monthly sentinels and every date used by a conflict alert."""
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import csv
import sys

import numpy as np
import pandas as pd

from spot.prints.readback import one

DIR = Path(__file__).resolve().parent
BASE = DIR.parents[1]


def frozen():
    parent = pd.read_csv(BASE/'phase/locked/calls15.csv.gz')
    g = parent[(parent.t>=1733011200000)&(parent.t<1796083200000)&(parent.G_act==1)].set_index('t')
    decision = pd.read_csv(DIR/'locked/decisions.csv').set_index('t')
    assert len(g)==631 and decision.index.equals(g.index) and decision.G.equals(g.G)
    assert decision.prior15.equals(g.s15)
    return decision


def layout():
    groups, check, month = {},set(),set()
    f = frozen()
    for t, is_f in f.F.items():
        start,stop = t//1000,t//1000+2220
        tag = datetime.fromtimestamp(start,timezone.utc).strftime('%Y-%m')
        sample = is_f or tag not in month
        month.add(tag)
        while start<stop:
            day = datetime.fromtimestamp(start,timezone.utc).date().isoformat()
            end = min(stop,(1+start//86400)*86400)
            groups.setdefault(day,[]).append((start,end,t))
            if sample:
                check.add(day)
            start = end
    assert len(month)==24 and len(groups)==392
    return groups,check


def sources():
    with (DIR/'sources.csv').open() as file:
        return {r['date']:r for r in csv.DictReader(file)}


def run(folder,out):
    if not __debug__:
        raise RuntimeError('checks must be enabled')
    grid, needed = layout()
    records = sources()
    folder.mkdir(exist_ok=True,parents=True)
    with ProcessPoolExecutor(2) as pool:
        jobs = {}
        for d in sorted(needed):
            loc = folder/(d+'.csv')
            if not loc.exists():
                jobs[pool.submit(one,'perp',d,records[d],grid[d])] = loc
        for n,job in enumerate(as_completed(jobs),1):
            pd.DataFrame([job.result()]).to_csv(jobs[job],index=False)
            if n%10==0:
                print(n,'days reparsed',flush=True)
    rechecked = pd.concat([pd.read_csv(folder/(day+'.csv')) for day in sorted(needed)],ignore_index=True)
    summary = pd.read_csv(DIR/'rollup.csv').set_index('date').loc[sorted(needed)].reset_index()
    pd.testing.assert_frame_equal(summary[rechecked.columns],rechecked)
    rechecked.to_csv(out,index=False,mode='x')
    print(len(needed),'fresh checksums and daily array digests agree')


def blocks(folder, checks):
    grid, need = layout()
    source = sources()
    roll = pd.read_csv(DIR/'rollup.csv').set_index('date')
    new = pd.read_csv(checks).set_index('date')
    assert set(new.index)==need and sorted(grid)==sorted(source)==list(roll.index)
    pd.testing.assert_frame_equal(roll.loc[new.index,new.columns],new)
    chunks = []
    for d, segments in sorted(grid.items()):
        r = roll.loc[d]
        assert r.zip_sha256 == source[d]['sha256']
        a = np.load(folder/('perp-'+d+'.npy'),allow_pickle=False)
        assert sha256(a.tobytes()).hexdigest()==r.array_sha256
        assert len(a)==r.selected_seconds and a[:,7].sum()==r.selected_records
        ids = np.concatenate([np.arange(s,e) for s,e,_ in segments])
        for c in (0,9,11):
            nonzero = a[:,c]!=0
            np.testing.assert_array_equal(a[nonzero,c]//1000,ids[nonzero])
        chunks.append(a)
    return np.concatenate(chunks).reshape(631,2220,14)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
