"""Independent scalar features, as-of windows, and a numerical stationarity solution for both heads."""
from hashlib import sha256
import gzip
import json
import math
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from scipy.optimize import root

BASE = Path(__file__).resolve().parent
B = (1733011200000,1748736000000,1764547200000,1780272000000,1796083200000)


def need(x,reason):
    if not x:
        raise ValueError(reason)


def verify(*stems):
    for key in stems:
        for line in (BASE/(key+".sha256")).read_text().splitlines():
            stamp,rel = line.split()
            need(sha256((BASE/rel).read_bytes()).hexdigest()==stamp,rel)


def inputs(a,h):
    def positive(x):
        return min(1.,max(0.,x))
    if not h.minute_ok:
        return None
    venues = []
    for side in range(2):
        rows = a[:,side,:]
        if min(rows[:,6])<0 or not any(rows[:5,6]) or not any(rows[-5:,6]):
            return None
        initial = next(int(v[0]) for v in rows if v[6])
        last = initial
        pieces = []
        total = int(sum(rows[:,4]))
        for start in range(0,len(rows),5):
            z = rows[start:start+5]
            final = next((int(v[3]) for v in z[::-1] if v[6]),last)
            motion = min(1.,max(-1.,(final-last)*10000/(last*3)))
            delta = sum(2*int(v[5])-int(v[4]) for v in z)
            pieces.append((motion,delta))
            last = final
        venues.append(((last-initial)*10000/initial,total,pieces))
    def ordered(order):
        out = [(h.close-c)*1e4/c for c in (h.before1,h.before15,h.before60)]
        out += [v[0] for v in venues]
        out += [sum(k[1] for k in v[2])/v[1] for v in venues]
        for i in range(2):
            both = [0.,0.,0.]
            for u,v in zip(order,order[1:]):
                r,f = venues[i][2][u]
                other = venues[1-i][2][u][0]
                d = (f>0)-(f<0)
                w = f/venues[i][1]
                lead = positive((r-other)*d)
                follow = positive(venues[1-i][2][v][0]*d)
                retreat = positive(-d*venues[i][2][v][0])
                both[0] += w*lead*follow
                both[1] += w*lead*retreat
                both[2] += w*(1.-positive(r*d))*retreat
            out.extend(both)
        return out
    seq = list(range(len(rows)//5))
    return ordered(seq),ordered(sorted(seq,key=lambda j:j%2))


def make(a,history):
    x,w,e = [],[],[]
    missing = [float("nan")]*13
    for row,h in zip(a,history.itertuples(),strict=True):
        pair = inputs(row,h)
        early = inputs(row[:50],h)
        x.append(pair[0] if pair else missing)
        w.append(pair[1] if pair else missing)
        e.append(early[0] if early else missing)
    x = np.array(x)
    return {"X":x,"D":x[:,7:],"A":x[:,:7],"P":x[:,:5],"J":np.array(w),"E":np.array(e)}


def solve(x,v,y,saved):
    center = x.T.copy().mean(axis=1)
    scale = x.T.copy().std(axis=1)
    scale[scale==0] = 1
    np.testing.assert_allclose(center,saved["mean"],rtol=1e-13,atol=1e-13)
    np.testing.assert_allclose(scale,saved["sd"],rtol=1e-13,atol=1e-13)
    def transform(z):
        return np.column_stack((np.ones(len(z)),((z-center)/scale).clip(-4,4)))
    design = transform(x)
    pred,error,grad = [],[],[]
    for positive,key in [(1,"up"),(-1,"down")]:
        labels = (y==positive)*1.
        def gradient(theta):
            p = 1/(1+np.exp(-design.dot(theta)))
            return (p-labels)@design+np.r_[0,50*theta[1:]]
        theta = root(gradient,np.zeros(design.shape[1]),method="lm",
                     options={"ftol":1e-13,"xtol":1e-13}).x
        error.append(float(max(abs(theta-saved[key]))))
        grad.append(float(max(abs(gradient(theta)))))
        pred.append(1/(1+np.exp(-(transform(v)@theta))))
    need(max(error)<1e-8 and max(grad)<1e-6,"independent fit")
    return np.rint((pred[0]-pred[1])*1e8).astype(int),max(error),max(grad)


def run(out):
    verify("SOURCES","MODEL","LOCK")
    with gzip.open(BASE/"feed/paired.npy.gz","rb") as f:
        a = np.load(f,allow_pickle=False)
    history = pd.read_csv(BASE/"feed/history.csv")
    past = pd.read_csv(BASE/"feed/past.csv")
    lock = BASE/"locked"
    stats = pd.read_csv(lock/"training.csv")
    models = json.loads((lock/"models.json").read_text())
    calls = pd.read_csv(lock/"votes.csv.gz")
    raw = pd.read_csv(BASE.parent/"onset_clock/locked/selected.csv")
    sample = raw[raw.t>=B[0]]
    np.testing.assert_array_equal(calls[["clock","t","O"]],sample[["clock","t","direction"]])
    t = history.t.to_numpy()
    np.testing.assert_array_equal(t,np.unique(raw.t))
    f = make(a,history)
    saved = pd.read_csv(lock/"features.csv.gz")
    np.testing.assert_array_equal(t,saved.t)
    expected = np.column_stack((f["X"],f["J"][:,7:],f["E"]))
    np.testing.assert_allclose(expected,saved.iloc[:,3:].to_numpy(),atol=1e-12,rtol=1e-12,equal_nan=True)
    usable = np.isfinite(f["X"][:,0])
    early = np.isfinite(f["E"][:,0])
    np.testing.assert_array_equal(usable,saved.valid80)
    np.testing.assert_array_equal(early,saved.valid50)
    # One example per block: eliminate all later seconds physically, including seconds of
    # overlapping windows. Only rows whose full input already exists are supplied.
    limits,seen,err,grads,rounding = [],0,[],[],0
    for j,lo in enumerate(B[:-1]):
        hi = B[j+1]
        cutoff = lo-86400000
        eligible = past.loc[past.t+2220000<=cutoff]
        valid = eligible.active.values & usable[:len(eligible)] & early[:len(eligible)]
        train = np.flatnonzero(valid)
        u = eligible.iloc[train]
        labels = ((u.open33>u.open3)&(u.open36>u.open6))*1-((u.open33<u.open3)&(u.open36<u.open6))*1
        new = calls[calls.t.between(lo,hi,inclusive="left")]
        seen += len(new)
        ix = t.searchsorted(new.t)
        np.testing.assert_array_equal(t[ix],new.t)
        need((new.start==lo).all() and set(new.window)=={"primary" if j<3 else "recent"},"period")
        expected = [lo,hi,t[train[-1]]+2220000,new.t.min(),len(eligible),len(u),
                    np.count_nonzero(labels==1),np.count_nonzero(labels==-1),new.t.nunique()]
        np.testing.assert_array_equal(stats.iloc[j],expected)
        need((new.t.min()-expected[2])>=86400000 and models["fits"][j]["start"]==lo,"purge")
        i = ix[0]
        one = inputs(a[i,:80],next(history.iloc[[i]].itertuples()))
        other = inputs(a[i,:50],next(history.iloc[[i]].itertuples()))
        if one:
            np.testing.assert_array_equal(f["X"][i],one[0])
        if other:
            np.testing.assert_array_equal(f["E"][i],other[0])
        limits.append(dict(start=lo,n=len(u),test_rows=len(new),gap_minutes=int((new.t.min()-expected[2])//60000)))
        for name,m in f.items():
            good = np.isfinite(m[ix,0])
            z = np.zeros(len(new),int)
            z[good],er,gr = solve(m[train],m[ix[good]],labels.values,models["fits"][j]["params"][name])
            err.append(er)
            grads.append(gr)
            diff = abs(z-new["score_"+name].to_numpy())
            rounding += int((diff!=0).sum())
            need(max(diff)<=1,"quantization")
            np.testing.assert_array_equal(np.where(z!=0,np.sign(z),new.O),new[name])
        x,d = new.score_X.to_numpy(),new.score_D.to_numpy()
        np.testing.assert_array_equal(np.where((np.sign(x)==np.sign(d)) & (x!=0),np.sign(x),0),new.G)
        for tag,values in [("long",np.ones(len(ix))),("move15",history.close.values[ix]-history.before15.values[ix]),
                           ("perp",f["A"][ix,5]),("spot",f["A"][ix,6])]:
            other = {"long":"short","move15":"fade15","spot":"fade_spot","perp":"fade_perp"}[tag]
            np.testing.assert_array_equal(new[tag],np.sign(np.nan_to_num(values)))
            np.testing.assert_array_equal(new[other],-new[tag])
    need(seen==len(calls),"missing block")
    report = dict(ranked_rows=seen,features=len(t),regression_heads=len(err)*2,
                  worst_coefficient_error=max(err),worst_gradient=max(grads),
                  integer_score_differences=rounding,side_differences=0,blocks=limits)
    with out.open("x") as f:
        json.dump(report,f,sort_keys=True,indent=2)
        f.write("\n")
    print(report)


if __name__=="__main__":
    run(Path(sys.argv[1]))
