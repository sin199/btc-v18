"""Replay at a historical cutoff in each block, with all later minutes physically absent."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from .predict import predict
from .source import M, START, DATES, ROOT, check, dump, load
from .tape import check_files


def run(folder,dest):
    check_files("DESIGN","LOCK")
    state = pd.read_csv(ROOT/"locked/states.csv.gz")
    locked = pd.read_csv(ROOT/"locked/selected.csv")
    p,s = [load(folder,f+".npy") for f in ("perp","spot")]
    tests = []
    for a,b in zip(DATES[:-1],DATES[1:],strict=True):
        # Pick by calendar and dispatch status alone. No outcome is used.
        send = state[(state.clock=="K") & (state.block==a) & (state.reason=="send")].t
        last = int(send.iloc[np.argmin(abs(send.values-(a+b)//2))])
        stop = last+M
        n = (stop-START)//M
        spot = s[:n].copy()
        spot[-2:] = 0
        _,_,_,history,view = predict(p[:n],spot,until=stop)
        known = state[state.t<stop].reset_index(drop=True)
        pd.testing.assert_frame_equal(known,history,check_exact=True)
        pd.testing.assert_frame_equal(locked[locked.t<stop].reset_index(drop=True),view,check_exact=True)
        check(last in history[history.reason=="send"].t.values and last==history.t.max(),"terminal vote")
        tests.append(dict(block=a,last_t=last,known_minutes=n,spot_last_t=last-2*M,
                          votes=len(history),sends=len(view)))
        print("through",last,len(history),len(view),flush=True)
    dump(dict(cuts=tests,discrepancies=0),dest)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
