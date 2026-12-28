"""Distinguish silence from wrong-side notices, and compare exactly the same market events."""
import numpy as np
import pandas as pd
from .source import check,digest,ROOT,PARENT,M,SPANS
from .quotes import LAGS, PRIMARY
from .measurement import ARMS, WAVE_HASH


def read_waves():
    p = PARENT/"premium/market/waves.csv.gz"
    check(digest(p)==WAVE_HASH,"fixed wave catalogue")
    w = pd.read_csv(p)
    w = w[w.window.isin(SPANS)].sort_values("touch",ignore_index=True)
    check(not w.duplicated("touch").any() and set(w.side)=={-1,1}, "wave IDs")
    for name,(lo,hi) in SPANS.items():
        g = w[w.window==name]
        check(g.touch.between(lo,hi,inclusive="left").all() and
              g.touch.diff().dropna().ge(60*M).all(),"wave isolation")
    return w


def count_in(t,low,high):
    a = np.sort(np.asarray(t))
    return a.searchsorted(high,side="right")-a.searchsorted(low,side="left")


def lookup(alert,lo,hi):
    # A 25-minute closed receipt interval contains at most one sent prediction.
    g = alert[alert.direction!=0].sort_values("t")
    t = g.t.to_numpy()
    check((np.diff(t)>=60*M).all(),"dispatch cooldown")
    a,b = t.searchsorted(lo),t.searchsorted(hi,side="right")
    check(np.all((b-a)<=1),"multiple matches")
    out = np.zeros(len(lo),dtype=np.int8)
    yes = b>a
    out[yes] = g.direction.to_numpy()[a[yes]]
    return out


def coverage(calls):
    states = pd.read_csv(ROOT/"locked/states.csv.gz",usecols=["t","clock","window","reason","direction"])
    waves = read_waves()
    records,overlap,ledgers = [],[],[]
    for w in SPANS:
        wave = waves[waves.window==w]
        truth = wave.side.to_numpy()
        arms = {code:g for code,g in calls[(calls.window==w)&(calls.used==1)].groupby("method")}
        history = {code:g for code,g in states[states.window==w].groupby("clock")}
        for lag in LAGS:
            for edge in [0,59]:
                # Window bounds for the trigger, with nominal receipt at t + lag.
                origin = wave.touch.to_numpy() + (edge-lag)*1000
                lo,hi = origin-30*M,origin-5*M
                answers = {arm:lookup(arms[arm],lo,hi) for arm in ARMS}
                labels = dict(window=w,lag=lag,edge=edge)
                report = wave[["touch","side"]].assign(**labels)
                for arm in ARMS:
                    side = answers[arm]
                    silent = side==0
                    tags = {}
                    if arm in history:
                        h = history[arm]
                        n = count_in(h.t,lo,hi)
                        denied = count_in(h.loc[h.reason=="cooldown","t"],lo,hi)
                        right = count_in(h.loc[(h.reason=="cooldown")&(h.direction==1),"t"],lo,hi)
                        tags.update(no_candidate=silent&(n==0),suppressed=silent&(denied>0),
                                    below_filter=silent&(n>0)&(denied==0),
                                    suppressed_same=silent & (np.where(truth==1,right,denied-right)>0))
                        check(np.array_equal(tags["no_candidate"]|tags["below_filter"]|tags["suppressed"],
                                             silent),"unexplained omission")
                        if lag in PRIMARY:
                            report[arm+"_candidates"] = n
                            report[arm+"_blocked"] = denied
                    if lag in PRIMARY and arm in "KVCH":
                        report[arm] = side
                    for name,d in (("all",0),("up",1),("down",-1)):
                        take = truth==d if d else np.ones(len(truth),bool)
                        correct = int(np.sum(take&(side==truth)))
                        opposite = int(np.sum(take&(side==-truth)))
                        miss = int(np.sum(take&silent))
                        size = int(take.sum())
                        check(size==correct+opposite+miss,"response split")
                        extra = {k:int(np.sum(take&v)) for k,v in tags.items()}
                        records.append(dict(**labels,method=arm,group=name,waves=size,
                                            correct=correct,opposite=opposite,miss=miss,
                                            recall=correct/size,**extra))
                        if arm in "KVC":
                            before = answers["H"]==truth
                            after = side==truth
                            overlap.append(dict(**labels,method=arm,group=name,
                                retained=int(np.sum(take&before&after)),gained=int(np.sum(take&~before&after)),
                                lost=int(np.sum(take&before&~after)),neither=int(np.sum(take&~before&~after))))
                if lag in PRIMARY:
                    ledgers.append(report)
    return pd.DataFrame(records),pd.DataFrame(overlap),pd.concat(ledgers,ignore_index=True)
