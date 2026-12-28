"""Freeze signed opportunities. At each cut, labels can see only the training prefix."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from onset_clock.source import START, DAY, M, END, DATES
from onset_clock.features import COLUMNS, SIMPLE, candidate, matrix, simple
from onset_clock.predict import points, walk, estimate
from ..base import CUT, RECENT, OLD, check, inputs, previous, save, dump
from ..independent import verify_files
from ..selector.choose import signed, HOME as SEL

ROOT = Path(__file__).resolve().parent
PHASE = {"primary":(DATES[0],RECENT), "recent":(RECENT,END)}
ARMS = "SOF"


def fingerprint(array):
    return sha256(np.ascontiguousarray(array,dtype="<i8").tobytes()).hexdigest()


def first_goal(prefix, indices, delay):
    """First side in minutes [5,30), prior to any opposite hit. Minute ties fail."""
    check(delay in (3,6) and len(indices) and indices.min() > 0 and
          indices.max()+37 <= len(prefix), "label coverage")
    anchor = prefix[indices-1,3]
    i = indices[:,None]
    before = i+np.arange(delay)
    clean = ((prefix[before,1].max(1)*500 < anchor*501) &
             (prefix[before,2].min(1)*500 > anchor*499))
    after = i+delay+np.arange(30)
    x = prefix[i+delay,0]
    hi = prefix[after,1]*500 >= 501*x
    lo = prefix[after,2]*500 <= 499*x
    pos = np.where(hi.any(1),hi.argmax(1),30)
    neg = np.where(lo.any(1),lo.argmax(1),30)
    return np.where(clean & (np.minimum(pos,neg)>=5), np.sign(neg-pos), 0)


def training(block, table, x, prefix):
    limit = block-121*DAY
    check(len(prefix)*M+START == limit, "training stop")
    use = table[(table.t>=block-661*DAY)&(table.t+37*M<=limit)]
    active = np.lib.stride_tricks.sliding_window_view(prefix[:,4],37)[use.i].min(1)>0
    kept = use.loc[active]
    ix = kept.i.to_numpy()
    a = first_goal(prefix,ix,3)
    b = first_goal(prefix,ix,6)
    y = np.where(a==b,a,0)
    check(np.any(y>0) and np.any(y<0), "both labels")
    spec = estimate(x[kept.index],y>0,y<0)
    t = kept.t.to_numpy()
    stats = dict(block=block, lo=block-661*DAY, cutoff=limit, rank_start=block-120*DAY,
                 first=int(t.min()), last=int(t.max()), n=len(t), discarded=len(use)-len(t),
                 up=int((y>0).sum()), down=int((y<0).sum()), neither=int((y==0).sum()),
                 fast=int((a!=0).sum()), slow=int((b!=0).sum()),
                 labels_sha256=fingerprint(np.column_stack([t,a,b,y])))
    check(stats["last"]+37*M<=limit and limit+DAY==stats["rank_start"], "gap")
    return spec,stats


def fit(minutes, target):
    previous("locked/models.json","locked/training.csv")
    p,s = inputs(minutes)
    table,_ = candidate(p,s)
    x = matrix(p,s,table.i.to_numpy())
    past = json.loads((OLD/"locked/models.json").read_text())
    orig = pd.read_csv(OLD/"locked/training.csv")
    check(COLUMNS==past["features"],"feature names")
    fits,records = [],[]
    for block,f in zip(DATES[:-1],past["fits"],strict=True):
        check(f["block"] == block, "fold")
        prefix = p[:(block-121*DAY-START)//M]
        spec,stat = training(block,table,x,prefix)
        for col in ("mean","sd"):
            np.testing.assert_allclose(spec[col],f["full"][col],atol=1e-11,rtol=1e-11)
        records.append(stat)
        fits.append(dict(block=block,model=spec))
    fold = pd.DataFrame(records)
    same = [col for col in orig.columns if col in fold]
    pd.testing.assert_frame_equal(orig[same],fold[same],check_exact=True)
    k = table[table.K & (table.t>=DATES[0]-120*DAY)]
    index = k.i.to_numpy()
    data = pd.DataFrame(x[k.index],columns=COLUMNS)
    data.insert(0,"then_close",p[index-15,3])
    data.insert(0,"now_close",p[index,3])
    data.insert(0,"t",k.t.to_numpy())
    target.mkdir(exist_ok=False,parents=True)
    dump(dict(features=COLUMNS,fits=fits),target/"weights.json")
    save(fold,target/"training.csv")
    # Exact binary floats support independent rounds at half ticks, no market ZIP in git.
    packed = data.to_records(index=False)
    with (target/"visible.npy").open("xb") as stream:
        np.save(stream,packed,allow_pickle=False)
    print(fold[["block","n","up","down","neither","fast","slow"]].to_string(index=False))


def lock(source, out):
    previous("locked/models.json","locked/states.csv.gz")
    verify_files(SEL,"CHOICES")
    own = json.loads((source/"weights.json").read_text())
    old = json.loads((OLD/"locked/models.json").read_text())
    table = pd.DataFrame.from_records(np.load(source/"visible.npy",allow_pickle=False))
    check(own["features"]==old["features"]==COLUMNS and table.t.is_monotonic_increasing and
          table.t.is_unique, "ordered inputs")
    timer = dict.fromkeys(ARMS,0)
    states = []
    for lo,stop,rec,orig in zip(DATES[:-1],DATES[1:],own["fits"],old["fits"],strict=True):
        w = "primary" if lo<RECENT else "recent"
        check(lo==rec["block"]==orig["block"], "cut")
        segment = table[(table.t>=lo-120*DAY)&(table.t<stop)&(table.t+37*M<=PHASE[w][1])]
        t = segment.t.to_numpy()
        x = segment[COLUMNS].to_numpy()
        spreads = dict(S=points(x,rec["model"]), O=points(x,orig["full"]),
                       F=np.array([signed(a,b) for a,b in zip(segment.then_close,segment.now_close,strict=True)]))
        now = np.flatnonzero(t>=lo)
        df = pd.DataFrame(dict(t=t[now],block=lo,window=w))
        df[SIMPLE] = simple(x[now])
        for tag,scores in spreads.items():
            rows,timer[tag] = walk(t,scores,lo,timer[tag])
            tmp = pd.DataFrame(rows,columns=["ix","prior_"+tag,"ge_"+tag,"reason_"+tag])
            check(np.array_equal(tmp.pop("ix"),now), "history")
            df = pd.concat([df,tmp],axis=1)
            df["score_"+tag] = scores[now]
            df[tag] = np.sign(scores[now])
        states.append(df)
    combined = pd.concat(states,ignore_index=True)
    ref = pd.read_csv(OLD/"locked/states.csv.gz").query("clock=='K'").reset_index(drop=True)
    f = pd.read_csv(SEL/"locked/ranks.csv.gz").query("clock=='K'").reset_index(drop=True)
    renamed = ref.rename(columns={"prior":"prior_O","ge":"ge_O","reason":"reason_O",
                                   "score":"score_O","direction":"O"})
    for earlier in (renamed,f):
        common = [k for k in earlier if k in combined]
        pd.testing.assert_frame_equal(combined[common],earlier[common],check_exact=True)
    check((combined.F==combined.fade15).all() and combined.t.is_unique, "same price rule")
    for code in ARMS:
        combined["take_"+code] = combined["reason_"+code]=="send"
        ss = combined.loc[combined["take_"+code]]
        check(ss[code].abs().eq(1).all() and (ss.t.diff().dropna()>=60*M).all(), "cooldown")
    roster = combined[combined[["take_"+i for i in ARMS]].any(axis=1)]
    totals = []
    for w,part in combined.groupby("window"):
        for code in ARMS:
            q = part[part["take_"+code]]
            totals.append(dict(window=w,method=code,n=len(q),long=int((q[code]==1).sum()),
               short=int((q[code]==-1).sum()),candidates=len(part),
               cooldown=int((part["reason_"+code]=="cooldown").sum()),
               common_S=int(q.take_S.sum()),common_O=int(q.take_O.sum()),common_F=int(q.take_F.sum()),
               differ_O=int((q[code]!=q.O).sum()),differ_F=int((q[code]!=q.F).sum())))
    out.mkdir(exist_ok=False,parents=True)
    save(combined,out/"candidates.csv.gz")
    save(roster,out/"roster.csv.gz")
    save(pd.DataFrame(totals),out/"counts.csv")
    print(len(roster),"distinct timestamps")
    print(pd.DataFrame(totals).to_string(index=False))


if __name__=="__main__":
    {"fit":fit,"lock":lock}[sys.argv[1]](*map(Path,sys.argv[2:]))
