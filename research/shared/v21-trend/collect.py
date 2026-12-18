"""Build the BTCUSDT research tape from public, checksummed monthly archives."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
F, H = 300000, 3600000
FROM, FIRST, END = 1614556800000, 1640995200000, 1765843200000
URL = "https://data.binance.vision/data/"
ARCHIVES = {
    "5m": "futures/um/monthly/klines/BTCUSDT/5m/",
    "1h": "spot/monthly/klines/BTCUSDT/1h/",
    "fundingRate": "futures/um/monthly/fundingRate/BTCUSDT/",
}


def get(cache, key, url):
    path = cache / key
    if not path.is_file():
        raw = subprocess.check_output(["curl", "-fsSL", "--retry", "3", "--max-time", "45", url])
        path.write_bytes(raw)
    return path.read_bytes()


def fetch(task):
    cache, name, month = task
    file = f"BTCUSDT-{name}-{month}.zip"
    url = URL+ARCHIVES[name]+file
    digest = get(cache, file+".CHECKSUM", url+".CHECKSUM").decode().split()[0]
    data = get(cache, file, url)
    assert sha256(data).hexdigest()==digest, file
    with ZipFile(BytesIO(data)) as z:
        assert len(z.namelist()) == 1
        table = pd.read_csv(z.open(z.namelist()[0]), header=None, dtype=str)
    if not table.iat[0,0].isdigit():
        table = table.iloc[1:]
    a = table.to_numpy(float)
    if name == "fundingRate":
        assert (a[:,1]==8).all()
        df = pd.DataFrame(a[:,[0,2]], columns=["t","rate"])
    else:
        step = F if name=="5m" else H
        scale = 1000 if a[0,0]>1e14 else 1
        valid = (a[:,6]==a[:,0]+step*scale-1) & (a[:,0]%(step*scale)==0)
        if name=="1h":
            # Invalid or partial spot hours do not participate in confirmation.
            a = a[valid]
        else:
            assert valid.all(), file
        a[:,0] /= scale
        df = pd.DataFrame(a[:,[0,1,2,3,4,5,9]], columns=list("tohlcv")+["buy"])
        assert ((df.buy>=0)&(df.v>=df.buy)).all()
        assert ((df.l<=df[["o","c"]].min(axis=1))&(df.h>=df[["o","c"]].max(axis=1))).all()
    df.t = df.t.astype("int64")
    return name, df, dict(url=url,sha256=digest,rows=len(df))


def download(cache):
    cache.mkdir(exist_ok=True,parents=True)
    tasks = [(cache,name,month) for name in ARCHIVES
             for month in pd.period_range("2022-01" if name=="fundingRate" else "2021-03",
                                          "2025-12",freq="M")]
    data = {name:[] for name in ARCHIVES}
    sources = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for name, table, source in pool.map(fetch,tasks):
            data[name].append(table)
            sources.append(source)
    return {k:pd.concat(v,ignore_index=True) for k,v in data.items()},sources


def public(cache, sources, key, route):
    url = "https://fapi.binance.com/fapi/v1/" + route
    raw = get(cache, key+".json", url)
    rows = json.loads(raw)
    assert isinstance(rows, list) and rows
    sources.append(dict(url=url,sha256=sha256(raw).hexdigest(),rows=len(rows)))
    return rows


def compare_w11(cache, sources, bars):
    base = HERE.parent/"w11-expansion/inputs"
    fixes = pd.read_csv(base/"changes.csv",float_precision="round_trip")
    for r in fixes.query('chosen=="api"').itertuples():
        row = public(cache,sources,f"change-{r.t}",
                     f"klines?symbol=BTCUSDT&interval=5m&startTime={r.t}&limit=1")[0]
        assert row[0]==r.t
        np.testing.assert_array_equal(bars.loc[r.t,list("ohlcv")],
            [r.archive_o,r.archive_h,r.archive_l,r.archive_c,r.archive_v])
        bars.loc[r.t] = list(map(float,row[1:6]))+[float(row[9])]
    ref = pd.read_csv(base/"earlier.csv.gz",float_precision="round_trip").query("venue=='bn'")
    np.testing.assert_allclose(bars.loc[ref.t,list("ohlcv")].values,ref[list("ohlcv")].values,
                               atol=1e-8,rtol=0)
    assert bars.buy.between(0,bars.v).all()


def funding(cache, sources, archive):
    rows = []
    for t in range(FIRST,END,8*H*900):
        hi = min(t+8*H*900,END)
        rows += public(cache,sources,f"fund-{t}",
            f"fundingRate?symbol=BTCUSDT&startTime={t-60000}&endTime={hi-60001}&limit=1000")
    grid = np.arange(FIRST,END,8*H)
    api = pd.DataFrame(rows)
    assert (api.symbol=="BTCUSDT").all() and len(api)==len(grid)
    assert np.max(abs(api.fundingTime-grid))<60000
    ar = archive[archive.t<END-60000]
    assert np.max(abs(ar.t.to_numpy()-grid))<60000
    np.testing.assert_allclose(ar.rate,api.fundingRate.astype(float),atol=1e-12,rtol=0)
    return pd.DataFrame(dict(t=grid,rate=ar.rate.to_numpy(),
        mark=pd.to_numeric(api.markPrice.replace("",np.nan))))


def build(cache,out,data,sources):
    bars = data["5m"].set_index("t").loc[FROM:END-F]
    np.testing.assert_array_equal(bars.index,np.arange(FROM,END,F))
    compare_w11(cache,sources,bars)
    spot = data["1h"].set_index("t").loc[FROM:END-H]
    assert spot.index.is_monotonic_increasing and spot.index.is_unique
    assert (spot.index%H==0).all()
    spot = spot.reindex(np.arange(FROM,END,H))
    fees = funding(cache,sources,data["fundingRate"])
    # Anchor inputs from the archived V16 study. The four-hour and daily bars
    # themselves are reconstructed from the research repository's five-minute file.
    ref = "24c949d38e00ae6fd6a97fd3a777c15f384f30eb:versions/v16/study/spot.json"
    anchor = np.array(json.loads(subprocess.check_output(["git","show",ref],cwd=HERE)))
    np.testing.assert_array_equal(anchor[:,0],END+np.arange(8760)*H)
    out.mkdir(parents=True)
    np.savez_compressed(out/"candles.npz",perp=bars.values,
                        spot=spot[["v","buy"]].values,anchor=anchor[:,[5,7]])
    fees.to_csv(out/"funding.csv",index=False)
    pd.DataFrame(sources).to_csv(out/"sources.csv",index=False)
    issues = []
    for name,table in [("perp",bars),("spot",spot)]:
        for t,v in table.v[~(table.v>0)].items():
            issues.append([name,t,"missing" if pd.isna(v) else "zero"])
    pd.DataFrame(issues,columns=["source","t","issue"]).to_csv(out/"issues.csv",index=False)
    print("bars",len(bars),"spot",len(spot),"issues",len(issues),"missing marks",fees.mark.isna().sum())


if __name__=="__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--cache",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    args = cli.parse_args()
    build(args.cache,args.output,*download(args.cache))
