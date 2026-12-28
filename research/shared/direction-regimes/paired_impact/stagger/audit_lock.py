"""Independent trigger reconstruction, as-of side and rank audit, and post-lock timing attribution."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from onset_clock.audit_lock import (BASE,MIN,DAY,START,CUTS,SLIDE,rebuild,decisions,logistic)
from ..independent import HOME,verify_files,output,demand

FOLDER = HOME/"stagger"
CLOCKS = ["K","L","R"]


def conditions(p,s):
    m = np.arange(len(p))
    gap = lambda tab:np.maximum.accumulate(np.where(tab[:,4]>0,-1,m))
    valid = (gap(p)<m-60)&(np.roll(gap(s),2)<m-62)&(m>=62)
    hi = SLIDE(p[:,1],11).max(axis=1)
    lo = SLIDE(p[:,2],11).min(axis=1)
    quiet = np.r_[np.zeros(10,bool),(hi-lo)*500<=lo]
    prior = SLIDE(p[:,6],31)[:,:30].sum(axis=1)
    above = np.r_[np.zeros(30,bool),15*p[30:,6]>=prior]
    surge = above&~np.roll(above,1)
    return valid,quiet,surge


def reconstruct(ok,q,a):
    points = {}
    points["K"] = np.flatnonzero(ok&q&a)
    eligible = {"L":np.flatnonzero(ok&~q&a),"R":np.flatnonzero(ok&q&~np.roll(q,1)&~a)}
    gaps = {"K":np.zeros(len(points["K"]),int)}
    for tag,idx in eligible.items():
        before = idx[:,None]-np.arange(1,6)
        rule = (q if tag=="L" else a&~q)&ok
        x = rule[before]
        keep = x.any(1)
        points[tag] = idx[keep]
        gaps[tag] = np.argmax(x[keep],axis=1)+1
    return points,gaps


def score(p,s,i,fit):
    x = np.vstack([rebuild(p,s,u) for u in np.array_split(i,max(1,len(i)//2000+1))])
    z = (x-np.array(fit["mean"]))/fit["sd"]
    a = np.c_[np.ones(len(i)),np.maximum(-4,np.minimum(z,4))]
    raw = np.round(10**8*(logistic(a@fit["up"])-logistic(a@fit["down"]))).astype(int)
    r,b,f = (np.sign(x[:,k]).astype(int) for k in (0,2,5))
    return raw,dict(outside=(np.abs(z)>4).sum(1),last=r,fade1=-r,move15=b,fade15=-b,
                    flow5=f,counter5=-f,long=np.ones(len(i),int),short=-np.ones(len(i),int))


def verify_lock(p,s,rules):
    hist = pd.read_csv(FOLDER/"locked/state.csv.gz")
    fitted = json.loads((BASE/"locked/models.json").read_text())
    points,gaps = reconstruct(*rules)
    last = {k:0 for k in CLOCKS}
    checked = cuts = 0
    for lo,hi,block in zip(CUTS[:-1],CUTS[1:],fitted["fits"],strict=True):
        end = CUTS[-1] if lo>=CUTS[-2] else CUTS[-2]
        for k in CLOCKS:
            i = points[k]
            when = START+i*MIN
            take = (when>=lo-120*DAY)&(when<hi)&(when+37*MIN<=end)
            t = when[take]
            raw,cols = score(p,s,i[take],block["full"])
            count,ge,status,last[k] = decisions(t,raw,lo,last[k])
            cols.update(prior=count,ge=ge,reason=status,t=t,distance=gaps[k][take],
                        score=raw,direction=np.sign(raw))
            test = hist[(hist.clock==k)&(hist.block==lo)]
            local = t>=lo
            for col,vec in cols.items():
                demand(np.array_equal(vec[local],test[col].to_numpy()),(k,lo,col))
            checked += len(test)
            # One actual output per half-year and clock with input data physically cut.
            position = np.flatnonzero(local&(status=="send"))[0]
            j = i[take][position]
            partial = score(p[:j+1],s[:j-1],np.array([j]),block["full"])[0]
            demand(partial[0]==raw[position],"as-of score")
            length = 100
            prefix_p = p[j-length:j+1]
            prefix_s = np.zeros_like(prefix_p)
            prefix_s[:-2] = s[j-length:j-1]
            clipped = reconstruct(*conditions(prefix_p,prefix_s))
            demand(clipped[0][k][-1]==length and
                   clipped[1][k][-1]==gaps[k][take][position],"as-of qualification")
            cuts += 1
    demand(checked==len(hist),"candidate cardinality")
    picked = hist[(hist.reason=="send")&(hist.t>=CUTS[2])].reset_index(drop=True)
    pd.testing.assert_frame_equal(picked,pd.read_csv(FOLDER/"locked/selected.csv"),check_exact=True)
    return dict(candidates=checked,selected=len(picked),prefix_checks=cuts,differences=0)


def order(rules,dest):
    # The independent events are used here only, after all choices have been locked.
    valid,quiet,active = rules
    events = pd.read_csv(HOME/"breakdown/lead_windows.csv.gz")
    table = pd.read_csv(FOLDER/"locked/state.csv.gz")
    chosen = {}
    for k in ("L","R"):
        g = table[table.clock==k]
        chosen[k] = g.set_index("t").reason.to_dict()
    out = []
    for row in events[events.stage=="disjoint"].itertuples():
        last = (row.touch+row.edge*1000-START-row.lag*1000)//MIN-5
        beg = (row.touch+row.edge*1000-START-row.lag*1000+MIN-1)//MIN-30
        lo,hi = (CUTS[2],CUTS[5]) if row.window=="primary" else (CUTS[5],CUTS[6])
        span = np.arange(max(beg,(lo-START)//MIN),min(last,(hi-START)//MIN-37)+1)
        j = span[valid[span]]
        q,a = j[quiet[j]],j[active[j]]
        demand(len(q)==row.quiet and len(a)==row.shock,"event conditions")
        gaps = a[:,None]-q
        demand((gaps!=0).all(),"overlap")
        left,right = gaps[gaps>0],-gaps[gaps<0]
        desc = dict(window=row.window,lag=row.lag,edge=row.edge,touch=row.touch,side=row.side,
                    qa=int(left.min()) if len(left) else -1,aq=int(right.min()) if len(right) else -1)
        for code in ("L","R"):
            states = [chosen[code].get(START+int(x)*MIN) for x in j]
            desc[code+"_any"] = int(any(states))
            desc[code+"_sent"] = int("send" in states)
        out.append(desc)
    df = pd.DataFrame(out)
    u,v = df.qa>0,df.aq>0
    x,y = df.qa.between(1,5),df.aq.between(1,5)
    data = df.assign(total=1,only_qa=u&~v,only_aq=~u&v,both_orders=u&v,
                     qa5=x,aq5=y,both5=x&y,neither5=~(x|y))
    keys = ["window","lag","edge"]
    counts = data.groupby(keys)[["total","only_qa","only_aq","both_orders","qa5","aq5","both5",
                                  "neither5","L_any","R_any","L_sent","R_sent"]].sum()
    counts.to_csv(dest,mode="x")
    print(counts.to_string())


def run(folder,proof,dest):
    verify_files(HOME,"STAGGER")
    verify_files(HOME,"ATTRIBUTION")
    pins = json.loads((BASE/"months.json").read_text())["hashes"]
    for f in ("perp.npy","spot.npy"):
        demand(sha256((folder/f).read_bytes()).hexdigest()==pins[f],f)
    p,s = [np.load(folder/f,mmap_mode="r",allow_pickle=False) for f in ("perp.npy","spot.npy")]
    raw = conditions(p,s)
    report = verify_lock(p,s,raw)
    output(report,proof)
    print(report)
    order(raw,dest)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
