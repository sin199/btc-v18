"""Independent side labels, separate logistic roots, direct history counts and exact price scores."""
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from onset_clock.audit_lock import (BASE, DAY, MIN, CUTS, START, inputs, decisions, rebuild, refit, logistic)
from ..independent import demand, output


def target(p, ix):
    """Distances (integer cents) and the side on the first touched bar."""
    out = []
    for span in np.array_split(ix, 1+len(ix)//4096):
        prior = p[span-1,3]
        px = p[span[:,None]+np.arange(36)]
        levels = (prior+499)//500
        s = []
        for delay in [3,6]:
            past = px[:,:delay]
            bad = np.maximum(past[:,:,1].max(1)-prior,prior-past[:,:,2].min(1)) >= levels
            bars = px[:,delay:delay+30]
            x = bars[:,0,0:1]
            step = (x+499)//500
            pos = bars[:,:,1]-x >= step
            neg = x-bars[:,:,2] >= step
            first = (pos|neg).argmax(axis=1)
            loc = np.arange(len(span)),first
            # With no contact, argmax returns 0, which also fails the minimum wait.
            direction = pos[loc].astype(int)-neg[loc].astype(int)
            s.append(np.where(bad|(first<5),0,direction))
        out.append(np.column_stack([*s,np.where(s[0]+s[1]==2,1,np.where(s[0]+s[1]==-2,-1,0))]))
    return np.vstack(out)


def direct(ranks, scores, lo, history, stored):
    live = ranks>=lo
    demand(np.array_equal(stored.t,ranks[live]), "candidate order")
    tests = {}
    for name,level in scores.items():
        n,ge,status,history[name] = decisions(ranks,level,lo,history[name])
        tests["prior_"+name] = n
        tests["ge_"+name] = ge
        tests["reason_"+name] = status
        tests["score_"+name] = level
        tests["take_"+name] = status=="send"
        tests[name] = np.sign(level)
    for k,values in tests.items():
        demand(np.array_equal(values[live],stored[k]),(lo,k))


def offline(model, locked, dest):
    """Reproduce all on-clock information, rank and cooldown from published visible inputs."""
    data = np.load(model/"visible.npy",allow_pickle=False)
    plans = pd.read_csv(locked/"candidates.csv.gz")
    fits = json.loads((model/"weights.json").read_text())
    old = json.loads((BASE/"locked/models.json").read_text())
    fields = fits["features"]
    demand(tuple(fields)==data.dtype.names[3:] and fields==old["features"],"predictors")
    X = np.column_stack([data[k] for k in fields])
    start = data["t"]
    demand(np.all(np.diff(start)>0) and np.all(start%MIN==0),"grid")
    live = dict.fromkeys("SOF",0)
    checked = 0
    for b,stop,f,g in zip(CUTS[:-1],CUTS[1:],fits["fits"],old["fits"],strict=True):
        right = CUTS[-1] if b==CUTS[-2] else CUTS[-2]
        demand(b==f["block"]==g["block"],"training lock")
        sel = (start>=b-120*DAY)&(start<stop)&(start+37*MIN<=right)
        t = start[sel]
        view = X[sel]
        scores = {}
        for k,w in [("S",f["model"]),("O",g["full"])]:
            scaled = (view-w["mean"])/w["sd"]
            z = np.column_stack([np.ones(len(t)),np.minimum(4,np.maximum(-4,scaled))])
            scores[k] = np.rint(100000000*(logistic(z@w["up"])-logistic(z@w["down"]))).astype(int)
        scores["F"] = np.array([round(Fraction((int(a)-int(v))*100000000,int(a)))
                                  for a,v in zip(data["then_close"][sel],data["now_close"][sel],strict=True)])
        z = plans[plans.block==b]
        direct(t,scores,b,live,z)
        demand((z.window==("recent" if right==CUTS[-1] else "primary")).all(),"window")
        for fname,k,l in [("r1","last","fade1"),("r15","move15","fade15"),("f5","flow5","counter5")]:
            side = np.sign(data[fname][sel][t>=b])
            demand(np.array_equal(side,z[k]) and np.array_equal(-side,z[l]),k)
        demand((z.long==1).all() and (z.short==-1).all(),"constant baseline")
        checked += len(z)
    actual = pd.read_csv(locked/"roster.csv.gz")
    pd.testing.assert_frame_equal(actual,plans[plans.take_S|plans.take_O|plans.take_F].reset_index(drop=True),
                                  check_exact=True)
    demand(checked==len(plans) and plans.t.is_unique,"row count")
    output(dict(choices=checked,scores=3*checked,unique_anchors=len(actual),s=int(plans.take_S.sum()),
                o=int(plans.take_O.sum()),f=int(plans.take_F.sum()),disagreements=0),dest)


def audit(source, model, locked, report):
    signature = json.loads((BASE/"months.json").read_text())["hashes"]
    for name in ("perp.npy","spot.npy"):
        demand(sha256((source/name).read_bytes()).hexdigest()==signature[name],name)
    p,s = [np.load(source/(k+".npy"),allow_pickle=False,mmap_mode="r") for k in ("perp","spot")]
    ix,flags,_ = inputs(p,s)
    stamps = START+ix*MIN
    features = np.vstack([rebuild(p,s,r) for r in np.array_split(ix,len(ix)//3000+1)])
    folds = pd.read_csv(model/"training.csv")
    fits = json.loads((model/"weights.json").read_text())
    logged = pd.read_csv(locked/"candidates.csv.gz")
    seen = np.load(model/"visible.npy",allow_pickle=False)
    want = (stamps>=CUTS[0]-120*DAY)&flags[:,0]
    demand(np.array_equal(stamps[want],seen["t"]) and np.array_equal(p[ix[want],3],seen["now_close"])
           and np.array_equal(p[ix[want]-15,3],seen["then_close"]),"as of prices")
    recomputed = features[want]
    np.testing.assert_allclose(recomputed,np.column_stack([seen[k] for k in fits["features"]]),
                               atol=1e-10,rtol=1e-11)
    rows = []
    for begin,end,r,trained in zip(CUTS[:-1],CUTS[1:],folds.itertuples(),fits["fits"],strict=True):
        cutoff = begin-121*DAY
        demand(r.block==begin==trained["block"] and r.cutoff==cutoff and r.lo==begin-661*DAY
               and cutoff+DAY==r.rank_start==begin-120*DAY, "information gap")
        past = p[:(cutoff-START)//MIN]
        original = np.flatnonzero((stamps>=r.lo)&(ix<=len(past)-37))
        # Running count, independent of the rolling minimum in training.
        gaps = np.r_[0,np.cumsum(past[:,4]==0)]
        ii = ix[original]
        take = original[gaps[ii+37]==gaps[ii]]
        it = ix[take]
        lab = target(past,it)
        sign = lab[:,2]
        demand(len(it)==r.n and r.discarded==len(ii)-len(it) and stamps[take[0]]==r.first
               and stamps[take[-1]]==r.last and r.last+37*MIN<=cutoff and
               r.up==sum(sign==1) and r.down==sum(sign==-1) and r.neither==sum(sign==0)
               and (lab[:,0]!=0).sum()==r.fast and (lab[:,1]!=0).sum()==r.slow, "label totals")
        digest = sha256(np.column_stack([stamps[take],lab]).astype("<i8").tobytes()).hexdigest()
        demand(digest==r.labels_sha256,"label identity")
        # Column-major sums and numerical rather than analytic derivatives.
        x = np.asfortranarray(features[take])
        mu,sd = x.mean(0),x.std(0)
        sd[sd==0] = 1
        spec = trained["model"]
        np.testing.assert_allclose(mu,spec["mean"],rtol=1e-11,atol=1e-11)
        np.testing.assert_allclose(sd,spec["sd"],rtol=1e-11,atol=1e-11)
        z = np.column_stack([np.ones(len(x)),np.clip((x-mu)/sd,-4,4)])
        test = flags[:,0]&(stamps>=begin)&(stamps<end)&(stamps+37*MIN <=
              (CUTS[-1] if begin==CUTS[-2] else CUTS[-2]))
        X = np.column_stack([np.ones(int(test.sum())),np.clip((features[test]-mu)/sd,-4,4)])
        prob = []
        for code,direction in [("up",1),("down",-1)]:
            w,g = refit(z,(sign==direction).astype(float))
            err = np.max(np.abs(w-spec[code]))
            demand(err<1e-8 and g<1e-6, "independent model")
            prob.append(logistic(X@w))
        target_score = np.rint((prob[0]-prob[1])*1e8).astype(int)
        stored = logged[logged.block==begin]
        demand(np.array_equal(stamps[test],stored.t) and np.array_equal(target_score,stored.score_S),
               ("independent prediction",begin))
        rows.append(dict(block=int(begin),train_count=len(it),labels_sha256=digest,
                    scored=len(stored),last_label_end=int(r.last+37*MIN),rank_from=int(r.rank_start)))
    output(dict(heads=2*len(rows),gradient_below=1e-6,coefficient_error_below=1e-8,
           folds=rows,label_instances=sum(x["train_count"] for x in rows),
           k_features=len(seen),out_of_block_scores=len(logged),mismatches=0),report)


if __name__=="__main__":
    {"model":audit,"ranks":offline}[sys.argv[1]](*map(Path,sys.argv[2:]))
