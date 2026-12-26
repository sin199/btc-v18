"""Check official daily mark files for monthly omissions without filling any frozen prices."""
from pathlib import Path
import sys
from zipfile import ZipFile
import numpy as np
import pandas as pd
from market import BASE, MIN, read, fetch, sha, utc


def run(cache, target):
    data = read(cache,'mark')
    gaps = data[~np.isfinite(data[:,1]),0].astype('int64')
    days = sorted(set(pd.to_datetime(gaps,unit='ms').strftime('%Y-%m-%d')))
    rows = []
    for day in days:
        name = 'BTCUSDT-1m-'+day+'.zip'
        url = BASE+'futures/um/daily/markPriceKlines/BTCUSDT/1m/'+name
        dest = cache / ('daily-'+name)
        for suffix in ['.CHECKSUM','']:
            file = Path(str(dest)+suffix)
            if not file.exists():
                file.write_bytes(fetch(url+suffix))
        digest,file = Path(str(dest)+'.CHECKSUM').read_text().split()
        assert file.lstrip('*') == name and digest == sha(dest.read_bytes())
        with ZipFile(dest) as handle:
            assert handle.namelist() == [name[:-4]+'.csv']
            with handle.open(handle.namelist()[0]) as stream:
                head = stream.read(1)
        df=pd.read_csv(dest,skiprows=int(not head.isdigit()),header=None)
        assert (df[4]>0).all() and (df[6]-df[0]==MIN-1).all() and df[0].is_unique
        assert df[0].between(utc(day),utc(day)+1440*MIN-1).all() and (df[0]%MIN==0).all()
        day_gaps = gaps[(gaps>=utc(day))&(gaps<utc(day)+1440*MIN)]
        missing = df[0].isin(day_gaps)
        fee_mark = (df[0]+MIN)%(480*MIN)==0
        rows.append(dict(day=day,url=url,sha256=digest,monthly_missing=len(day_gaps),
                         daily_rows=len(df),daily_found=int(missing.sum()),settlement_found=int((missing&fee_mark).sum())))
    result = pd.DataFrame(rows)
    print(result.drop(columns=['url','sha256']).to_string(index=False))
    result.to_csv(target,index=False,mode='x')


if __name__ == '__main__':
    assert __debug__
    run(*map(Path,sys.argv[1:]))
