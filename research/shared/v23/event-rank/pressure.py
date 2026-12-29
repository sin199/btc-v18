"""BTC taker-buy volume, keyed by the close of the original five-minute bar.

No imputation and no feature lag here. The consumer applies the publication
delay. Run 'fetch DIR' once, then 'verify DIR' offline using the raw pages.
"""
import argparse
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import time
from zipfile import ZipFile

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FIX = HERE.parent / "joint-target/inputs"
STEP = 300_000
ORIGIN = 1765843200000
START = 1797465600000  # 2026-12-17 UTC
END = START + 12*288*STEP
COLS = ["open", "high", "low", "close", "volume"]


def require(condition, why):
    if not condition:
        raise ValueError(why)


def _okx_archive(raw):
    """Prefix-only version of d4/fit_d4.archive, including the minute-ID seam."""
    n = len(raw)
    cut = min(n, 184*288)
    df = pd.read_csv(ROOT/"shared/w05-absorption/history/minutes.csv.gz",
                     nrows=cut*5, float_precision="round_trip")
    require(np.array_equal(df.t, ORIGIN + np.arange(cut*5)*60_000), "OKX minute clock")
    minutes = df[["trades","first","last","o","h","l","c","sats","buy_sats"]].to_numpy(float)
    minutes[:,7:9] /= 1e8
    if n > cut:
        with ZipFile(ROOT/"okx-minute.npz") as z, z.open("a.npy") as f:
            fmt = np.lib.format
            require(fmt.read_magic(f) == (1, 0), "OKX minute version")
            shape, fortran, dtype = fmt.read_array_header_1_0(f)
            require(shape == (52128, 5, 12) and not fortran and dtype == "<f8", "OKX archive")
            tail = np.frombuffer(f.read((n-cut)*5*12*8), dtype).reshape(n-cut,5,12)
        require(tail[0,0,1] == minutes[-1,2]+1, "OKX trade ID seam")
        minutes = np.vstack([minutes, tail[:,:,:9].reshape(-1,9)])
    count, first, last, o, h, l, c, v, buy = minutes.T
    good = np.isfinite(minutes).all(1) & (count>0) & (last-first+1 == count)
    good[1:] &= first[1:] == last[:-1]+1
    good[:cut*5] &= df.consecutive.to_numpy() == 1
    good &= (l>0) & (l<=np.minimum(o,c)) & (np.maximum(o,c)<=h) & (v>0) & (buy>=0) & (buy<=v)
    summary = np.column_stack([o[::5], h.reshape(n,5).max(1), l.reshape(n,5).min(1),
                               c[4::5], v.reshape(n,5).sum(1)])
    match = np.isclose(summary, raw[:,1:6], atol=1e-6, rtol=1e-7).all(1)
    return np.where(match & good.reshape(n,5).all(1), buy.reshape(n,5).sum(1), np.nan)


def _align(bars, ref, buy):
    prices = bars[COLS].to_numpy(float)
    require(np.array_equal(prices[:,:4], ref[:,:4]), "OHLC source mismatch")
    volume = prices[:,4]
    good = (volume == ref[:,4]) & (volume>0) & (buy>=0) & (buy<=volume+1e-8)
    return pd.Series(np.where(good, buy, np.nan), index=bars.index, name="buy")


