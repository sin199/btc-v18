"""Independent gross-direction check with the minute-open proxy already used for training.
A bar can start trading later than the 10-second receipt window. The trade replay decides the grade.
"""
from pathlib import Path
from hashlib import sha256
import json
import sys
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
BASE = 1_638_316_800_000
MINUTE = 60_000


def verify(book_file):
    expected = json.loads((HERE/"months.json").read_text())["hashes"]["perp.npy"]
    if sha256(book_file.read_bytes()).hexdigest()!=expected:
        raise RuntimeError("minute revision")
    price = np.load(book_file,allow_pickle=False,mmap_mode="r")
    states = pd.read_csv(HERE/"locked/states.csv.gz",usecols=["window","clock","reason","direction","t"])
    locked = pd.read_csv(HERE/"locked/selected.csv")
    kept = locked[locked.clock!="H"].sort_values(["t","clock"],ignore_index=True)
    pd.testing.assert_frame_equal(states.loc[states.reason=="send",kept.columns].reset_index(drop=True),kept)
    data = pd.concat([states,locked[locked.clock=="H"].assign(reason="send")],ignore_index=True)
    slots = (data.t.to_numpy()-BASE)//MINUTE
    if np.any(data.t.values!=BASE+slots*MINUTE) or max(slots)+36>=len(price):
        raise ValueError("time grid")
    runs = []
    for step in (3,6):
        start = price[slots+step]
        end = price[slots+step+30]
        available = (start[:,4]>0)&(end[:,4]>0)
        delta = np.sign(end[:,0]-start[:,0])
        sample = data.assign(lag=step*60,entry=start[:,0],end=end[:,0],available=available,
                             right=available&(delta*data.direction.values>0))
        runs.append(sample)
    return pd.concat(runs,ignore_index=True)


def save_control(book,dest):
    rows = verify(book)
    groups = []
    for name,value in (("all",0),("long",1),("short",-1)):
        part = rows if not value else rows[rows.direction==value]
        block = part.groupby(["window","clock","reason","lag"]).agg(
            n=("t","size"),available=("available","sum"),right=("right","sum")).reset_index()
        groups.append(block.assign(group=name))
    combined = pd.concat(groups,ignore_index=True)
    combined.to_csv(dest,index=False,mode="x")
    print(combined.query('group=="all" and reason=="send"').to_string(index=False))


def match(book,ledger,dest):
    bars = verify(book)
    bars = bars[bars.reason.isin(["send","cooldown"])].rename(columns={"clock":"method"})
    trades = pd.read_csv(ledger)
    trades = trades[trades.method.isin(["K","C","V","H"]) & trades.lag.isin([180,360])]
    joined = bars.merge(trades,on=["window","method","lag","t","direction"],suffixes=("_bar","_trade"),
                        validate="1:1")
    if not (len(bars)==len(joined)==len(trades) and (joined.reason.eq("send")==joined.used.eq(1)).all()):
        raise RuntimeError("unmatched observations")
    joined["entry_diff"] = joined.entry_bar!=joined.entry_trade
    joined["end_diff"] = joined.end_bar!=joined.end_trade
    joined["flip"] = joined.right_bar!=joined.right_trade
    grouped = joined.groupby(["window","method","used","lag"]).agg(n=("t","size"),priced=("priced","sum"),
              right_bar=("right_bar","sum"),right_trade=("right_trade","sum"),
              entry_diff=("entry_diff","sum"),end_diff=("end_diff","sum"),flip=("flip","sum"))
    grouped.to_csv(dest,mode="x")
    print(grouped.sum().to_dict())


if __name__=="__main__":
    {"bar":save_control,"match":match}[sys.argv[1]](*map(Path,sys.argv[2:]))
