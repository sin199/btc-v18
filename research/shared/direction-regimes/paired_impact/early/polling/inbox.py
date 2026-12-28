"""Use only the minutes available when the offline job would have observed a completed bar."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from ...base import inputs, M, START, save, check
from ...independent import read, verify_files
from ..learn import ROOT

HERE = Path(__file__).resolve().parent
PERIOD = 5*M


def extract(minutes,out):
    verify_files(ROOT,"LOCK")
    book,_ = inputs(minutes)
    t = np.array([int(r["t"]) for r in read(ROOT/"locked/roster.csv.gz")])
    idx = (t-START)//M
    # At the boundary plus one second of publication delay, the last complete bar is
    # only the one ending one minute before the scan. No scan needs more than five.
    slots = idx[:,None]+np.arange(5)
    data = pd.DataFrame(dict(t=t.repeat(5),elapsed=np.tile(np.arange(1,6),len(t)),
         previous=book[idx-1,3].repeat(5),high=book[slots,1].ravel(),low=book[slots,2].ravel(),
         prints=book[slots,6].ravel()))
    check((book[idx-1,6]>0).all() and (data.previous>0).all(),"unobserved prior")
    save(data,out)


def schedule(t,phase,late):
    # Inclusive right endpoint. Add one second before rounding for the late scenario.
    available = t+M+late*1000
    poll = available + (phase*M-available)%PERIOD
    available_until = poll-late*M
    check(((poll>=available)&(poll-PERIOD<available)).all(),"queue exactly once")
    steps = (available_until-t)//M
    check(((1<=steps)&(steps<=5)&(poll>=available_until)).all(),"visible prefix")
    return poll,steps


def run(source,dest):
    verify_files(ROOT,"LOCK")
    x = pd.read_csv(source)
    roster = pd.read_csv(ROOT/"locked/roster.csv.gz")
    t = roster.t.to_numpy()
    check(np.array_equal(x.t,t.repeat(5)) and np.array_equal(x.elapsed,np.tile(np.arange(1,6),len(t))),
          "input order")
    check(x.groupby("t").previous.nunique().eq(1).all(),"prior")
    hit = (x.prints>0)&((500*x.high>=501*x.previous)|(500*x.low<=499*x.previous))
    seen = np.logical_or.accumulate(hit.to_numpy().reshape(-1,5),axis=1)
    rows = []
    for kind,late,phases in [("instant",0,[-1]),("ready",0,range(5)),("late",1,range(5))]:
        for phase in phases:
            poll,steps = (t+M,np.ones(len(t),int)) if kind=="instant" else schedule(t,phase,late)
            lag = (poll-t)//1000+30
            q = pd.DataFrame(dict(t=t,scenario=kind,phase=phase,poll=poll,elapsed=steps,lag=lag,
                             batch=True,latest=steps==1,clean=~seen[np.arange(len(t)),steps-1]))
            check(q.lag.isin(range(90,391,60)).all(),"delivery seconds")
            rows.append(q)
    result = pd.concat(rows,ignore_index=True)
    for label,k in [("ready",90),("late",150)]:
        phase = result[result.scenario==label]
        check(phase.groupby("t").latest.sum().eq(1).all() and
              phase.groupby("t").lag.nunique().eq(5).all() and phase.lag.min()==k and
              phase.lag.max()==k+240,"five phases")
    save(result,dest)


if __name__=="__main__":
    {"extract":extract,"run":run}[sys.argv[1]](*map(Path,sys.argv[2:]))
