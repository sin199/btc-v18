"""Check the stronger published comparator against its independently decoded UTC slices."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from near.archive import pinned,fingerprint
from spot.source import pinned as earlier
from spot.prints.collect import windows
from spot.prints.source import SPAN
from ..evidence import fees,quote
from ..files import PARENT,HERE,check,dump,require_files
from .select import OLD,H_SHA


def legacy():
    require_files('PACE_LOCK')
    check(fingerprint(OLD)==H_SHA,'published H')
    h=pd.read_csv(OLD).query('screen==1')[['t','direction']]
    table=pd.read_csv(earlier('tape/locked/inputs.csv'))
    a=table[table.screen.eq(1)][['t','direction']].reset_index(drop=True)
    pd.testing.assert_frame_equal(a,h.reset_index(drop=True))
    q=pd.read_csv(pinned('spot/prints/results/quote.csv.gz'),float_precision='round_trip')
    return h,q[(q.t.isin(h.t))&q.lag.isin([180,360])].sort_values(['t','lag']).reset_index(drop=True)


def verify(cache,old_seconds,out):
    h,old=legacy()
    m=pinned('spot/prints/rollup.csv')
    baseline=PARENT/'spot/prints'
    src=baseline/'archives.csv'
    recheck=baseline/'readback.csv'
    check(fingerprint(src)=='c7981c3807a167e3ff518a9337c93fef7c9e1d64a66cf942ca04ab8332d9d584','prior files')
    check(fingerprint(recheck)=='8e6077d4e2e5b0d85f8a49cb23594d1540540aaa38e0fd902388fa966c8670c3','prior readback')
    second=pd.read_csv(recheck).query("kind=='perp'").reset_index(drop=True)
    first=pd.read_csv(m).query("kind=='perp'").reset_index(drop=True)
    pd.testing.assert_frame_equal(first[second.columns],second)
    overlap=first.merge(pd.read_csv(HERE/'days.csv'),on='date',validate='1:1')
    check((overlap.zip_sha256==overlap.sha256).all(),'revised archive')
    times,x=windows(old_seconds,m,'perp',SPAN)
    j=np.searchsorted(times,h.t)
    t=h.t.to_numpy()
    check(np.array_equal(np.asarray(times)[j],t),'prior keys')
    pre=pd.read_csv(earlier('tape/locked/inputs.csv')).previous.to_numpy()[j]
    use,amount,charges,gaps=fees(cache,t)
    rel=pd.concat([quote(t,x[j],pre,use,amount,d) for d in [180,360]],ignore_index=True)
    rel=rel.sort_values(['t','lag']).reset_index(drop=True)
    pd.testing.assert_frame_equal(rel[old.columns],old,atol=1.e-9,rtol=1.e-10)
    dump(dict(public_perp_archives=len(first),common_archive_digests=len(overlap),h=len(h),
              price_pairs=len(old),matching_public_seconds=int(first.selected_seconds.sum()),
              days_with_id_gaps=int((first.jump_pairs_day>0).sum()),
              path_with_id_gap=int(rel.gap_path.sum()),funding=len(charges),
              fee_missing=int(charges.amount.isna().sum()),prices_missing=int(rel.valid.eq(0).sum())),out)


if __name__=='__main__':
    verify(*map(Path,sys.argv[1:]))
