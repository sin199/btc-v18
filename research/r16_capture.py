"""Public research data only. No credentials, account endpoints, orders or deployment."""
from __future__ import annotations

import argparse
import asyncio
import csv
import fcntl
import gzip
import hashlib
import io
import json
import math
import os
import re
import sys
import subprocess
import threading
import time
import uuid
import urllib.parse
import zipfile
from collections import defaultdict
from decimal import Decimal
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

import numpy as np

F = 300_000
M = 60_000
DAY = 86_400_000
T = 1765843200000
ARCHIVE_END = T + 365 * DAY
BN = "https://fapi.binance.com"
OK = "https://www.okx.com"
VISION = "https://data.binance.vision/data/futures/um/daily"
OKCDN = "https://static.okx.com/cdn/okex/traderecords/trades/daily"
INST = "BTC-USDT-SWAP"
WS = "wss://ws.okx.com:8443/ws/v5/business"
MICRO = "oi,accounts,top,bid,ask,bid1,ask1,delay,n".split(",")
DEPTH = "bid0,ask0,n0,sec0,bid1,ask1,n1,sec1".split(",")
NAN = float("nan")
# Conservative declared settings: no interpolation; 30s snapshots, complete
# 0.2% and 1% bands; clock bound 1s; 90s deadline; 12 active-flow rows.
CLOCK_BOUND = 1000


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def now():
    return time.time_ns() // 1_000_000


def utc_day(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).date().isoformat()


def millis(s):
    t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    require(t.utcoffset() == timedelta(0), "UTC timestamp required")
    return int(t.timestamp() * 1000)


def bar_of(ms):
    return int(ms) // F * F


def digest(p):
    with Path(p).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def encode(x):
    return json.dumps(x, separators=(",", ":"), allow_nan=False).encode()


def exclusive(path, data):
    """Atomic no-clobber publication, including fsync of containing directory."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.parent / ("." + uuid.uuid4().hex + ".tmp")
    try:
        with temp.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.link(temp, path)
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        temp.unlink(missing_ok=True)


class Store:
    """Immutable receipts partitioned by actual write UTC day, NOT event day.

    One writer across live capture, recovery and sealing. Existing days never
    reopened; recovered historical rows go in today's receipt partition.
    """
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.mutex = threading.RLock()
        self.sealing = set()
        self.lock = (self.root / ".writer.lock").open("a")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            self.lock.close()
            raise

    def close(self):
        self.lock.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def directory(self, stamp):
        d = self.root / "raw" / utc_day(stamp)
        require(d not in self.sealing and not (d / "manifest.json").exists(), f"sealed receipt day: {d}")
        return d

    def put(self, kind, t, source, data, *, received=None):
        with self.mutex:
            written = now()
            received = written if received is None else int(received)
            require(received <= written, "receiver clock moved backward")
            d = self.directory(written)
            p = d / f"{kind}--{t}--{uuid.uuid4().hex}.json.gz"
            exclusive(p, gzip.compress(encode(dict(kind=kind, open_ms=t, source=source,
                                                   received_ms=received, written_ms=written,
                                                   data=data)), compresslevel=3))
            return p

    def binary(self, name, url, body, received, publisher_sha=None):
        with self.mutex:
            d = self.directory(now())
            p = d / f"artifact--{uuid.uuid4().hex}--{name}"
            exclusive(p, body)
            self.put("artifact", 0, url, dict(path=p.name, day=d.name, sha256=digest(p),
                                             publisher_sha256=publisher_sha), received=received)
            return p

    def seal(self):
        raw = self.root / "raw"
        with self.mutex:
            candidates = [d for d in sorted(raw.glob("*")) if d.is_dir()
                          and d.name < utc_day(now()) and not (d/"manifest.json").exists()
                          and d not in self.sealing]
            self.sealing.update(candidates)
        for d in candidates:
            try:
                require(not list(d.glob(".*.tmp")), f"unfinished write in {d}; audit first")
                files = {p.name: digest(p) for p in sorted(d.iterdir()) if p.is_file()}
                doc = dict(version=1, receipt_day=d.name, sealed_ms=now(), files=files)
                p = d / "manifest.json"
                exclusive(p, encode(doc) + b"\n")
                print(f"ANCHOR {d.name} {digest(p)} {p}", flush=True)
            finally:
                with self.mutex:
                    self.sealing.discard(d)


def verify_days(root, anchors):
    """Require caller's externally recorded hash mapping, not self-generated anchors."""
    expected = json.loads(Path(anchors).read_text())
    raw = Path(root) / "raw"
    dirs = sorted(x for x in raw.iterdir() if x.is_dir())
    require(set(expected) == {d.name for d in dirs}, "missing/extra receipt day anchor")
    out = defaultdict(list)
    for d in dirs:
        p = d / "manifest.json"
        require(p.is_file() and digest(p) == expected[d.name], f"unsealed/unanchored {d}")
        doc = json.loads(p.read_bytes())
        require(doc["receipt_day"] == d.name and utc_day(doc["sealed_ms"]) > d.name,
                "manifest chronology")
        files = doc["files"]
        require(set(files) == {x.name for x in d.iterdir() if x.name != p.name},
                f"file list changed {d}")
        for n, h in files.items():
            require(Path(n).name == n and not (d/n).is_symlink() and (d/n).is_file()
                    and digest(d / n) == h, f"changed file {d/n}")
            if n.endswith(".json.gz"):
                kind, t, _ = n.split("--", 2)
                out[kind, int(t)].append(d / n)
            elif n.startswith("artifact--"):
                # keyed by unique filename; all bytes already SHA-verified
                out["artifact-hash", n].append(h)
    out["verified-index",0]=[True]
    return out


def records(index, kind, t):
    for p in index.get((kind, t), ()):
        with gzip.open(p, "rt", encoding="utf8") as f:
            r = json.load(f)
        require(r["kind"] == kind and r["open_ms"] == t
                and r["received_ms"] <= r["written_ms"]
                and utc_day(r["written_ms"]) == p.parent.name, f"bad record {p}")
        data=r["data"]
        if isinstance(data,dict) and "artifact" in data and ("artifact-hash",data["artifact"]) in index:
            require(index["artifact-hash",data["artifact"]]==[data["artifact_sha256"]],
                    f"archive link mismatch {p}")
        elif isinstance(data,dict) and "artifact" in data:
            # Local monitor uses unsealed inputs only. Final receipt index
            # always includes the verified raw artifact entries.
            require(("verified-index",0) not in index,f"missing artifact {p}")
        yield r


def request(url, params=None, timeout=12):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    # curl is the explicit public-data transport. Standard TLS verification;
    # no credentials, proxy override, region bypass or automatic alternate host.
    result = subprocess.run(["curl","--fail","--silent","--show-error",
                             "--max-time",str(timeout),url],
                            stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                            timeout=timeout+5,check=True)
    return url,result.stdout,now()


