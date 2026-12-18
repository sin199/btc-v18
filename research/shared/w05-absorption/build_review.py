"""Build one local, network-free review page from the W05 main ledger."""
import argparse
import json
from pathlib import Path
import subprocess
from market import np,pd,HERE,T,F,D,read_csv,bars,check
from predict import METHODS


def main(out):
    if out.exists():
        raise FileExistsError(out)
    check()
    subprocess.run(['sha256sum','--quiet','-c','SHA256SUMS'],cwd=HERE,check=True)
    alerts = read_csv(HERE/'results/alerts.csv.gz')
    summary = read_csv(HERE/'results/summary.csv')
    data = dict(start=T,bar=F,day=D)
    for k in ('bn','okx'):
        b = bars(k)
        z = alerts[(alerts.venue==k)&(alerts.phase=='main')]
        ids = sorted(set(z.i.tolist()))
        indices = {j:i for i,j in enumerate(ids)}
        candles = [[i,b[i+1,1],b[i+2,1],b[i+3,1],b[i+12,4],b[i,4]] for i in ids]
        methods = {}
        for m in METHODS:
            q = z[z.method==m]
            assert (np.diff(q.i)>6).all()
            methods[m] = [[indices[r.i],int(r.s),int(r.hit)+int(r.early)] for r in q.itertuples()]
            ref = summary[(summary.venue==k)&(summary.phase=='main')&(summary.side=='all')&(summary.method==m)].iloc[0]
            assert len(q)==ref.n and sum(q.early)==ref.early and sum(q.hit)==ref.hits
        data[k] = dict(prices=candles,events=int(ref.events),signals=methods)
    asset = (HERE/'template.html').read_text()
    assert asset.count('W05_JSON')==1
    encoded = json.dumps(data,separators=(',',':'),allow_nan=False)
    assert '<' not in encoded
    out.write_text(asset.replace('W05_JSON',encoded))
    assert out.stat().st_size<1000000


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    main(p.parse_args().output)
