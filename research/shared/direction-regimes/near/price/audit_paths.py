"""Cross-examine all four endpoints, all first hits and the 181-second sensitivity grid."""
from pathlib import Path
import json
import sys
import pandas as pd

from near.audit_paths import check_quotes,recheck_fees
from near.price.audit_fit import sources,BASE
from near.archive import check


def run(cache,folder,out):
    locked=pd.read_csv(BASE/'locked/selected.csv')
    t=locked.t.tolist()
    price=dict(zip(t,locked.prior_close.tolist(),strict=True))
    events=recheck_fees(sources(cache),None,t)
    # Require a settlement for each affected interval, also under the earlier P reference.
    for ms in t:
        next_time=ms-ms%28800000+28800000
        for lag in (120,180,300,360):
            active=(ms+lag*1000<next_time<=ms+(lag+1800)*1000)
            check(active==(ms in events),'earlier settlement')
    q=pd.read_csv(BASE/'market/quotes.csv.gz')
    trace=pd.read_csv(BASE/'market/all_seconds.csv.gz')
    result=check_quotes(q,t,price,folder,BASE/'rollup.csv',events,[120,180,300,360],trace)
    out.write_text(json.dumps(result,sort_keys=True,indent=2)+'\n')
    print(result)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