def archive_buy(bars, venue):
    name, width = {"bn": ("binance.bin", 10), "okx": ("okx.bin", 9)}[venue]
    if bars.empty:
        return pd.Series(index=bars.index, name="buy", dtype=float)
    ix = ((bars.t.to_numpy()-ORIGIN)//STEP-1).astype(np.int64)
    require(ix.min()>=0 and ix.max()<365*288, "outside history")
    n = int(ix.max()+1)
    raw = np.fromfile(ROOT/name, "<f8", count=n*width).reshape(n,width)
    require(np.array_equal(raw[:,0], ORIGIN + np.arange(n)*STEP)
            and np.array_equal(raw[ix,0]+STEP, bars.t), "archive clock")
    buy = raw[:,7] if venue=="bn" else _okx_archive(raw)
    return _align(bars, raw[ix,1:6], buy[ix])


def _frozen(venue):
    require(venue in ("bn","okx"), "venue")
    b = pd.read_csv(FIX/f"{venue}.csv.gz", float_precision="round_trip").set_index("t")
    require(np.array_equal(b.index, np.arange(START+STEP, END+STEP, STEP)), "frozen clock")
    return b


def recent_buy(bars, venue, folder):
    b = _frozen(venue)
    flow = pd.read_csv(Path(folder)/f"{venue}.csv.gz", float_precision="round_trip")
    require(flow.t.is_unique and flow.t.isin(b.index).all(), "unexpected flow clock")
    buy = flow.set_index("t").buy.reindex(bars.t).to_numpy(float)
    return _align(bars, b.reindex(bars.t)[COLS].to_numpy(float), buy)


def _pages():
    src = pd.read_csv(FIX/"sources.csv")
    for row in src.itertuples():
        if row.url.startswith("https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=5m&"):
            yield row.file, row.url, row.raw_sha256
    for t in range(START, END, 96*STEP):
        url = ("https://www.okx.com/api/v5/rubik/stat/taker-volume-contract"
               f"?instId=BTC-USDT-SWAP&period=5m&begin={t-STEP}&end={t+96*STEP-1}&limit=100")
        yield f"raw/okx-{t}.json.gz", url, None


def _get(page, folder):
    name, url, cached = page
    if cached:
        raw = gzip.decompress((FIX/name).read_bytes())
    else:
        time.sleep(.75)
        raw = subprocess.check_output(["curl","-q","-fsS","--max-time","20","--retry","3",url])
    (folder/name).write_bytes(gzip.compress(raw,mtime=0))


def _rubik(row, volume):
    # BTC-USDT-SWAP contracts are 0.01 BTC. Same unit and tolerance as D4.
    pair = [Decimal(x) for x in row[1:]]
    require(all(x.is_finite() and 0<=x<10**12 for x in pair), "invalid contract volume")
    lots = [round(x,2) for x in pair]
    if any(abs(x-y)>=Decimal(".000001") for x,y in zip(pair,lots)):
        return np.nan
    if abs(sum(lots)/100 - Decimal(str(volume))) > Decimal("0.0000001"):
        return np.nan
    return float(lots[1]/100)


def collect(folder, fetch):
    pages = list(_pages())
    if fetch:
        (folder/"raw").mkdir(parents=True)
        for page in pages:
            _get(page, folder)

    def output(name, payload):
        if fetch:
            (folder/name).write_bytes(payload)
        else:
            stored = (folder/name).read_bytes()
            if name.endswith(".gz"):  # gzip headers differ across Python versions
                stored, payload = gzip.decompress(stored), gzip.decompress(payload)
            require(stored==payload, f"offline replay mismatch: {name}")

    sources = []
    rows = {"bn": {}, "okx": {}}
    for name, url, cached in pages:
        raw = gzip.decompress((folder/name).read_bytes())
        digest = sha256(raw).hexdigest()
        data = json.loads(raw)
        venue = "bn" if cached else "okx"
        if cached:
            require(cached==digest, "Binance candle digest")
        else:
            require(data["code"]=="0", f"Rubik {data.get('msg')}")
            data = data["data"]
        require(isinstance(data,list), "missing rows")
        sources.append(dict(file=name,url=url,rows=len(data),raw_sha256=digest))
        page_start = int(Path(name).name.split("-")[1].split(".")[0])
        for row in data:
            require(len(row)==(12 if cached else 3), "raw fields")
            op = int(row[0])
            size = len(data) if cached else 96
            require(op%STEP==0 and page_start<=op<page_start+size*STEP and START<=op<END,
                    "out-of-page timestamp")
            require(rows[venue].setdefault(op+STEP,row)==row, "conflicting source rows")
    output("sources.csv", pd.DataFrame(sources).to_csv(index=False).encode())

    for venue, lookup in rows.items():
        b = _frozen(venue)
        buy = pd.Series(np.nan, index=b.index, name="buy")
        for t,row in lookup.items():
            ref = b.loc[t]
            if venue=="bn":
                require(int(row[6])==t-1 and list(map(float,row[1:5]))==ref.iloc[:4].tolist(),
                        "Binance candle mismatch")
                if float(row[5])==ref.volume:
                    buy.at[t] = float(row[9])
            else:
                buy.at[t] = _rubik(row, ref.volume)
        buy = buy.where((buy>=0) & (buy<=b.volume+1e-8))
        output(f"{venue}.csv.gz", gzip.compress(buy.to_csv().encode(),mtime=0))
        readback = recent_buy(b.reset_index(), venue, folder)
        np.testing.assert_array_equal(readback, buy)
        print(venue, "raw",len(lookup), "matched",buy.count(), "missing",buy.isna().sum(),
              "first/last close",buy.first_valid_index(),buy.last_valid_index())
    files = sorted([p[0] for p in pages]+["sources.csv","bn.csv.gz","okx.csv.gz"])
    output("SHA256SUMS", "".join(f"{sha256((folder/f).read_bytes()).hexdigest()}  {f}\n"
                                 for f in files).encode())


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["fetch","verify"])
    parser.add_argument("folder",type=Path)
    args = parser.parse_args()
    collect(args.folder, args.action=="fetch")
