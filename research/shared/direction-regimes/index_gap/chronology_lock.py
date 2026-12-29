"""Replay one sorted stream. Selector has no price, outcome, original control or future inputs."""
from collections import defaultdict
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path
import sys
import pandas as pd
from .base import HERE,DAY,M,DATES,verify,save,check,dump

FIELDS=["t","block","window","side","clocks","passed"]
COOL=60*M
MAX_AGE=7*DAY


@dataclass(frozen=True)
class Candidate:
    t:int
    block:int
    window:str
    side:int
    clocks:str
    passed:int


class Selector:
    """Keep P and Q cooldowns independent. A match is consumed even when Q is suppressed."""
    def __init__(self):
        self.block=None
        self.pending=defaultdict(list)
        self.last={"P":0,"Q":0}
        self.seen=0

    def update(self,r):
        check(r.t>self.seen and r.t%M==0 and r.side in (-1,1) and r.passed in (0,1)
              and r.block<=r.t and (self.block is None or r.block>=self.block),"candidate order")
        self.seen=r.t
        if r.block!=self.block:
            self.pending.clear()
            self.block=r.block
        waiting=self.pending[r.side,r.clocks]
        if r.passed:
            waiting.append(r.t)
            arm="P"
            anchor=0
        else:
            j=bisect_right(waiting,r.t-COOL)-1
            if j<0 or r.t-waiting[j]>MAX_AGE:
                return None
            arm="Q"
            anchor=waiting.pop(j)
        prior=self.last[arm]
        kept=int(not prior or r.t-prior>=COOL)
        if kept:
            self.last[arm]=r.t
        return dict(t=r.t,block=r.block,window=r.window,side=r.side,clocks=r.clocks,arm=arm,
                    anchor=anchor,age=(r.t-anchor)//M if anchor else 0,previous=prior,kept=kept)


def stream():
    part=pd.read_csv(HERE/"rank-lock/decisions.csv.gz",usecols=FIELDS)
    return [Candidate(*vals) for vals in part[FIELDS].itertuples(index=False,name=None)]


def select(events):
    model=Selector()
    for event in events:
        record=model.update(event)
        if record is not None:
            yield record


def followup(decisions):
    """Retrospective status is derived only after the original P and Q records have been written."""
    taken={r.anchor:r.t for r in decisions.itertuples(index=False) if r.arm=="Q"}
    ends=dict(zip(DATES[:-1],DATES[1:],strict=True))
    check(len(taken)==(decisions.arm=="Q").sum(),"reused")
    report=[]
    for r in decisions.itertuples(index=False):
        if r.arm!="P":
            continue
        reply=taken.pop(r.t,0)
        status="claimed" if reply else ("expired" if r.t+MAX_AGE<ends[r.block] else "block_end")
        report.append(dict(t=r.t,window=r.window,side=r.side,claimed_by=reply,status=status))
    check(not taken,"unknown pass")
    return pd.DataFrame(report)


def run(dest):
    verify("PAIR_LOCK","PAIR_ASSIGNMENT_AUDIT","CHRONOLOGY_DESIGN")
    check(not dest.exists(),"new output directory")
    all_events=stream()
    table=pd.DataFrame(select(all_events))
    check(len(all_events)==183019 and (table.arm=="P").sum()==2204,"all pass decisions")
    dest.mkdir()
    save(table,dest/"decisions.csv")
    status=followup(table)
    save(status,dest/"followup.csv")
    size=table.groupby(["window","arm","side"]).kept.agg(["size","sum"]).reset_index()
    save(size,dest/"counts.csv")
    summary=dict(raw=len(all_events),P=len(status),Q=len(table)-len(status),suppressed=int(table.kept.eq(0).sum()),
                 unresolved=int(status.claimed_by.eq(0).sum()))
    dump(summary,dest/"facts.json")
    print(summary)


if __name__=="__main__":
    run(Path(sys.argv[1]))