def rest(store, kind, t, base, path, params):
    url, raw, stamp = request(base + path, params)
    # Keep exact JSON text as received, including error responses with HTTP 200.
    body = raw.decode("utf8")
    store.put(kind, t, url, body, received=stamp)
    return json.loads(body)


def rows(r):
    x = json.loads(r["data"]) if isinstance(r["data"], str) else r["data"]
    if isinstance(x, dict):
        if "rows" in x:
            return x["rows"]
        require(x.get("code") == "0", "exchange error")
        return x["data"]
    return x


def finite_positive(x):
    return all(math.isfinite(float(a)) and float(a) > 0 for a in x)


def bn_kline(x, t, step):
    require(len(x) >= 11 and int(x[0]) == t and int(x[6]) == t + step - 1,
            "BN kline axis/close")
    z = [float(x[j]) for j in [0,1,2,3,4,5,7,9]]
    require(finite_positive(z[1:5]) and all(math.isfinite(x) and x>=0 for x in z[5:])
            and (step==M or z[5]>0 and z[6]>0) and 0 <= z[7] <= z[5]
            and z[2] >= max(z[1],z[4]) and z[3] <= min(z[1],z[4]), "BN OHLCV")
    return z


def exact(r, t, step=F, okx=False):
    q = [x for x in rows(r) if int(x[0]) == t]
    require(len(q) == 1 and r["received_ms"] >= t+step, "missing/unfinished candle")
    x = q[0]
    if okx:
        require(str(x[-1]) == "1", "OKX candle not confirmed")
    else:
        require(int(x[6]) == t+step-1, "BN candle not closed")
    return x


def earliest(index, kind, t, parser, required=True):
    choices = []
    for r in records(index, kind, t):
        try:
            value = parser(r)
            choices.append((r["received_ms"], value))
        except (ValueError, KeyError, IndexError, TypeError):
            continue
    if not choices:
        if required:
            raise ValueError(f"missing valid {kind} at {t}")
        return None, None
    choices.sort(key=lambda x: x[0])
    value = choices[0][1]
    for _, v in choices[1:]:
        require(np.array_equal(value, v, equal_nan=True), f"conflicting {kind} at {t}")
    return value, choices[0][0]


def bn_base(index, t):
    b, at = earliest(index,"bn-5m",t,lambda r: np.array(bn_kline(exact(r,t),t,F)))
    def minutes(r):
        return np.array([bn_kline(exact(r,t+j*M,M),t+j*M,M) for j in range(5)])
    m, mt = earliest(index,"bn-1m",t,minutes)
    require(np.allclose(m[:,5].sum(),b[5]) and np.allclose(m[:,7].sum(),b[7])
            and m[-1,4]==b[4] and m[0,1]==b[1] and m[:,2].max()==b[2]
            and m[:,3].min()==b[3] and np.allclose(m[:,6].sum(),b[6]), "BN minutes mismatch")
    ix, it = earliest(index,"bn-index",t,lambda r: float(exact(r,t)[4]))
    mk, kt = earliest(index,"bn-mark",t,lambda r: float(exact(r,t)[4]))
    require(finite_positive([ix,mk]), "BN index/mark")
    return np.r_[b,ix,mk], m[:,[5,7,4]].T, max(at,it,kt), (mt if (m[:,5]>0).all() else None)


def okx_base(index,t):
    def candle(r):
        x=exact(r,t,okx=True)
        require(len(x)==9,"OKX candle schema")
        v=np.array([float(x[j]) for j in [0,1,2,3,4,6,7]])
        require(finite_positive(v[1:]) and v[2]>=max(v[1],v[4]) and
                v[3]<=min(v[1],v[4]), "OKX OHLCV")
        return v
    b, at = earliest(index,"okx-5m",t,candle)
    ix, it = earliest(index,"okx-index",t,lambda r: float(exact(r,t,okx=True)[4]))
    mk, kt = earliest(index,"okx-mark",t,lambda r: float(exact(r,t,okx=True)[4]))
    require(finite_positive([ix,mk]), "OKX index/mark")
    return np.r_[b,ix,mk], max(at,it,kt)


def snapshot_bands(raw):
    """BTC counts, both sides, ±0.2%, ±1% from the actual best-mid.
    Never extrapolate a truncated 1000-level snapshot.
    """
    b, a = (np.asarray(raw[k], float) for k in ("bids","asks"))
    require(b.ndim==a.ndim==2 and b.shape[1]==a.shape[1]==2
            and len(b)>0 and len(a)>0 and finite_positive(b.ravel())
            and finite_positive(a.ravel()) and (np.diff(b[:,0])<0).all()
            and (np.diff(a[:,0])>0).all() and b[0,0]<a[0,0], "invalid book")
    mid=(b[0,0]+a[0,0])/2
    require(b[-1,0]<=mid*.99 and a[-1,0]>=mid*1.01, "truncated ±1% depth")
    return [float(b[b[:,0]>=mid*(1-p),1].sum()) for p in (.002,.01)] + [
            float(a[a[:,0]<=mid*(1+p),1].sum()) for p in (.002,.01)]


