"""Correctly distinguish the 36-day RG06 independent sample from its 592-day decoded inventory."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from near.archive import pinned,fingerprint
from spot.source import pinned as earlier
from spot.prints.collect import windows
from spot.prints.source import SPAN
from ..evidence import fees,quote
from ..files import PARENT,HERE,check,dump,require_files,MIN,bars,ticks
from .parent import legacy


def inventories():
    m=pinned('spot/prints/rollup.csv')
    src=PARENT/'spot/prints/archives.csv'
    recheck=PARENT/'spot/prints/readback.csv'
    check(fingerprint(src)=='c7981c3807a167e3ff518a9337c93fef7c9e1d64a66cf942ca04ab8332d9d584','prior files')
    check(fingerprint(recheck)=='8e6077d4e2e5b0d85f8a49cb23594d1540540aaa38e0fd902388fa966c8670c3','prior readback')
    second=pd.read_csv(recheck).query("kind=='perp'").reset_index(drop=True)
    first=pd.read_csv(m).query("kind=='perp'").reset_index(drop=True)
    # Explicitly require exactly the original monthly sampling design.
    sample=first[~first.date.str[:7].duplicated()].reset_index(drop=True)
    check(len(first)==592 and len(sample)==len(second)==36,'calendar')
    pd.testing.assert_frame_equal(sample[second.columns],second)
    overlap=first.merge(pd.read_csv(HERE/'days.csv'),on='date',validate='1:1')
    check((overlap.zip_sha256==overlap.sha256).all(),'revised archive')
    return first,second,overlap


def verify(cache,old_seconds,out):
    require_files('DATES','PACE_LOCK')
    h,old=legacy()
    first,second,overlap=inventories()
    times,x=windows(old_seconds,pinned('spot/prints/rollup.csv'),'perp',SPAN)
    j=np.searchsorted(times,h.t)
    t=h.t.to_numpy()
    check(np.array_equal(np.asarray(times)[j],t),'prior keys')
    pre=pd.read_csv(earlier('tape/locked/inputs.csv')).previous.to_numpy()[j]
    use,amount,charges,_=fees(cache,t)
    rel=pd.concat([quote(t,x[j],pre,use,amount,d) for d in [180,360]],ignore_index=True)
    rel=rel.sort_values(['t','lag']).reset_index(drop=True)
    pd.testing.assert_frame_equal(rel[old.columns],old,atol=1.e-9,rtol=1.e-10)
    target=(rel.t+rel.lag*1000).to_numpy()
    use_minutes=np.unique(np.r_[target,target+30*MIN])
    opens={}
    for _,z,lo,hi in bars(cache,['perp']):
        if hi>min(t):
            known=z[(z.volume>0)&z.open_time.isin(use_minutes)]
            opens.update(zip(known.open_time,ticks(known[['open']],100)[:,0],strict=True))
    nbad=0
    nabs=0
    for delay,field in [(0,'entry'),(30,'end')]:
        for row in rel.itertuples():
            ms=row.t+row.lag*1000+delay*MIN
            if ms not in opens:
                nabs+=1
            elif opens[ms]!=getattr(row,field):
                nbad+=1
    dump(dict(public_perp_archives=len(first),original_independent_sample_days=len(second),
              common_archive_digests=len(overlap),h=len(h),price_pairs=len(old),
              matching_public_seconds=int(first.selected_seconds.sum()),
              days_with_id_gaps=int((first.jump_pairs_day>0).sum()),
              path_with_id_gap=int(rel.gap_path.sum()),funding=len(charges),
              fee_missing=int(charges.amount.isna().sum()),prices_missing=int(rel.valid.eq(0).sum()),
              minute_open_checks=len(rel)*2,minute_unavailable=nabs,different_from_minute_open=int(nbad)),out)


if __name__=='__main__':
    verify(*map(Path,sys.argv[1:]))
