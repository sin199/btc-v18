"""Re-fetch and verify all public daily raw trades supplying modified H decisions."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sys
from zipfile import ZipFile
import numpy as np
import pandas as pd

from near.archive import check, fetch, pinned, HOST
from near.inputs import csv, DAY, utc
from .source import ROOT, verify

WIDTH = 2170000
DIR = HOST + "daily/trades/BTCUSDT/"


def selected():
    verify("LOCK","RECEIPT_PLAN")
    g = pd.read_csv(ROOT/"locked/votes.csv.gz").query("panel=='H' and window=='primary'")
    check(len(g)==603 and g.t.is_unique and g.t.diff().dropna().ge(3600000).all(), "primary")
    q = g[g.X!=g.O].sort_values("t").reset_index(drop=True)
    check(len(q)==43 and q.X.eq(-q.O).all(),"all changes")
    return q


def schedule():
    stamps = selected().t.to_numpy()
    dates = sorted(set(stamps//DAY) | set((stamps+WIDTH-1)//DAY))
    old = pd.read_csv(pinned("spot/prints/rollup.csv")).query("kind=='perp'").set_index("date")
    result = []
    for date in dates:
        lo = int(date)*DAY
        day = pd.Timestamp(lo,unit="ms").date().isoformat()
        chunk = stamps[(stamps<lo+DAY)&(stamps+WIDTH>lo)]
        result.append((day,chunk,old.loc[day]))
    check(len(result)==41,"incomplete calendar")
    return result


def digest(array):
    return sha256(array.astype("<i8",copy=False).tobytes()).hexdigest()


def read_day(raw, name, day, times):
    """Store timestamps, integer-cent price, taker side and trade identifier in archive order."""
    start = utc(day)
    prevtime = start
    previd = None
    total = gaps = 0
    out = []
    with ZipFile(BytesIO(raw)) as z:
        check(z.namelist()==[name[:-4]+".csv"],day)
        with z.open(z.namelist()[0]) as fp:
            check(fp.readline().strip()==b"id,price,qty,quote_qty,time,is_buyer_maker",day+" header")
            it = pd.read_csv(fp,header=None,usecols=[0,1,4,5],chunksize=350000,
                             dtype={0:"int64",1:"float64",4:"int64",5:bool})
            for frame in it:
                ids = frame[0].to_numpy()
                t = frame[4].to_numpy()
                check(prevtime<=t[0] and t[-1]<start+DAY and (np.diff(t)>=0).all(),"chronology "+day)
                check((previd is None or ids[0]>previd) and (np.diff(ids)>0).all(),"id order "+day)
                gaps += int((np.diff(ids)!=1).sum()) + int(previd is not None and ids[0]!=previd+1)
                total += len(t)
                prevtime,previd = t[-1],ids[-1]
                for at in times:
                    lo,hi = t.searchsorted([at,at+WIDTH])
                    if hi<=lo:
                        continue
                    x = frame[1].values[lo:hi]*100
                    check((x>0).all() and abs(np.rint(x)-x).max()<1e-5, "price grid")
                    side = np.where(frame[5].values[lo:hi],-1,1)
                    out.append(np.column_stack([t[lo:hi],np.rint(x).astype("int64"),side,ids[lo:hi]]))
    return np.concatenate(out),total,gaps


def acquire(cache, item):
    day, times, old = item
    name = "BTCUSDT-trades-" + day + ".zip"
    index = cache/(day+".csv")
    file = cache/(day+".npz")
    if index.exists():
        info = pd.read_csv(index).iloc[0].to_dict()
        events = np.load(file,allow_pickle=False)["events"]
        check(info["zip_sha256"]==old.zip_sha256 and info["slice_sha256"]==digest(events),day)
        return info
    check(not file.exists(), day+" partial cache")
    expected,label = fetch(DIR+name+".CHECKSUM").decode("ascii").split()
    check(label.lstrip("*")==name and expected==old.zip_sha256,"published archive changed "+day)
    data = (cache/name).read_bytes() if (cache/name).is_file() else fetch(DIR+name)
    check(sha256(data).hexdigest()==expected and len(data)==old.bytes,"digest "+day)
    events,rows,gaps = read_day(data,name,day,times)
    check(rows==old.total_records and gaps==old.jump_pairs_day, "day totals "+day)
    info = dict(date=day,url=DIR+name,zip_sha256=expected,bytes=len(data),records=rows,
                id_discontinuities=gaps,slice_rows=len(events),slice_sha256=digest(events))
    np.savez_compressed(file,events=events)
    csv(pd.DataFrame([info]), index)
    return info


def download(cache, output):
    check(not cache.resolve().is_relative_to(ROOT.parent),"keep raw archives outside project")
    cache.mkdir(exist_ok=True,parents=True)
    entries=[]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for info in pool.map(lambda arg:acquire(cache,arg),schedule()):
            entries.append(info)
            print(len(entries),info["date"],info["records"],flush=True)
    csv(pd.DataFrame(entries),output)
    if (ROOT/"trades.csv").exists():
        check(output.read_bytes()==(ROOT/"trades.csv").read_bytes(),"trades manifest")


def portions(cache):
    verify("TRADES")
    manifest = pd.read_csv(ROOT/"trades.csv").set_index("date")
    pieces = {int(t):[] for t in selected().t}
    for day,times,old in schedule():
        r = manifest.loc[day]
        block = np.load(cache/(day+".npz"),allow_pickle=False)["events"]
        check(r.zip_sha256==old.zip_sha256 and r.slice_sha256==digest(block),day)
        for t in times:
            left,right = block[:,0].searchsorted([t,t+WIDTH])
            pieces[t].append(block[left:right])
    for t, arrays in pieces.items():
        all_ticks = np.concatenate(arrays)
        check((np.diff(all_ticks[:,0])>=0).all() and (np.diff(all_ticks[:,3])>0).all(),"daily join")
        yield t, all_ticks


if __name__=="__main__":
    download(*map(Path,sys.argv[1:]))
