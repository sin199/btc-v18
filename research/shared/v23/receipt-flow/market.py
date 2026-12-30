"""RF01 clocks in UTC ms. Binance public files only. No network or runtime hooks."""
from pathlib import Path
import hashlib
import numpy as np
import pandas as pd

M = 60_000
DAY = 1440*M
START = 1638316800000
CUTS = [int(t.timestamp())*1000 for t in pd.date_range('2023-12-01', '2026-12-01',
                                                       freq='3MS', tz='UTC')]
SOURCE = {
    'perp.npy': '4d377a1a0f8f8ae09cd4c144b419ad7413f9542fdbc63d942d1a5c46ff542d35',
    'spot.npy': 'a87f33dd432a12e550c2739701998c62538a8256a3bc747127d7338b83dd0608',
    'index_gap/rank-market/first.npz': 'c81bcad34e5e2f091786015a864c15d7b5ecdc1c4c798f00f804600fe103b520',
    'onset_clock/settlements.csv': 'dd04e9310ef431e6487224628ad6ba4d8fa902b47357dae689378abd0935c25b',
    'premium/market/waves.csv.gz': '1f07fcab75be048e239158d54891fa56e0f2a2e63af33b1d4c5ecd0d17c5178d',
}


def require(ok, label):
    if not ok:
        raise ValueError(label)


def source(folder, name):
    path = Path(folder) / name
    with path.open('rb') as f:
        require(hashlib.file_digest(f, 'sha256').hexdigest() == SOURCE[name], name)
    return path


def minutes(folder, name):
    return np.load(source(folder, name+'.npy'), mmap_mode='r', allow_pickle=False)


def quotes(arc, perp):
    with np.load(source(arc, 'index_gap/rank-market/first.npz')) as z:
        x, delay, n, flag = [z[k].astype('int64') for k in ['price','delay','count','suspect']]
    p = perp[(CUTS[0]-START)//M:]
    good = (delay < 10000) & (n > 0) & (flag == 0) & (x == p[:,0]) & (p[:,4] > 0)
    return np.where(good, x, 0), delay, (flag != 0) | (p[:,4] <= 0)


def dump(frame, out, name):
    path = Path(out) / (name+'.csv')
    require(not path.exists(), name)
    frame.to_csv(path, index=False, mode='x')
