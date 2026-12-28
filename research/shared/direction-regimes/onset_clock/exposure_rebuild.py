"""Two decoders and three official series over 38 complete UTC days. Outputs are diagnostic."""
from concurrent.futures import ProcessPoolExecutor,as_completed
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryFile
from zipfile import ZipFile
import numpy as np
import pandas as pd

from market import utc
from premium.tape import program_ok
from spot.mismatch.minutes import events,bars
from spot.mismatch.review import parsed
from .exposure_sources import select
from .quotes import reconstruct,FIELDS
from .source import M,START,ROOT,check,digest,load,save


def read_day(binary,pins,archive):
    day,kind,h,size,url = pins
    f = archive/url.split("/")[-1]
    checksum = f.with_suffix(".zip.CHECKSUM").read_text().split()
    check(len(checksum)==2 and checksum[1].lstrip("*")==f.name and
          f.stat().st_size==size and digest(f)==h==checksum[0],(day,kind,"digest"))
    start = utc(day)
    with ZipFile(f) as z:
        check(z.namelist()==[f.stem+".csv"], f.name)
        with z.open(z.namelist()[0]) as member:
            if kind=="1m":
                observations = list(parsed(member))
                ts,value = zip(*observations,strict=True)
                np.testing.assert_array_equal(ts,start+np.arange(1440)*M)
                tab = bars(f)
                np.testing.assert_array_equal(tab.index.values,ts)
                raw = np.asarray(value,dtype=np.int64)
                np.testing.assert_array_equal(tab.values,raw)
                return raw
            agg = kind=="aggTrades"
            # The spot decoder mode describes the aggregate CSV layout. Both UM files use ms.
            cmd = [str(binary.resolve()),"spot" if agg else "perp",str(start),"1","0","86400"]
            with TemporaryFile() as buf:
                with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=buf,stderr=subprocess.PIPE) as p:
                    try:
                        with p.stdin:
                            shutil.copyfileobj(member,p.stdin,2**20)
                    except BrokenPipeError:
                        pass
                    err = p.stderr.read().decode()
                    check(p.wait()==0,(day,kind,err[:180]))
                    stats = list(map(int,err.split()))
                buf.seek(0)
                x = np.fromfile(buf,dtype="<i8").reshape(86400,14)
    if agg:
        check(not (x[:,5:7]%100000).any(), "price volume unit")
        x[:,5:7] //= 100000
    raw = reconstruct(x.reshape(1440,60,14))
    check(stats[0]==stats[1]==raw[:,6].sum(),(day,kind,"count"))
    # Second path parses native records in chunks and orders ties by native sequence.
    independent = events(f,kind,start)
    np.testing.assert_array_equal(raw,independent,err_msg=day+" "+kind)
    return raw


def run(cache,folder,binary,manifest,dest):
    program_ok()
    check(__debug__,"legacy readers require normal assertions")
    frame = pd.read_csv(manifest)
    want = list(select(cache))
    check(len(want)==len(frame)==114,"file count")
    for pin,rec in zip(want,frame.itertuples(),strict=True):
        check(pin[1:5]==(rec.day,rec.pair,rec.group,rec.kind) and
              (not pin[5] or pin[5]==rec.sha256),rec.day)
    known = pd.read_csv(ROOT/"market/totals.csv").set_index("utc")
    book = load(folder,"perp.npy")
    tables = {}
    with ProcessPoolExecutor(max_workers=4) as pool:
        tasks = {pool.submit(read_day,binary,(r.day,r.kind,r.sha256,r.bytes,r.url),cache):(r.day,r.kind)
                 for r in frame.itertuples()}
        for i,job in enumerate(as_completed(tasks),1):
            tables[tasks[job]] = job.result()
            if i%9==0 or i==len(tasks):
                print("verified",i, "of",len(tasks),flush=True)
    summary,differences = [],[]
    for rec in frame.itertuples():
        start = utc(rec.day)
        j = (start-START)//M
        official = book[j:j+1440]
        got = tables[rec.day,rec.kind]
        n = 6 if rec.kind=="aggTrades" else 7
        mismatch = got[:,:n]!=official[:,:n]
        bad = mismatch.any(1)
        if rec.kind=="trades":
            check(known.at[start,"raw"]==got[:,6].sum() and
                  known.at[start,"minutes"]==official[:,6].sum(), "reconciled full-day counts")
            for i in np.flatnonzero(bad):
                differences.append([start+i*M,rec.day,rec.group,*got[i],*official[i]])
        summary.append(dict(day=rec.day,pair=rec.pair,group=rec.group,kind=rec.kind,
                            n_bars=len(got),records=int(got[:,6].sum()),mismatch=int(bad.sum()),
                            ohlc=int(mismatch[:,:4].any(1).sum()),volume=int(mismatch[:,4].sum()),
                            buy=int(mismatch[:,5].sum()),trade_count=int(mismatch[:,6].sum()) if n==7 else None,
                            count_difference=int(got[:,6].sum()-official[:,6].sum()) if n==7 else None))
    dest.mkdir(parents=True,exist_ok=False)
    totals = pd.DataFrame(summary)
    save(totals,dest/"days.csv")
    fields = ["at","day","group"]+[p+"_"+k for p in ("raw","kline") for k in FIELDS]
    changes = pd.DataFrame(differences,columns=fields).sort_values("at",ignore_index=True)
    save(changes,dest/"changed.csv")
    print(totals.groupby(["group","kind"])[["n_bars","records","mismatch","ohlc"]].sum())


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
