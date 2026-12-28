"""Shared constants, public references, and the only eligible cohort."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from onset_clock.source import START, M, DAY, ROOT as OLD, check, digest, save, dump, load

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SEC = 1000
T0 = 1701388800000
CUT = 1733011200000
RECENT = 1780272000000
END = 1796083200000
DATES = [CUT,1748736000000,1764547200000,RECENT,END]
COHORTS = ["K","H","C","V"]
SPLIT = {"primary":(CUT,RECENT),"recent":(RECENT,END)}
LAGS = [180,210,270,360,390]
MAIN = [180,360]
PINS = {
    "onset_clock/REVIEW.sha256":"f3256b5ea68750bb0528e70ba5a1e56c72245aeeec23ca1cd146ed8211532076",
    "onset_clock/locked/selected.csv":"123f5e9db45c6fa465bf015287aa6b6bece2fa731e4625e8e4ef6665e1c08071",
    "spot/archives.csv":"c4246dad161c986e97d5d021c9648498b607e2eddfb06e7643efbaa1d4f99a5c",
    "premium/market/waves.csv.gz":"1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d",
}


def previous(*names):
    """Resolve only listed paths. Nothing from the evaluation ledger is needed for fitting."""
    manifest = OLD/"REVIEW.sha256"
    check(digest(manifest)==PINS["onset_clock/REVIEW.sha256"],"RG19 manifest")
    pins = {v:k for k,v in (row.split() for row in manifest.read_text().splitlines())}
    for name in names:
        check(digest(OLD/name)==pins[name],name)


def cohort():
    previous("locked/selected.csv")
    table = pd.read_csv(OLD/"locked/selected.csv")
    check(len(table)==3203 and table.t.nunique()==2667 and table.t.is_monotonic_increasing,"roster")
    check((table.t%M==0).all() and table.t.min()>=T0 and table.t.max()+37*M<=END,"alert dates")
    check(set(table.clock)==set(COHORTS) and set(table.direction)=={-1,1},"methods")
    check(table.groupby("clock").t.diff().dropna().ge(60*M).all(),"cooldown")
    return table.drop(columns="window").rename(columns={"direction":"O"})


def inputs(folder):
    previous("months.json","settlements.csv")
    check((folder/"source.json").read_bytes()==(OLD/"months.json").read_bytes(),"market metadata")
    return load(folder,"perp.npy"),load(folder,"spot.npy")


def panel(t):
    return np.where(t<CUT,"warm",np.where(t<RECENT,"primary","recent"))


def calendar(s):
    a,b = SPLIT[s]
    return pd.date_range(pd.Timestamp(a,unit="ms"),pd.Timestamp(b,unit="ms"),
                         freq="MS",inclusive="left").strftime("%Y-%m")


def seconds_by_day(t):
    index = {}
    for j,v in enumerate(t):
        for day in range(v//DAY,(v+80*SEC-1)//DAY+1):
            stamp = pd.Timestamp(day*DAY,unit="ms").strftime("%Y-%m-%d")
            start = int((v-day*DAY)//SEC)
            index.setdefault(stamp,[]).append((j,max(0,start),min(start+80,86400),max(0,-start)))
    return index
