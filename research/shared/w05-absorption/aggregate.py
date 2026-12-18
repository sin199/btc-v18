"""Rebuild the first 184 UTC days of OKX minute data from public archives."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import tempfile
import time

from download import digest,sources
from market import np,pd,HERE,D,F,T

HEADER = ['t','first','last','trades','o','h','l','c','sats','buy_sats','consecutive']


def aggregate(cache,exe,item):
    j,(label,url) = item
    zipfile = cache/(label+'.zip')
    for _ in range(60):
        if zipfile.exists():
            break
        time.sleep(1)
    source_hash = digest(zipfile)
    temp = cache/(label+'.csv.tmp')
    out = cache/(label+'.csv')
    # Regenerate every row on each run. The cached zip stays untouched.
    with subprocess.Popen(['unzip','-p',str(zipfile)],stdout=subprocess.PIPE) as unzip:
        with temp.open('wb') as fp:
            subprocess.run([str(exe)],stdin=unzip.stdout,stdout=fp,check=True)
        assert unzip.wait()==0
    temp.replace(out)
    z = pd.read_csv(out,names=HEADER)
    assert z.t.is_monotonic_increasing and z.t.is_unique
    expected = T+j*86400000-8*3600000
    assert z.t.min()>=expected and z.t.max()<expected+86400000
    return dict(label=label,url=url,bytes=zipfile.stat().st_size,sha256=source_hash,
                minutes=len(z),trades=z.trades.sum(),first_id=z['first'].iloc[0],last_id=z['last'].iloc[-1]),z


def main(cache,out):
    if out.exists() or not __debug__:
        raise RuntimeError('Use a new output path and enable assertions')
    manifest,frames = [],[]
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp)/'minute'
        subprocess.run(['g++','-std=c++17','-O3',str(HERE/'minute.cpp'),'-o',str(exe)],check=True)
        with ThreadPoolExecutor(2) as pool:
            for record,frame in pool.map(lambda item:aggregate(cache,exe,item),enumerate(sources())):
                manifest.append(record)
                frames.append(frame)
                if len(frames)%10==0:
                    print(len(frames),record['label'],flush=True)
    rows = pd.concat(frames,ignore_index=True)
    assert rows.t.is_monotonic_increasing and rows.t.is_unique and (rows.t%60000==0).all()
    selected = rows[(rows.t>=T)&(rows.t<T+184*D*F)]
    print('UTC minutes',len(selected),'trades',selected.trades.sum(),flush=True)
    out.mkdir(parents=True)
    pd.DataFrame(manifest).to_csv(out/'sources.csv',index=False)
    selected.to_csv(out/'minutes.csv.gz',index=False,float_format='%.12g',
                    compression=dict(method='gzip',mtime=0,compresslevel=5))


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cache',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    args = p.parse_args()
    main(args.cache,args.output)
