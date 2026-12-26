"""Link public aggregate IDs to their constituent fills on two diagnostic dates."""
from pathlib import Path
import sys
import pandas as pd
import numpy as np
from market import BASE, MIN, fetch, sha

DAYS = ['2025-12-01','2026-10-27']


def frame(raw, day, tag):
    name=f'BTCUSDT-{tag}-{day}.zip'
    url=BASE+f'futures/um/daily/{tag}/BTCUSDT/'+name
    path=raw/name
    for suffix in ('.CHECKSUM',''):
        out=raw/(name+suffix)
        if not out.exists():
            out.write_bytes(fetch(url+suffix))
    code, file=(raw/(name+'.CHECKSUM')).read_text().split()
    assert sha(path.read_bytes())==code and file.lstrip('*')==name
    data=pd.read_csv(path)
    return data,dict(day=day,kind=tag,url=url,sha256=code,rows=len(data))


def inspect(folder,day):
    groups,source_a=frame(folder,day,'aggTrades')
    fills,source_b=frame(folder,day,'trades')
    ids=fills.id.values
    ts=fills.time.values
    assert (np.diff(ids)>0).all() and (np.diff(ts)>=0).all()
    agg=groups.agg_trade_id.values
    begin=groups.first_trade_id.values
    end=groups.last_trade_id.values
    assert (end>=begin).all() and (np.diff(agg)>0).all()
    lo,hi=np.searchsorted(ids,begin),np.searchsorted(ids,end,side='right')
    paired=(lo<hi)&(hi-lo==end-begin+1)
    paired &= (ids[np.minimum(lo,len(ids)-1)]==begin)&(ids[np.maximum(hi-1,0)]==end)
    valid=np.flatnonzero(paired)
    first=lo[valid]
    last=hi[valid]-1
    px=np.rint(fills.price.values*100).astype(np.int64)
    maker=fills.is_buyer_maker.to_numpy()
    change=np.r_[0,np.cumsum((px[1:]!=px[:-1])|(maker[1:]!=maker[:-1]))]
    qty=np.rint(fills.qty.values*1e6).astype(np.int64)
    prefix=np.r_[0,np.cumsum(qty)]
    volume=prefix[last+1]-prefix[first]
    ok_qty=volume==np.rint(groups.quantity.values[valid]*1e6)
    ok_px=(change[first]==change[last]) & (np.rint(groups.price.values[valid]*100)==px[first])
    ok_sign=maker[first]==groups.is_buyer_maker.values[valid]
    ok_time=ts[first]==groups.transact_time.values[valid]
    across=(ts[first]//MIN)!=(ts[last]//MIN)
    exact=ok_qty&ok_px&ok_time&ok_sign
    examples=[]
    for j in np.flatnonzero(across&exact):
        i=valid[j]
        boundary=(ts[first[j]]//MIN+1)*MIN
        after=np.searchsorted(ts,boundary,side='left')
        examples.append(dict(day=day,agg_id=agg[i],start_id=begin[i],end_id=end[i],
                             price_cents=px[first[j]],maker=int(maker[first[j]]),
                             agg_ms=groups.transact_time.iat[i],last_ms=ts[last[j]],
                             boundary_ms=boundary,total_micro=volume[j],
                             moved_micro=prefix[last[j]+1]-prefix[after]))
    gaps=[]
    for j in np.flatnonzero(begin[1:]>end[:-1]+1):
        start,stop=end[j]+1,begin[j+1]
        a,b=np.searchsorted(ids,[start,stop])
        gaps.append(dict(day=day,prev_agg=agg[j],next_agg=agg[j+1],
                         before_ms=groups.transact_time.iat[j],after_ms=groups.transact_time.iat[j+1],
                         first_skipped=start,last_skipped=stop-1,skipped_ids=stop-start,actual_rows=b-a,
                         quantity_micro=prefix[b]-prefix[a]))
    summary=dict(day=day,aggregates=len(groups),trades=len(fills),
                 complete_group=len(first),full_match=int(exact.sum()),crossing=int(across.sum()),
                 verified_crossings=len(examples),first_time_diff=int((~ok_time).sum()),
                 qty_diff=int((~ok_qty).sum()),price_or_side_diff=int((~ok_px|~ok_sign).sum()),
                 agg_id_gaps=int((np.diff(agg)!=1).sum()),raw_id_gaps=int((np.diff(ids)!=1).sum()),
                 missing_ranges=len(gaps),owned_by_no_group=sum(r['actual_rows'] for r in gaps))
    return summary,examples,gaps,[source_a,source_b]


def run(folder,out):
    folder.mkdir(exist_ok=True,parents=True)
    summaries,examples,gaps,sources=[],[],[],[]
    for d in DAYS:
        table,rows,missing,urls=inspect(folder,d)
        print(table,flush=True)
        summaries.append(table)
        examples.extend(rows)
        gaps.extend(missing)
        sources.extend(urls)
    out.mkdir(exist_ok=False)
    for key,data in {'summary':summaries,'crossings':examples,'gaps':gaps,'sources':sources}.items():
        pd.DataFrame(data).to_csv(out/(key+'.csv'),index=False)


if __name__=='__main__':
    assert __debug__
    run(*map(Path,sys.argv[1:]))
