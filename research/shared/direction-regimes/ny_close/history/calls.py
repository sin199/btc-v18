"""Lock the same 50-minute reversal from completed bars. The future price table is not an input."""
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import sys
import numpy as np
import pandas as pd
from zipfile import ZipFile

import market
from ..design import M, verify, check, save
from .sources import files, days, MONTHS

START = market.utc("2020-01-01")
STOP = market.utc("2021-12-01")


def bars(cache,name,m):
    path = cache/(name+"-"+m+".zip")
    if name=="spot":
        # Only spot time/volume eligibility enters this fixed benchmark. An early or
        # backwards close is not a complete minute, even on the 2020-12 maintenance day.
        frame = pd.read_csv(path,header=None,usecols=[0,5,6],float_precision="round_trip")
        first = pd.Timestamp(m+"-01",tz="UTC")
        end = first+pd.offsets.MonthBegin()
        grid = np.arange(int(first.timestamp())*1000,int(end.timestamp())*1000,M)
        t,close = frame[0].to_numpy(),frame[6].to_numpy()
        j = np.searchsorted(grid,t)
        check(np.array_equal(grid[j],t) and (np.diff(j)>0).all(),"spot keys")
        check(np.isfinite(frame[5]).all() and (frame[5]>=0).all(),"spot quantity")
        eligible = close==t+M-1
        data = np.full((len(grid),6),np.nan)
        data[:,0] = grid
        data[j[eligible],5] = frame[5].to_numpy()[eligible]
        meta = dict(rows=len(t),absent=len(grid)-len(t),zero=int((frame[5]==0).sum()),
                    partial=int((~eligible).sum()),backwards=int((close<t).sum()),
                    scale=1,normalized=market.sha(data.astype("<f8").tobytes()))
    else:
        data,meta = market.unpack(path,name,m)
        meta["backwards"] = 0
    return data,dict(market=name,month=m,**meta)


def fees(cache,m):
    with ZipFile(cache/("fee-"+m+".zip")) as z:
        prices = pd.read_csv(z.open("BTCUSDT-fundingRate-"+m+".csv"))
    check(prices.shape[1]==3 and (prices.iloc[:,1]==8).all(),"fee columns")
    at = prices.iloc[:,0].to_numpy(dtype=np.int64)
    check(np.all(np.diff(at)>0) and (abs(prices.iloc[:,2])<1).all(),"funding records")
    return pd.DataFrame(dict(at=at,rate=prices.iloc[:,2].to_numpy()))


def proposal(past,spot):
    # past is exactly 50 completed bars. Spot is already shifted and contains only 48.
    check(past.shape[0]==50 and len(spot)==48 and past[0,0]==spot[0,0] and
          past[-1,0]==spot[-1,0]+2*M,"last visible bars")
    p_ok = int(np.count_nonzero(past[:,5]>0))
    s_ok = int(np.count_nonzero(spot[:,5]>0))
    def cents(v):
        if not np.isfinite(v):
            return 0
        check(abs(100*v-round(100*v))<1e-4,"cent conversion")
        return round(100*v)
    a,b,prev = (cents(v) for v in (past[0,1],past[-1,4],past[-2,4]))
    d = ((a>b)-(a<b)) if p_ok==50 and s_ok==48 else 0
    return dict(perp=p_ok,spot=s_ok,first_open=a,close=b,prior=prev,side=d)


def load_perp(cache):
    """For price reconciliation only. Preserve missing bars and counts explicitly."""
    panels = []
    for m in MONTHS:
        p,_ = bars(cache,"perp",m)
        with ZipFile(cache/("perp-"+m+".zip")) as z:
            with z.open(z.namelist()[0]) as f:
                skip = int(not f.read(1).isdigit())
            n = pd.read_csv(z.open(z.namelist()[0]),header=None,skiprows=skip,usecols=[0,8])
        x = np.nan_to_num(p[:,[1,2,3,4,5,7]])*np.array([100,100,100,100,1000,1000])
        check(np.max(abs(x-np.rint(x)))<.01,"quantity precision")
        counts = np.zeros(len(x),np.int64)
        indices = np.searchsorted(p[:,0],n[0].to_numpy())
        counts[indices] = n[8].to_numpy()
        check((counts>0).tolist()==(x[:,4]>0).tolist(),"counts")
        panels.append(np.column_stack([np.rint(x).astype(np.int64),counts]))
    return np.concatenate(panels)


def run(cache,dest):
    verify("HISTORY_INPUT_CODE")
    files(cache)
    x,y,log,funding = [],[],[],[]
    for m in MONTHS:
        for ticker,book in (("perp",x),("spot",y)):
            p,meta = bars(cache,ticker,m)
            log.append(meta)
            book.append(p)
        funding.append(fees(cache,m))
    p,s = np.concatenate(x),np.concatenate(y)
    for grid in (p,s):
        check(np.array_equal(grid[:,0],np.arange(START,STOP,M)),"time coverage")
    tz = ZoneInfo("America/New_York")
    rows = []
    for d in days():
        for clock in ("14:50","15:50"):
            moment = datetime.fromisoformat(d+"T"+clock).replace(tzinfo=tz)
            t = int(moment.timestamp())*1000-M
            i = (t-START)//M
            check(p[i,0]==t and s[i-2,0]==t-2*M,"visible inputs")
            rows.append(dict(day=d,clock=clock,t=t,**proposal(p[i-49:i+1],s[i-49:i-1])))
    calls = pd.DataFrame(rows)
    check(len(calls)==1000 and calls.t.is_monotonic_increasing and calls.t.is_unique,
          "pre-2021-12 calendar")
    fees_df = pd.concat(funding,ignore_index=True)
    due = fees_df["at"].to_numpy()
    grid = np.arange(START,STOP,8*60*M)
    check(len(grid)==len(due) and np.all(np.abs(due-grid)<60000),"funding schedule")
    check(np.array_equal(np.searchsorted(due,calls.t),np.searchsorted(due,calls.t+37*M,"right")),
          "settlement overlap requires mark prices")
    dest.mkdir()
    save(calls,dest/"calls.csv")
    save(pd.DataFrame(log),dest/"months.csv")
    save(fees_df,dest/"settlements.csv")
    print(calls.groupby(["clock","side"]).size().to_string(),len(due),"settlement times")


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
