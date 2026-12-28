"""Reassemble full 37-minute paths per source, including all crossings of midnight."""
from collections import Counter
from pathlib import Path
import sys
import numpy as np

from onset_clock.audit_market import breach,seen
from ...independent import demand, read, output, OLD, verify_files
from ..learn import ROOT,SEL
from ..audit_latency import keys
from ..audit_market import retrieve
from .inbox import HERE


def audit(old,price,extra,proofs,scores,result):
    verify_files(HERE,"LOCK")
    verify_files(ROOT,"MARKET")
    prior = {int(r["t"]):int(r["previous"]) for r in read(HERE/"bars.csv.gz")}
    data = {(int(r["t"]),int(r["lag"])):{k:int(v) for k,v in r.items()} for r in read(scores)}
    demand(len(data)==len(prior)*6==sum(1 for _ in read(scores)),"price keys")
    calendar = {r["date"]:r for r in read(SEL/"integrity/calendar/daily.csv")}
    totals = Counter()
    table = keys()
    repeated = {(int(r["t"]),int(r["lag"])):r for r in read(ROOT/"market/quotes.csv.gz")
                if int(r["lag"]) in (210,270,390)}
    for tag,cache,manifest in (("old",old,OLD/"tape.csv"),("selector",price,SEL/"tape.csv"),
                               ("additional",extra,ROOT/"trades.csv")):
        roster,subset = table[tag]
        blocks = retrieve(cache,tag,roster,subset,manifest,calendar,proofs)
        for t in subset:
            base = prior.pop(t)
            tape = np.concatenate([blocks[t+60000*j] for j in range(37)],axis=0)
            for offset in range(90,391,60):
                r = data.pop((t,offset))
                x,a,_ = seen(tape,offset,0)
                y,b,_ = seen(tape,offset+1800,0)
                pre = breach(tape[:offset],base)[0]
                when,d = breach(tape[offset:offset+1800],x)
                obs = dict(t=t,lag=offset,entry=x,entry_ms=a,end=y,end_ms=b,pre_sec=pre,
                           hit_sec=when,first_side=d)
                demand(obs==r,(tag,t,offset))
                if (t,offset) in repeated:
                    v = repeated.pop((t,offset))
                    demand(all(int(v[k])==j for k,j in obs.items()),"common lag")
                    totals["shared"] += 1
                totals["pairs"] += 1
                totals["missing_entry"] += int(not x)
                totals["missing_end"] += int(not y)
                totals["barriers"] += 2
        del blocks
    demand(not repeated and not prior and not data,"unread")
    output(dict(**totals,errors=0),result)


if __name__=="__main__":
    audit(*map(Path,sys.argv[1:]))
