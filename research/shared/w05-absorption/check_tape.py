"""Check independent per-day buy/sell totals on one minute from every OKX archive."""
import argparse
import csv
from decimal import Decimal
import io
from pathlib import Path
from zipfile import ZipFile

from download import digest
from market import pd,D,T,F,read_csv


def sample(archive,minute):
    prices,ids = [],[]
    buys,sells = Decimal(0),Decimal(0)
    with ZipFile(archive) as z,z.open(z.namelist()[0]) as f:
        for row in csv.DictReader(io.TextIOWrapper(f,encoding='ascii')):
            ts = int(row['created_time'])
            if ts<minute:
                continue
            if ts>=minute+60000:
                break
            ids.append(int(row['trade_id']))
            prices.append(Decimal(row['price']))
            contracts = Decimal(row['size'])
            if row['side']=='buy':
                buys += contracts
            else:
                assert row['side']=='sell'
                sells += contracts
    assert len(ids)>0
    assert ids==list(range(ids[0],ids[-1]+1))
    return [ids[0],ids[-1],len(ids),prices[0],max(prices),min(prices),prices[-1],
            (buys+sells)*1000000,buys*1000000,1]


def main(folder,cache,out):
    if out.exists() or not __debug__:
        raise RuntimeError('Use a new path with assertions enabled')
    z = read_csv(folder/'minutes.csv.gz').set_index('t')
    sources = read_csv(folder/'sources.csv')
    assert len(sources)==185
    checks = []
    for j,r in enumerate(sources.itertuples()):
        f = cache/f'{r.label}.zip'
        assert f.stat().st_size==r.bytes and digest(f)==r.sha256
        start = max(T,T+(j*D-96)*F)
        mark = start+(1+17*j%19)*60000
        obs = sample(f,mark)
        actual = [Decimal(str(v)) for v in z.loc[mark].values]
        assert obs==actual,(r.label,obs,actual)
        checks.append(dict(label=r.label,t=mark,trades=obs[2],sats=int(obs[7]),buy_sats=int(obs[8])))
    pd.DataFrame(checks).to_csv(out,index=False)
    print('PASS',len(checks),'archives,',sum(c['trades'] for c in checks),'sample trades')


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('--cache',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    opts = p.parse_args()
    main(opts.folder,opts.cache,opts.output)