def depth_aggregate(samples,t,strict=True):
    """Each sample is (event_ms, bid .2%, bid 1%, ask .2%, ask 1%)."""
    by={}
    for x in samples:
        ts=int(x[0])
        require(t<=ts<t+F and finite_positive(x[1:]), "bad depth sample")
        if ts in by:
            require(by[ts]==tuple(x[1:]), "conflicting depth timestamp")
        by[ts]=tuple(x[1:])
    s=sorted(by)
    require(s,"no complete depth bands")
    # The original publisher archive can contain partial bars (preserve the
    # observed samples and missing windows). Preregistered live snapshots are
    # stricter: exactly one sample in each observed 30s slot, never forward fill.
    if strict:
        require(len(s)==10 and [(x-t)//30000 for x in s]==list(range(10)),
                "incomplete depth sampling")
    early=[x for x in s if x-t<90000]
    late=[x for x in s if 210000<=x-t<=295000]
    if strict:
        require(len(early)==len(late)==3, "missing depth windows")
    v=np.asarray([by[x] for x in s])
    m=np.median(v,axis=0)
    micro=[NAN,NAN,NAN,m[0],m[2],m[1],m[3],(t+F-max(s))/1000,len(s)]
    depth=[]
    for window in (early,late):
        if not window:
            depth.extend([NAN,NAN,NAN,NAN])
            continue
        q=np.asarray([by[x] for x in window])
        depth.extend([median(q[:,0]),median(q[:,2]),len(q),(max(window)-t)/1000])
    return np.array(micro), np.array(depth)


def book_archive(records_, t):
    by=defaultdict(dict)
    receipt=0
    for r in records_:
        receipt=max(receipt,r["received_ms"])
        for x in r["data"]["rows"]:
            ts=millis(x["timestamp"].replace(" ","T")+"Z")
            p=float(x["percentage"])
            if p in (-.2,-1.,.2,1.):
                v=float(x["depth"])
                require(p not in by[ts] or by[ts][p]==v, "conflicting archive depth band")
                by[ts][p]=v
    samples=[[ts,*[v[p] for p in (-.2,-1.,.2,1.)]] for ts,v in by.items()
             if set(v)=={-.2,-1.,.2,1.}]
    return (*depth_aggregate(samples,t,False),receipt)


def book_live(records_,t):
    # Exact raw snapshots at 30s cadence; if archive equivalence is not
    # pre-approved, converter never uses these for an eligible ready_ms.
    samples=[]
    receipt=0
    for r in records_:
        x=json.loads(r["data"])
        ts=int(x["T"])
        # Use matching engine timestamp, not request/receipt time.
        if not (t<=ts<t+F and 0<=r["received_ms"]-ts<=5000):
            continue
        try:
            bands=snapshot_bands(x)
        except ValueError:
            continue
        samples.append([ts,*bands])
        receipt=max(receipt,r["received_ms"])
    return (*depth_aggregate(samples,t),receipt)


def books(index,t,allow_live):
    choices=[]
    for mode, fn in (("archive",book_archive),("live",book_live)):
        rr=list(records(index,"bn-depth-"+mode,t))
        if not rr:
            continue
        try:
            m,d,stamp=fn(rr,t)
            choices.append((m,d,stamp,mode))
        except (ValueError, KeyError, TypeError, IndexError):
            continue
    # Preserve prospectively available live inputs if preregistered; never
    # replace a timely input after seeing results. Otherwise archive only.
    for mode in (("live","archive") if allow_live else ("archive",)):
        for m,d,stamp,source in choices:
            if mode==source:
                return m,d,(stamp if np.isfinite(m[3:]).all() and np.isfinite(d).all() else None)
    return np.full(9,NAN),np.full(8,NAN),None


def metrics(index,t,m):
    # These three fields are not consumed by simulate.factors. Archive parity
    # confirmed against frozen rows: top is position ratio, not account ratio.
    for r in records(index,"bn-metrics",t):
        for x in r["data"]["rows"]:
            if x["symbol"]=="BTCUSDT" and millis(x["create_time"].replace(" ","T")+"Z")==t:
                m[:3]=[float(x["sum_open_interest"]),
                       float(x["count_long_short_ratio"]),
                       float(x["sum_toptrader_long_short_ratio"])]
                return
    for j,kind,key in ((0,"bn-oi","sumOpenInterest"),
                       (1,"bn-accounts","longShortRatio"),
                       (2,"bn-top","longShortRatio")):
        for r in records(index,kind,t):
            try:
                for x in rows(r):
                    if x["symbol"]=="BTCUSDT" and int(x["timestamp"])==t:
                        v=float(x[key])
                        if math.isfinite(v) and v>0:
                            m[j]=v
            except (ValueError,KeyError,TypeError):
                continue


def trade_tuple(x):
    require(x["instId"]==INST and str(x["source"]) in ("0","1")
            and x["side"] in ("buy","sell"), "wrong OKX trade/source")
    i,ts=int(x["tradeId"]),int(x["ts"])
    p,q=float(x["px"]),float(x["sz"])
    require(0<i<2**53 and finite_positive([p,q]), "bad OKX trade")
    # Independently verify using instrument contract metadata before capture;
    # 0.01 BTC per contract, no notional approximation.
    return i,ts,p,float(Decimal(str(x["sz"]))*Decimal("0.01")),x["side"],str(x["source"])


def aggregate_trades(trades,t,b):
    """Unaggregated trades only; duplicate identical IDs ignored, conflict fails."""
    seen={}
    for x in trades:
        y=trade_tuple(x)
        if not t<=y[1]<t+F:
            continue
        require(y[0] not in seen or seen[y[0]]==y, "conflicting trade ID")
        seen[y[0]]=y
    ids=sorted(seen)
    require(ids and ids[-1]-ids[0]+1==len(ids),"OKX trade ID gap")
    ordered=[seen[i] for i in ids]
    require(all(x[1]<=y[1] for x,y in zip(ordered,ordered[1:])), "OKX ID/time order")
    groups=[[] for _ in range(5)]
    for x in ordered:
        groups[(x[1]-t)//M].append(x)
    result=[]
    for g in groups:
        require(g,"missing OKX minute")
        p=[x[2] for x in g]
        q=[x[3] for x in g]
        result.append([len(g),g[0][0],g[-1][0],p[0],max(p),min(p),p[-1],
                       math.fsum(q),math.fsum(x[3] for x in g if x[4]=="buy"),
                       math.fsum(x[3] for x in g if x[4]=="buy" and x[3]>=1),
                       math.fsum(x[3] for x in g if x[4]=="sell" and x[3]>=1),
                       math.fsum(x[3] for x in g if x[5]!="0")])
    a=np.asarray(result)
    require(a[0,3]==b[1] and a[:,4].max()==b[2] and a[:,5].min()==b[3] and
            a[-1,6]==b[4] and np.isclose(a[:,7].sum(),b[5],rtol=1e-7,atol=1e-6),
            "OKX minute/candle mismatch")
    return a


def okx_trades(index,t,b):
    candidates=[]
    live=list(records(index,"okx-trades-live",t))
    recovery=list(records(index,"okx-trades-recovery",t))
    archive=list(records(index,"okx-trades-archive",t))
    for mode, rec in (("live",live),("recovered",live+recovery),("archive",archive)):
        if not rec or mode=="recovered" and not recovery:
            continue
        try:
            trades=[]
            receipts={}
            def include(data,stamp):
                for x in data:
                    if t<=int(x["ts"])<t+F:
                        i=int(x["tradeId"])
                        receipts[i]=min(receipts.get(i,stamp),stamp)
                        trades.append(x)
            for r in rec:
                if r["kind"]=="okx-trades-live":
                    for frame in r["data"]:
                        obj=json.loads(frame["text"])
                        require(obj["arg"]=={"channel":"trades-all","instId":INST},
                                "not raw trades-all channel")
                        require(frame["received_ms"]<=r["received_ms"],"bad frame receipt")
                        include(obj["data"],frame["received_ms"])
                elif r["kind"]=="okx-trades-recovery":
                    include(rows(r),r["received_ms"])
                else:
                    include(r["data"]["rows"],r["received_ms"])
            a=aggregate_trades(trades,t,b)
            candidates.append((a,max(receipts.values())))
        except (ValueError, KeyError, TypeError, IndexError):
            continue
    if not candidates:
        return np.full((5,12),NAN),None
    a, stamp=min(candidates,key=lambda x:x[1])
    for aa,_ in candidates:
        require(np.array_equal(a[:,:7],aa[:,:7]) and
                np.allclose(a[:,7:],aa[:,7:],rtol=1e-10,atol=1e-8),
                "OKX archive/live disagreement")
    return a,stamp


def clock_ok(index,venue,t):
    valid=[]
    for r in records(index,venue+"-clock",t):
        try:
            x=r["data"]
            raw=json.loads(x["raw"])
            server=int(raw["serverTime"] if venue=="bn" else raw["data"][0]["ts"])
            after=r["received_ms"]
            rtt=after-int(x["before"])
            offset=server-(after+int(x["before"]))/2
            if (0<=rtt<=CLOCK_BOUND and abs(offset)+rtt/2<=CLOCK_BOUND
                    and t+F<=after<=t+F+90000 and x["server"]==server
                    and x["rtt"]==rtt and x["offset"]==offset):
                valid.append(after)
        except (ValueError,KeyError,IndexError,TypeError):
            continue
    return min(valid) if valid else None


def ready(open_ms, dependencies, clock):
    if clock is None or any(x is None for x in dependencies):
        return None
    # Conservative bound includes possible 1s local clock error.
    return max(open_ms+F, max([clock,*dependencies])+CLOCK_BOUND)


def convert(root,anchors,start,output,allow_live,*,sample_days=90,policy_sha=None):
    require(start>=ARCHIVE_END and start%DAY==0,"start must be future protocol UTC zero")
    stop=start+sample_days*DAY
    count=(stop+12*F-ARCHIVE_END)//F
    require(now()>=stop+12*F,"sample/tail not mature")
    index=verify_days(root,anchors)
    output=Path(output)
    require(not output.exists(),"output already exists")
    # Build privately, then rename, never overwrite existing data.
    tmp=output.parent/("."+output.name+"-"+uuid.uuid4().hex)
    tmp.mkdir(parents=True)
    bn=[];ok=[];mins=[];okmins=[];mic=[];dep=[];cap=[]
    bn_flow=[];ok_flow=[];book_times=[]
    last_bn_base=last_ok_base=ARCHIVE_END
    prev_ok_id=None
    instrument_times=[]
    for r in records(index,"okx-instrument",0):
        try:
            q=rows(r)
            require(len(q)==1 and q[0]["instId"]==INST and q[0]["ctValCcy"]=="BTC"
                    and float(q[0]["ctVal"])==.01 and float(q[0]["ctMult"])==1
                    and q[0]["ctType"]=="linear","OKX instrument")
            instrument_times.append(r["received_ms"])
        except (ValueError,KeyError,IndexError,TypeError):
            raise ValueError("OKX instrument contract metadata mismatch")
    require(instrument_times,"no verified OKX contract metadata")
    try:
        for t in range(ARCHIVE_END,stop+12*F,F):
            b,m,bt,mt=bn_base(index,t)
            o,ot=okx_base(index,t)
            a,at=okx_trades(index,t,o)
            micro,depth,dt=books(index,t,allow_live)
            metrics(index,t,micro)
            # Strict cross-bar IDs: also invalidate the succeeding row where
            # an otherwise valid minute sequence has a discontinuous boundary.
            if np.isfinite(a).all():
                current_id=a[-1,2]
                if prev_ok_id is not None and a[0,1]!=prev_ok_id+1:
                    a[:]=NAN;at=None
                prev_ok_id=current_id
            else:
                prev_ok_id=None
            bn.append(b);ok.append(o);mins.append(m);okmins.append(a)
            mic.append(micro);dep.append(depth)
            bn_flow.append(mt);ok_flow.append(at);book_times.append(dt)
            last_bn_base=max(last_bn_base,bt)
            last_ok_base=max(last_ok_base,ot)
            if start<=t<stop:
                # Price features have backward-only 21-day seasonal volume,
                # EMA and other windows; require all bridge base bars received.
                # At boundary use frozen archive provenance for older inputs.
                lagbook=book_times[-4] if len(book_times)>=4 else ARCHIVE_END
                for k, deps in (("bn",[last_bn_base,*bn_flow[-12:],dt,lagbook]),
                                ("okx",[last_ok_base,*ok_flow[-12:],
                                         min((x for x in instrument_times
                                              if t-DAY<=x<=t+F+90000),default=None)])):
                    r=ready(t,deps,clock_ok(index,k,t))
                    cap.append([k,t,r if r is not None else ""])
        require(len(bn)==count,"unexpected count")
        np.asarray(bn,dtype="<f8").tofile(tmp/"binance.bin")
        np.asarray(ok,dtype="<f8").tofile(tmp/"okx.bin")
        z=np.asarray(mins)
        np.savez(tmp/"minute.npz",v=z[:,0],buy=z[:,1],c=z[:,2])
        np.savez(tmp/"okx-minute.npz",a=np.asarray(okmins))
        for name, header, data in (("micro.csv",MICRO,mic),("depth.csv",DEPTH,dep),
                                   ("capture.csv",["venue","open_ms","ready_ms"],cap)):
            with (tmp/name).open("x",newline="") as f:
                w=csv.writer(f);w.writerow(header)
                w.writerows([[("" if isinstance(x,(float,np.floating)) and np.isnan(x) else x)
                              for x in row] for row in data])
        report={"start_ms":start,"end_ms":stop,"count":count,"raw_anchors_sha256":digest(anchors),
                "live_depth_preregistered":allow_live,"collector_policy_sha256":policy_sha,
                "timely":{k:sum(row[0]==k and row[2]!="" and row[2]<=row[1]+F+90000
                                for row in cap) for k in ("bn","okx")},
                "files":{p.name:digest(p) for p in tmp.iterdir()}}
        exclusive(tmp/"conversion.json",encode(report)+b"\n")
        require(not output.exists(),"output appeared during conversion")
        os.rename(tmp,output)
        print(json.dumps(report,indent=2))
    except BaseException:
        import shutil
        shutil.rmtree(tmp)
        raise


def clock_check(store,venue,t):
    before=now()
    if venue=="bn":
        url,body,after=request(BN+"/fapi/v1/time")
        server=int(json.loads(body)["serverTime"])
    else:
        url,body,after=request(OK+"/api/v5/public/time")
        server=int(json.loads(body)["data"][0]["ts"])
    store.put(venue+"-clock",t,url,dict(raw=body.decode(),before=before,
              server=server,rtt=after-before,offset=server-(before+after)/2),
              received=after)


def instrument(store):
    x=rest(store,"okx-instrument",0,OK,"/api/v5/public/instruments",
           {"instType":"SWAP","instId":INST})
    a=[r for r in x["data"] if r["instId"]==INST]
    require(len(a)==1 and a[0]["ctValCcy"]=="BTC" and float(a[0]["ctVal"])==.01
            and float(a[0]["ctMult"])==1 and a[0]["ctType"]=="linear",
            "OKX contract multiplier changed; stop and review")


def fetch_bars(store,venue,t,clock=False):
    require(t%F==0 and t>=ARCHIVE_END and now()>=t+F, "only closed bars")
    if venue=="bn":
        for kind,path,interval,key,lim in (
            ("bn-5m","/fapi/v1/klines","5m","symbol",1),
            ("bn-1m","/fapi/v1/klines","1m","symbol",5),
            ("bn-index","/fapi/v1/indexPriceKlines","5m","pair",1),
            ("bn-mark","/fapi/v1/markPriceKlines","5m","symbol",1)):
            rest(store,kind,t,BN,path,{key:"BTCUSDT","interval":interval,
                 "startTime":t,"endTime":t+F-1,"limit":lim})
    else:
        for kind,path,inst in (
            ("okx-5m","/api/v5/market/history-candles",INST),
            ("okx-index","/api/v5/market/history-index-candles","BTC-USDT"),
            ("okx-mark","/api/v5/market/history-mark-price-candles",INST)):
            rest(store,kind,t,OK,path,{"instId":inst,"bar":"5m","after":t+F,"limit":1})
    if clock:
        clock_check(store,venue,t)


def log(store,event,detail):
    store.put("event",bar_of(now()),"collector",dict(event=event,detail=str(detail)))
    print(f"{utc_day(now())} {event}: {detail}",file=sys.stderr,flush=True)


async def sleep_until(t):
    while now()<t:
        await asyncio.sleep(min(1,(t-now())/1000))


async def bar_worker(store,venue,until):
    # Retry exact time keys; live readiness derives from true receipt, not retry target.
    next_t=max(ARCHIVE_END,bar_of(now())-F)
    metadata_day=None
    while next_t<until:
        await sleep_until(next_t+F+1000)
        if venue=="okx" and utc_day(now())!=metadata_day:
            await asyncio.to_thread(instrument,store)
            metadata_day=utc_day(now())
        for trial in range(3):
            try:
                await asyncio.to_thread(fetch_bars,store,venue,next_t,True)
                # Check local persisted responses, not merely HTTP success.
                ix=local_index(store.root,next_t,True)
                (bn_base if venue=="bn" else okx_base)(ix,next_t)
                break
            except Exception as e:
                log(store,venue+"-bar-retry",f"{next_t} attempt {trial+1}: {e}")
                await asyncio.sleep(2**trial)
        next_t+=F


def range_index(root,begin,end,recent=False,only_base=False):
    """Pre-index once per repair pass, avoiding a full directory scan per row."""
    result=defaultdict(list)
    base={"bn-5m","bn-1m","bn-index","bn-mark","okx-5m","okx-index","okx-mark"}
    for d in (Path(root)/"raw").glob("*"):
        if recent and d.name < utc_day(now()-DAY):
            continue
        for p in d.glob("*.json.gz"):
            kind,t,_=p.name.split("--",2)
            if (not only_base or kind in base) and begin<=int(t)<end:
                result[kind,int(t)].append(p)
    return result


def local_index(root,t,recent=False):
    """Read unsealed input only for monitoring; never used for final conversion."""
    return range_index(root,t,t+1,recent)


async def depth_worker(store,until):
    # One full actual snapshot per 30-second slot, at second +2; a failed slot
    # is unavailable, never copied forward. A new GET resynchronizes after failure.
    tick=now()//30000*30000+2000
    if tick<now():
        tick+=30000
    while tick<until:
        await sleep_until(tick)
        try:
            await asyncio.to_thread(rest,store,"bn-depth-live",bar_of(tick),BN,
                                    "/fapi/v1/depth",{"symbol":"BTCUSDT","limit":1000})
        except Exception as e:
            log(store,"bn-depth-gap",f"{tick}: {e}")
        tick+=30000
        if tick<now():
            tick=(now()//30000+1)*30000+2000


async def metrics_worker(store,until):
    t=max(ARCHIVE_END,bar_of(now())-F)
    while t<until:
        await sleep_until(t+F+10000)
        for kind,path in (("bn-oi","openInterestHist"),
                          ("bn-accounts","globalLongShortAccountRatio"),
                          ("bn-top","topLongShortPositionRatio")):
            try:
                await asyncio.to_thread(rest,store,kind,t,BN,"/futures/data/"+path,
                          {"symbol":"BTCUSDT","period":"5m","startTime":t,
                           "endTime":t+F-1,"limit":1})
            except Exception as e:
                log(store,"bn-optional-metric-gap",f"{kind} {t}: {e}")
        t+=F


def recover_trades(store,lo,hi):
    """Bounded ID recovery for short disconnects. Long gaps require archive."""
    if hi<=lo+1:
        return
    if hi-lo>2001:
        log(store,"okx-gap-needs-archive",f"{lo} -> {hi}")
        return
    cursor=hi
    for _ in range(21):
        url,body,stamp=request(OK+"/api/v5/market/history-trades",
                {"instId":INST,"type":"1","after":cursor,"limit":100})
        obj=json.loads(body)
        require(obj["code"]=="0" and obj["data"],"trade history unavailable")
        data=obj["data"]
        grouped=defaultdict(list)
        for x in data:
            i,ts,*_=trade_tuple(x)
            if lo<i<hi and ts>=ARCHIVE_END:
                grouped[bar_of(ts)].append(x)
        for t in grouped:
            # Preserve whole original HTTP response, not a synthetic trade record.
            store.put("okx-trades-recovery",t,url,body.decode(),received=stamp)
        nxt=min(int(r["tradeId"]) for r in data)
        require(nxt<cursor,"REST recovery cursor stalled")
        if nxt<=lo+1:
            return
        cursor=nxt
        time.sleep(.25)
    log(store,"okx-gap-needs-archive",f"{lo} -> {hi}")


async def trade_worker(store,until):
    import websockets
    buffer=defaultdict(list)
    last_id=None
    reconnect_delay=1
    recoveries=set()

    def flush():
        for t,frames in list(buffer.items()):
            if frames:
                store.put("okx-trades-live",t,WS,frames,
                          received=max(r["received_ms"] for r in frames))
        buffer.clear()

    async def recover(lo,hi):
        try:
            await asyncio.to_thread(recover_trades,store,lo,hi)
        except Exception as e:
            log(store,"okx-recovery-failed",f"{lo}->{hi}: {e}")

    try:
        while now()<until+90000:
            try:
                async with websockets.connect(WS,open_timeout=12,ping_interval=None,
                        max_size=8*1024*1024,max_queue=64) as ws:
                    await ws.send(json.dumps({"op":"subscribe","args":[
                        {"channel":"trades-all","instId":INST}]}))
                    log(store,"okx-ws-connect","trades-all")
                    last_flush=time.monotonic()
                    last_message=time.monotonic()
                    while now()<until+90000:
                        try:
                            message=await asyncio.wait_for(ws.recv(),timeout=1)
                        except TimeoutError:
                            if time.monotonic()-last_message>25:
                                await ws.send("ping")
                                if time.monotonic()-last_message>30:
                                    raise ConnectionError("OKX no data/pong")
                            message=None
                        if message is not None:
                            stamp=now()
                            last_message=time.monotonic()
                            text=message.decode() if isinstance(message,bytes) else message
                            if text!="pong":
                                obj=json.loads(text)
                                if obj.get("event"):
                                    store.put("okx-ws-control",bar_of(stamp),WS,text,received=stamp)
                                    require(obj["event"]!="error","OKX subscription error")
                                else:
                                    require(obj["arg"]=={"channel":"trades-all","instId":INST},
                                            "unexpected/aggregated WS channel")
                                    targets=set()
                                    for x in obj["data"]:
                                        i,ts,*_=trade_tuple(x)
                                        require(ts<=stamp+CLOCK_BOUND,"trade from future/clock")
                                        targets.add(bar_of(ts))
                                        if last_id is not None and i>last_id+1:
                                            # Do not block WS ingestion on gap recovery.
                                            if len(recoveries)<2:
                                                task=asyncio.create_task(recover(last_id,i))
                                                recoveries.add(task)
                                                task.add_done_callback(recoveries.discard)
                                            else:
                                                log(store,"okx-gap-needs-archive",f"{last_id}->{i}")
                                        last_id=max(i,last_id or i)
                                    for t in targets:
                                        if ARCHIVE_END<=t<until:
                                            buffer[t].append({"received_ms":stamp,"text":text})
                                    reconnect_delay=1
                        if time.monotonic()-last_flush>=5 or sum(map(len,buffer.values()))>=5000:
                            flush()
                            last_flush=time.monotonic()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                flush()
                log(store,"okx-ws-disconnect",e)
                await asyncio.sleep(reconnect_delay)
                reconnect_delay=min(60,reconnect_delay*2)
    finally:
        flush()
        if recoveries:
            await asyncio.gather(*recoveries,return_exceptions=True)


async def repair_worker(store,until):
    # Repair recent K-line gaps after a process/REST outage; avoid starving
    # the real-time workers. Larger historical gaps use explicit backfill.
    await asyncio.sleep(15)
    while now()<until:
        latest=bar_of(now())-2*F
        begin=max(ARCHIVE_END,latest-12*F)
        ix=range_index(store.root,begin,latest+F,True,True)
        for k in ("bn","okx"):
            for t in range(begin,latest+F,F):
                try:
                    (bn_base if k=="bn" else okx_base)(ix,t)
                except ValueError:
                    try:
                        await asyncio.to_thread(fetch_bars,store,k,t,False)
                    except Exception as e:
                        log(store,"recent-repair-failed",f"{k} {t}: {e}")
                if now()>=until:
                    return
        await asyncio.sleep(60)


async def seal_worker(store,until):
    while now()<until+90000:
        await asyncio.to_thread(store.seal)
        await asyncio.sleep(10)


async def collect(store,until,archive_repair=False):
    # No live run may begin without an explicitly chosen finite end.
    require(now()<until and until%F==0,"invalid collection stop")
    await asyncio.to_thread(instrument,store)
    tasks=[asyncio.create_task(f(store,until)) for f in
           (depth_worker,trade_worker,seal_worker,repair_worker,metrics_worker)]
    tasks.extend(asyncio.create_task(bar_worker(store,k,until)) for k in ("bn","okx"))
    if archive_repair:
        tasks.append(asyncio.create_task(archive_worker(store,until)))
    try:
        await asyncio.gather(*tasks)
    finally:
        for x in tasks:
            x.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        store.seal()


def zip_rows(p,dicts=False):
    with zipfile.ZipFile(p) as z:
        names=[n for n in z.namelist() if n.endswith(".csv") and not n.startswith("__")]
        require(len(names)==1,"archive should have one CSV")
        with z.open(names[0]) as f:
            stream=io.TextIOWrapper(f,encoding="utf-8-sig",newline="")
            if dicts:
                yield from csv.DictReader(stream)
            else:
                for row in csv.reader(stream):
                    if row and row[0].isdigit():
                        yield row
                    elif row and row[0] not in ("open_time","openTime"):
                        raise ValueError(f"unexpected kline archive header: {row[0]}")


def download(store,url,checksum=False):
    if checksum:
        _,ck,ckstamp=request(url+".CHECKSUM",timeout=30)
        fields=ck.decode().split()
        require(len(fields)>=2 and re.fullmatch("[0-9a-fA-F]{64}",fields[0])
                and Path(fields[1].lstrip("*")).name==url.rsplit("/",1)[1],
                "publisher checksum schema")
        expected=fields[0].lower()
    else:
        ck=None;expected=None
    _,body,received=request(url,timeout=180)
    require(body[:4]==b"PK\x03\x04","not a ZIP")
    require(not expected or hashlib.sha256(body).hexdigest()==expected,"publisher checksum mismatch")
    p=store.binary(url.rsplit("/",1)[1],url,body,received,expected)
    if ck is not None:
        store.binary(url.rsplit("/",1)[1]+".CHECKSUM",url+".CHECKSUM",ck,ckstamp,expected)
    return p,received


def import_bn(store,day):
    d=millis(day+"T00:00:00Z")
    require(ARCHIVE_END<=d and d+DAY<=now(),"only completed UTC bridge/sample days")
    for kind,folder,interval,dicts in (
        ("bn-5m","klines","5m",False),("bn-1m","klines","1m",False),
        ("bn-index","indexPriceKlines","5m",False),("bn-mark","markPriceKlines","5m",False),
        ("bn-depth-archive","bookDepth",None,True),("bn-metrics","metrics",None,True)):
        label=interval or folder
        url=f"{VISION}/{folder}/BTCUSDT/"+(f"{interval}/" if interval else "")+f"BTCUSDT-{label}-{day}.zip"
        try:
            p,stamp=download(store,url,True)
            h=digest(p)
            groups=defaultdict(list)
            for row in zip_rows(p,dicts):
                if kind=="bn-depth-archive":
                    ts=millis(row["timestamp"].replace(" ","T")+"Z")
                elif kind=="bn-metrics":
                    ts=millis(row["create_time"].replace(" ","T")+"Z")
                else:
                    ts=int(row[0])
                require(d<=ts<d+DAY,"archive outside UTC day")
                groups[bar_of(ts)].append(row)
            for t,rr in groups.items():
                data=dict(rows=rr,artifact_sha256=h,artifact=p.name)
                store.put(kind,t,url,data,received=stamp)
            print(f"{day} {kind}: {len(groups)} bars",flush=True)
            if len(groups)==288:
                imported.append(kind)
        except Exception as e:
            log(store,"bn-archive-unavailable",f"{day} {kind}: {e}")
    if len(imported)==6:
        store.put("bn-import-done",d,"collector",dict(day=day,categories=imported))


def import_okx(store,day):
    # OKX file date is UTC+8. Select by actual trade timestamps, not filename.
    d=millis(day+"T00:00:00Z")-8*3600*1000
    require(d+DAY<=now() and d+DAY>ARCHIVE_END,"only completed relevant OKX day")
    instrument(store)
    url=f"{OKCDN}/{day.replace('-','')}/{INST}-trades-{day}.zip"
    p,stamp=download(store,url)
    h=digest(p)
    # Files are expected sorted by time, ascending or descending. A group that
    # reappears is still stored (converter merges by true ID and rejects conflict).
    t0=None; buf=[]
    def flush():
        if buf:
            store.put("okx-trades-archive",t0,url,
                      dict(rows=buf,artifact_sha256=h,artifact=p.name),received=stamp)
    for row in zip_rows(p,True):
        require(row["instrument_name"]==INST,"wrong OKX archive instrument")
        ts=int(row["created_time"])
        require(d<=ts<d+DAY,"OKX archive UTC+8 mismatch")
        if ts<ARCHIVE_END:
            continue
        t=bar_of(ts)
        if t0 is not None and t!=t0:
            flush()
            buf=[]
        t0=t
        # Keep the source CSV unchanged in original ZIP, with explicit field map.
        buf.append(dict(instId=row["instrument_name"],tradeId=row["trade_id"],
                         ts=row["created_time"],px=row["price"],sz=row["size"],
                         side=row["side"],source=row["source"]))
    flush()
    store.put("okx-import-done",d,"collector",dict(day=day,artifact_sha256=h))


def backfill_bars(store,venue,begin,end):
    require(ARCHIVE_END<=begin<end<=now() and begin%F==end%F==0,"closed bar range")
    ix=range_index(store.root,begin,end,False,True)
    for t in range(begin,end,F):
        try:
            (bn_base if venue=="bn" else okx_base)(ix,t)
            continue
        except ValueError:
            pass
        for i in range(3):
            try:
                fetch_bars(store,venue,t,False)
                repaired=local_index(store.root,t,True)
                for key,paths in repaired.items():
                    ix[key]=list(set(ix[key]+paths))
                (bn_base if venue=="bn" else okx_base)(ix,t)
                break
            except Exception as e:
                log(store,"backfill-retry",f"{venue} {t}: {e}")
                time.sleep(2**i)
        time.sleep(.25)


async def archive_worker(store,until):
    # Archive publication is eventual. Retry recent completed dates at most
    # once per six hours; larger gaps can be repaired explicitly. Avoid
    # importing an incomplete current UTC or UTC+8 archive.
    while now()<until:
        utc0=now()//DAY*DAY
        local0=(now()+8*3600*1000)//DAY*DAY-8*3600*1000
        for d in (utc0-2*DAY,utc0-DAY):
            if d>=ARCHIVE_END and not local_index(store.root,d).get(("bn-import-done",d)):
                try:
                    await asyncio.to_thread(import_bn,store,utc_day(d))
                except Exception as e:
                    log(store,"bn-daily-repair-failed",e)
        for d in (local0-2*DAY,local0-DAY):
            if d+DAY>ARCHIVE_END and not local_index(store.root,d).get(("okx-import-done",d)):
                try:
                    await asyncio.to_thread(import_okx,store,utc_day(d+8*3600*1000))
                except Exception as e:
                    log(store,"okx-daily-repair-failed",e)
        # Repair older missing OKX K-lines (exchange archive trade ZIP does
        # not provide index/mark); limit each pass to two UTC days.
        end=min(bar_of(now())-F,until)
        begin=max(ARCHIVE_END,utc0-2*DAY)
        if begin<end:
            await asyncio.to_thread(backfill_bars,store,"okx",begin,end)
        await sleep_until(min(now()+6*3600*1000,until))



def audit(root,begin,end,accept_live=False):
    require(ARCHIVE_END<=begin<end<=now() and begin%F==end%F==0,"closed bar range required")
    ix=defaultdict(list)
    for d in (Path(root)/"raw").glob("*"):
        for p in d.glob("*.json.gz"):
            kind,t,_=p.name.split("--",2)
            if begin<=int(t)<end:
                ix[kind,int(t)].append(p)
    missing=defaultdict(list)
    totals=defaultdict(int)
    for t in range(begin,end,F):
        try:
            bn_base(ix,t)
            totals["bn_base"]+=1
        except (ValueError,KeyError,TypeError,IndexError) as e:
            missing["bn_base"].append([t,str(e)])
        try:
            _,_,stamp=books(ix,t,accept_live)
            if stamp is None:
                missing["bn_depth"].append([t,"incomplete or not approved"])
            else:
                totals["bn_depth"]+=1
        except (ValueError,KeyError,TypeError,IndexError) as e:
            missing["bn_depth"].append([t,str(e)])
        try:
            b,_=okx_base(ix,t)
            totals["okx_base"]+=1
            a,stamp=okx_trades(ix,t,b)
            if stamp is None:
                missing["okx_trades"].append([t,"missing/ID/volume/OHLC mismatch"])
            else:
                totals["okx_trades"]+=1
        except (ValueError,KeyError,TypeError,IndexError) as e:
            missing["okx_base"].append([t,str(e)])
    report=dict(status="preliminary_unsealed_not_independent_proof",
                begin_ms=begin,end_ms=end,total=(end-begin)//F,
                usable_counts=dict(totals),missing=dict(missing))
    print(json.dumps(report,indent=2))
    return not (missing.get("bn_base") or missing.get("okx_base"))



def depth_comparison(root,begin,end):
    require(ARCHIVE_END<=begin<end<=now() and begin%F==end%F==0,"closed pilot range")
    ix=defaultdict(list)
    for d in (Path(root)/"raw").glob("*"):
        for p in d.glob("bn-depth-*--*.json.gz"):
            kind,t,_=p.name.split("--",2)
            if begin<=int(t)<end:
                ix[kind,int(t)].append(p)
    paired=[];count=defaultdict(int)
    for t in range(begin,end,F):
        both={}
        for mode,fn in (("live",book_live),("archive",book_archive)):
            try:
                m,d,_=fn(list(records(ix,"bn-depth-"+mode,t)),t)
                z=np.r_[m[3:7],d[[0,1,4,5]]]
                if np.isfinite(z).all() and (z>0).all():
                    count[mode]+=1
                    both[mode]=z
            except (ValueError,KeyError,TypeError,IndexError):
                pass
        if len(both)==2:
            paired.append(np.abs(np.log(both["live"]/both["archive"])))
    report=dict(status="pilot_diagnostics_only_not_equivalence_proof",
                bars=(end-begin)//F,valid=dict(count),paired=len(paired),
                abs_log_ratio_median=(np.median(paired,axis=0).tolist() if paired else None),
                abs_log_ratio_p95=(np.quantile(paired,.95,axis=0).tolist() if paired else None),
                columns=["bid","ask","bid1","ask1","bid0","ask0","late_bid","late_ask"])
    print(json.dumps(report,indent=2))



def create_policy(path,start,freeze,freeze_anchor,accept_live_depth):
    require(start>=ARCHIVE_END and start%DAY==0 and now()<start,"future UTC start required")
    require(digest(freeze)==freeze_anchor,"freeze digest must match independent anchor")
    f=json.loads(Path(freeze).read_text())
    require(f["version"]=="R16-OOS" and f["start_ms"]==start
            and f["archive_end_ms"]==ARCHIVE_END
            and f["end_ms"]==start+90*DAY and f["frozen_at_ms"]<start,
            "freeze manifest dates")
    policy=dict(version=1,start_ms=start,end_ms=start+90*DAY,
                created_ms=now(),freeze_sha256=freeze_anchor,
                collector_sha256=digest(__file__),accept_live_depth=accept_live_depth)
    exclusive(Path(path),encode(policy)+b"\n")
    print("EXTERNALLY ANCHOR BEFORE START:",digest(path),flush=True)


def load_policy(path,anchor,freeze,freeze_anchor):
    require(digest(path)==anchor,"collector policy hash mismatch")
    p=json.loads(Path(path).read_text())
    require(p["version"]==1 and p["collector_sha256"]==digest(__file__)
            and p["created_ms"]<p["start_ms"] and p["start_ms"]%DAY==0
            and p["start_ms"]>=ARCHIVE_END and p["end_ms"]==p["start_ms"]+90*DAY
            and type(p["accept_live_depth"]) is bool,
            "collector policy chronology/code changed")
    require(digest(freeze)==freeze_anchor==p["freeze_sha256"],"frozen baseline anchor mismatch")
    f=json.loads(Path(freeze).read_text())
    require(f["version"]=="R16-OOS" and f["archive_end_ms"]==ARCHIVE_END
            and f["start_ms"]==p["start_ms"] and f["end_ms"]==p["end_ms"]
            and f["frozen_at_ms"]<p["start_ms"],"freeze manifest dates")
    return p



def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",required=True,type=Path,help="private raw data outside repo")
    sub=p.add_subparsers(dest="cmd",required=True)
    s=sub.add_parser("collect")
    s.add_argument("--until",required=True,help="exclusive bar end UTC; sample end + 60m")
    s.add_argument("--archive-repair",action="store_true",help="opt in to recent daily archive repair")
    s=sub.add_parser("import-bn-day");s.add_argument("day")
    s=sub.add_parser("import-okx-day");s.add_argument("day")
    s=sub.add_parser("backfill-bars");s.add_argument("venue",choices=("bn","okx"))
    s.add_argument("--from",dest="begin",required=True);s.add_argument("--to",required=True)
    sub.add_parser("seal")
    s=sub.add_parser("verify");s.add_argument("--anchors",required=True,type=Path)
    s=sub.add_parser("audit")
    s.add_argument("--from",dest="begin",required=True);s.add_argument("--to",required=True)
    s.add_argument("--compare-live-depth",action="store_true",
                   help="preflight only, not sample eligibility")
    s=sub.add_parser("compare-depth")
    s.add_argument("--from",dest="begin",required=True);s.add_argument("--to",required=True)
    s=sub.add_parser("make-policy")
    s.add_argument("--start",required=True);s.add_argument("--output",required=True,type=Path)
    s.add_argument("--freeze",required=True,type=Path);s.add_argument("--freeze-anchor",required=True)
    s.add_argument("--accept-live-depth",action="store_true",
                   help="only if depth equivalence independently confirmed BEFORE sample")
    s=sub.add_parser("convert");s.add_argument("--anchors",required=True,type=Path)
    s.add_argument("--policy",required=True,type=Path);s.add_argument("--policy-anchor",required=True)
    s.add_argument("--freeze",required=True,type=Path);s.add_argument("--freeze-anchor",required=True)
    s.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    repo=Path(__file__).resolve().parent.parent
    require(not a.root.resolve().is_relative_to(repo),"raw root must be outside repo")
    if getattr(a,"output",None):
        require(not a.output.resolve().is_relative_to(repo),"output must be outside repo")
    if a.cmd=="verify":
        index=verify_days(a.root,a.anchors)
        print(f"Verified {sum(len(v) for k,v in index.items() if k[0] not in ("artifact-hash","verified-index"))} indexed receipt records")
        return
    if a.cmd=="audit":
        if not audit(a.root,millis(a.begin),millis(a.to),a.compare_live_depth):
            raise SystemExit(2)
        return
    if a.cmd=="compare-depth":
        depth_comparison(a.root,millis(a.begin),millis(a.to))
        return
    if a.cmd=="make-policy":
        create_policy(a.output,millis(a.start),a.freeze,a.freeze_anchor,a.accept_live_depth)
        return
    if a.cmd=="convert":
        po=load_policy(a.policy,a.policy_anchor,a.freeze,a.freeze_anchor)
        convert(a.root,a.anchors,po["start_ms"],a.output,po["accept_live_depth"],
                policy_sha=a.policy_anchor)
        return
    # Do not run a second writer or collect inside repository.
    with Store(a.root) as store:
        if a.cmd!="seal":
            store.put("session",bar_of(now()),"collector",
                      dict(action=a.cmd,collector_sha256=digest(__file__),
                           python=sys.version,until=getattr(a,"until",None)))
        if a.cmd=="collect":
            asyncio.run(collect(store,millis(a.until),a.archive_repair))
        elif a.cmd=="import-bn-day":
            import_bn(store,a.day)
        elif a.cmd=="import-okx-day":
            import_okx(store,a.day)
        elif a.cmd=="backfill-bars":
            backfill_bars(store,a.venue,millis(a.begin),millis(a.to))
        store.seal()


if __name__=="__main__":
    main()
