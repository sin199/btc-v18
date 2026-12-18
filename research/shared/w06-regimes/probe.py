"""One bounded capture of revision timing, using public data only."""
from concurrent.futures import ThreadPoolExecutor
import time
from pathlib import Path

import pandas as pd
from feeds import F,STOP,candles,write

OUT = Path(__file__).resolve().parent/'probe.csv'


def observe(k,end,delay):
    row = dict(venue=k,boundary=end,target_s=delay,start_ms=int(time.time()*1000))
    try:
        bar = candles(k,end-F,end)
        row.update(bar.iloc[0].to_dict(),status='received')
    except Exception as exc:
        row.update(status=type(exc).__name__)
    row['received_ms'] = int(time.time()*1000)
    return row


if __name__=='__main__':
    assert not OUT.exists() and __debug__
    rows = []
    with ThreadPoolExecutor(max_workers=2) as p:
        for n in (30,31,32):
            for delay in (15,60,120,240):
                end = STOP+n*F
                time.sleep(max(0,end/1000+delay-time.time()))
                jobs = [p.submit(observe,k,end,delay) for k in ('bn','okx')]
                rows.extend(job.result() for job in jobs)
    write(pd.DataFrame(rows),OUT)
