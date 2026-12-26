"""Access verified daily aggregate trade slices by minute and ID."""
from functools import lru_cache
import json
from pathlib import Path
import numpy as np
import pandas as pd
from market import ROOT, MIN, sha
from anchor import DAY


class Tape:
    def __init__(self, folder):
        self.folder=Path(folder)
        self.index=pd.read_csv(ROOT/'tick_sources.csv').set_index('day')
        assert self.index.index.is_unique and len(self.index)==365

    @lru_cache(maxsize=3)
    def load(self, day):
        date=str(pd.Timestamp(day*DAY,unit='ms').date())
        with np.load(self.folder/(date+'.npz'),allow_pickle=False) as z:
            tape=z['ticks']
            times=z['times']
            meta=json.loads(str(z['meta']))
        assert meta==dict(day=date,**self.index.loc[date].to_dict())
        assert sha(tape.tobytes())==meta['slice_sha256'] and len(tape)==meta['saved']
        assert np.all(np.diff(tape[:,0])>0) and np.all(np.diff(tape[:,1])>=0)
        return tape, frozenset(times)

    def minute(self, t):
        tape, times = self.load(t//DAY)
        assert t in times
        left,right = np.searchsorted(tape[:,1],[t,t+MIN])
        return tape[left:right]
