"""Cover every UTC date once. Selection is independent of all direction and endpoint results."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import pandas as pd
import numpy as np
from spot.mismatch.fetch import get
from ...base import OLD,START,T0,END,M,previous,check,save,dump,inputs
from ...independent import verify_files
from .fill import LOCAL,ALL,SELECT,PRIOR,known


def inventory(first,rest):
    existing = known()
    verify_files(LOCAL,"FILL")
    blocks = []
    for name,base,raw,pin in [("old",OLD,OLD/"tape.csv","days.csv"),
                              ("timing",PRIOR,PRIOR/"tape.csv","days.csv"),
                              ("price",SELECT,first,"days.csv"),
                              ("other",LOCAL,rest,"missing.csv")]:
        proof = pd.read_csv(base/pin)
        tab = pd.read_csv(raw)
        check(proof.date.tolist()==tab.date.tolist() and tab.date.is_unique and
              proof.sha256.equals(tab.sha256),name)
        check(tab.decimal_sha.equals(tab.seconds_sha) and tab.backwards.eq(0).all(),"double decoding")
        blocks.append(tab[["date","sha256","bytes","records","jumps"]].assign(source=name))
    full = pd.concat(blocks,ignore_index=True)
    for field in ("sha256","bytes","records","jumps"):
        check(full.groupby("date")[field].nunique().eq(1).all(),field)
    check(len(full)==903+520+585+70 and set(full.date)==set(ALL) and len(existing)==1026,"coverage")
    by_date = full.drop_duplicates("date").set_index("date").loc[ALL].copy()
    by_date["copies"] = full.groupby("date").size()
    return by_date.reset_index()


def paired(frame):
    previous("exposure-files.csv","exposure/days.csv","exposure/changed.csv")
    old = pd.read_csv(OLD/"exposure-files.csv")
    exceptional = set(frame.loc[frame.difference.ne(0)|frame["empty"].gt(0),"date"])
    hits = set(old.loc[old.group=="outlier","day"])
    controls = set(old.loc[old.group=="matched","day"])
    check(hits<=exceptional and len(hits)==19 and len(controls)==19 and not controls&exceptional,
          "previous controls")
    possible = set(ALL)-exceptional-controls
    pairs = old.drop_duplicates("day")[["day","pair","group"]].assign(reused=1)
    pending = []
    for event in sorted(exceptional-hits):
        take = [d for d in possible if d[:7]==event[:7]]
        check(take,"no unused control")
        ref = min(take,key=lambda d:(abs(int(d[-2:])-int(event[-2:])),d))
        possible.remove(ref)
        pending.extend([(event,event,"outlier",0),(ref,event,"matched",0)])
    more = pd.DataFrame(pending,columns=pairs.columns)
    used = pd.concat([pairs,more],ignore_index=True)
    check(used.day.is_unique and set(used.loc[used.group=="outlier","day"])==exceptional,
          "pair coverage")
    return used


def run(minutes,first,rest,dest):
    p,_ = inputs(minutes)
    calendar = inventory(first,rest)
    a = p[(T0-START)//M:(END-START)//M].reshape(len(ALL),1440,7)
    check(np.array_equal(a[:,:,4]>0,a[:,:,6]>0),"volume vs activity")
    calendar["minutes"] = a[:,:,6].sum(1)
    calendar["difference"] = calendar.records-calendar.minutes
    calendar["empty"] = (a[:,:,6]==0).sum(1)
    pairs = paired(calendar)
    extra = calendar.difference.ne(0)
    blank = calendar["empty"].gt(0)
    proof = dict(first_day=ALL[0],last_day=ALL[-1],days=len(calendar),copies=int(calendar.copies.sum()),
                 duplicated_days=int((calendar.copies>1).sum()),records=int(calendar.records.sum()),
                 day_count_mismatch=int(extra.sum()),zero_bar_days=int(blank.sum()),
                 zero_bars=int(calendar["empty"].sum()),equal_total_with_zero_bars=int((~extra&blank).sum()),
                 investigated=len(pairs),additional_pairs=int((pairs.reused==0).sum()//2))
    dest.mkdir(parents=True,exist_ok=False)
    save(calendar,dest/"daily.csv")
    save(pairs,dest/"pairs.csv")
    dump(proof,dest/"summary.json")
    print(proof)


def tasks(folder,cache):
    daily = pd.read_csv(folder/"daily.csv")
    roster = pd.read_csv(folder/"pairs.csv")
    pd.testing.assert_frame_equal(paired(daily),roster,check_exact=True)
    reference = daily.set_index("date").sha256.to_dict()
    for r in roster.itertuples():
        if r.reused:
            continue
        for kind in ["trades","aggTrades","1m"]:
            yield cache,r.day,r.pair,r.group,kind,reference[r.day] if kind=="trades" else None


def fetch(folder,cache,dest):
    cache.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        rec = list(pool.map(get,tasks(folder,cache)))
    z = pd.DataFrame(rec,columns=["day","pair","group","kind","sha256","bytes","url"])
    check(z.url.is_unique and (z.bytes>0).all(),"files")
    save(z,dest)
    print(len(z),"additional official daily files",z.bytes.sum(),"bytes")


if __name__=="__main__":
    {"run":run,"fetch":fetch}[sys.argv[1]](*map(Path,sys.argv[2:]))
