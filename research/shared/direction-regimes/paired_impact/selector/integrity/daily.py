"""Compare daily klines, trades and aggTrades with the minute archive. Preserve all differences."""
from pathlib import Path
from hashlib import sha256
import sys
import pandas as pd
import numpy as np
from market import utc
from premium.tape import program_ok
from onset_clock.quotes import FIELDS
from onset_clock.exposure_rebuild import read_day
from ...base import check,save,dump,previous,OLD,START,M,inputs
from .inventory import tasks


def compare(book,entry,array):
    pos = (utc(entry.day)-START)//M
    base = book[pos:pos+1440]
    raw = entry.kind=="trades"
    count = entry.kind!="aggTrades"
    width = 7 if count else 6
    gap = array[:,:width]!=base[:,:width]
    mismatch = gap.any(1)
    same = dict(day=entry.day,pair=entry.pair,group=entry.group,kind=entry.kind,n_bars=len(array),
                records=array[:,6].sum(),mismatch=mismatch.sum(),ohlc=gap[:,:4].any(1).sum(),
                volume=gap[:,4].sum(),buy=gap[:,5].sum(),trade_count=gap[:,6].sum() if count else None,
                count_difference=array[:,6].sum()-base[:,6].sum() if count else None)
    diagnostics = dict(empty=(array[:,6]==0).sum(),month_empty=(base[:,6]==0).sum(),
                       same_empty=((array[:,6]==0)&(base[:,6]==0)).sum(),
                       array_sha256=sha256(array.astype("<i8").tobytes()).hexdigest())
    rows = []
    if raw:
        rows = [[utc(entry.day)+int(i)*M,entry.day,entry.group,*array[i],*base[i]]
                for i in np.flatnonzero(mismatch)]
    return same,diagnostics,rows


def decode(cache,folder,binary,manifest,dest):
    program_ok()
    check(__debug__,"requires enabled assertions")
    book,_ = inputs(folder)
    pins = pd.read_csv(manifest)
    previous("exposure-files.csv","exposure/days.csv","exposure/changed.csv")
    old = manifest.read_bytes()==(OLD/"exposure-files.csv").read_bytes()
    check(pins.url.is_unique and pins.groupby("day").size().eq(3).all(),"three files per day")
    summaries,changes,blank = [],[],[]
    for n,(day,g) in enumerate(pins.groupby("day",sort=False),1):
        content = {}
        for r in g.itertuples():
            raw = read_day(binary,(day,r.kind,r.sha256,r.bytes,r.url),cache)
            summary,diagnostics,rows = compare(book,r,raw)
            summaries.append({**summary,**diagnostics})
            changes.extend(rows)
            content[r.kind] = raw
        j = (utc(day)-START)//M
        content["month"] = book[j:j+1440]
        check(set(content)=={"1m","trades","aggTrades","month"},"unexpected source")
        missing = np.logical_or.reduce([x[:,6]==0 for x in content.values()])
        for i in np.flatnonzero(missing):
            detail = {tag+"_rows":int(table[i,6]) for tag,table in content.items()}
            blank.append(dict(day=day,at=utc(day)+int(i)*M,**detail))
        if n%4==0 or n==len(pins)//3:
            print(n,len(pins)//3,"UTC days checked",flush=True)
    cols = ["at","day","group"]+[a+"_"+f for a in ["raw","kline"] for f in FIELDS]
    diff = pd.DataFrame(changes,columns=cols).sort_values("at",ignore_index=True)
    cells = pd.DataFrame(summaries)
    zeros = pd.DataFrame(blank,columns=["day","at","trades_rows","aggTrades_rows","1m_rows","month_rows"])
    check(cells[cells.kind=="1m"].mismatch.sum()==0,"daily/monthly kline conflict")
    if old:
        truth = pd.read_csv(OLD/"exposure/days.csv")
        pd.testing.assert_frame_equal(cells[truth.columns],truth,check_exact=True)
        pd.testing.assert_frame_equal(diff,pd.read_csv(OLD/"exposure/changed.csv"),check_exact=True)
    dest.mkdir(parents=True,exist_ok=False)
    save(cells,dest/"series.csv")
    save(diff,dest/"delta.csv")
    save(zeros.sort_values("at",ignore_index=True),dest/"empty.csv")


def combine(calendar,manifest,early,late,output):
    day_table = pd.read_csv(calendar/"daily.csv").set_index("date")
    new = pd.read_csv(manifest)
    jobs = list(tasks(calendar,Path(".")))
    check(len(jobs)==len(new),"day grid")
    for x,r in zip(jobs,new.itertuples(),strict=True):
        check(x[1:5]==(r.day,r.pair,r.group,r.kind) and (not x[5] or x[5]==r.sha256),"fingerprint")
    def concat(name):
        return pd.concat([pd.read_csv(src/name) for src in (early,late)],ignore_index=True)
    meta = concat("series.csv")
    zeros = concat("empty.csv").sort_values("at",ignore_index=True)
    delta = concat("delta.csv").sort_values("at",ignore_index=True)
    n = len(meta)//3
    check(n==len(pd.read_csv(calendar/"pairs.csv")),"matched dates")
    check(delta["at"].is_unique and zeros["at"].is_unique,"duplicated times")
    for r in meta.itertuples():
        t = day_table.loc[r.day]
        check(r.month_empty==t["empty"],"missing minutes")
        if r.kind=="trades":
            check(r.records==t.records and r.count_difference==t.difference,"day count")
            local = delta[delta.day==r.day]
            check(len(local)==r.mismatch and
                  (local.raw_trades-local.kline_trades).sum()==t.difference,"local counts")
        if r.kind=="1m":
            check(r.mismatch==0 and r.records==t.minutes,"daily candles")
    lack = zeros[zeros.month_rows==0]
    check(len(lack)==day_table["empty"].sum() and (lack["1m_rows"]==0).all(),"zero calendar")
    verified = lack[lack.trades_rows>0]
    raw = meta[meta.kind=="trades"]
    equal_day = raw[raw.count_difference==0]
    report = dict(dates=n,files=len(meta),volume_gap_minutes=int(raw.volume.sum()),
        compared_minutes=n*1440,raw_record_differences=len(delta),price_gap_minutes=int(raw.ohlc.sum()),
        no_day_difference_raw_mismatch=int(equal_day.mismatch.sum()),raw_rows=int(raw.records.sum()),
        zero_minute_bars=len(lack),zero_with_raw=len(verified),
        zero_with_raw_and_agg=int((verified.aggTrades_rows>0).sum()),
        zero_without_any=int(((lack.trades_rows==0)&(lack.aggTrades_rows==0)).sum()),
        matching_minutes_1m=n*1440,old_days_rechecked=38,new_days=n-38)
    output.mkdir(parents=True,exist_ok=False)
    save(meta,output/"combined.csv")
    save(delta,output/"discrepancies.csv")
    save(zeros,output/"blank.csv")
    dump(report,output/"summary.json")
    print(report)


if __name__=="__main__":
    {"decode":decode,"combine":combine}[sys.argv[1]](*map(Path,sys.argv[2:]))
