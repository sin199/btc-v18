"""Train on earlier decisions only. No quote tables, test targets or costs are inputs."""
from bisect import bisect_left, insort
from collections import deque
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from scipy.special import expit
from .source import check, digest, load, save, dump, M, DAY, DATES, SPANS, PARENT, END, START
from .features import CLOCKS, COLUMNS, SIMPLE, candidate, matrix, simple

OLD = PARENT/"position/locked/votes.csv.gz"
H_HASH = "e2414821f8d9b3b26db5d3b920a4a1bade1e1798e494142e305f5965bccc0347"
SIZE = {"full":17, "U":15}


def fit_head(x, y):
    # Newton steps; intercept is column 0, excluded from the L2 penalty.
    w = np.zeros(x.shape[1])
    penalty = np.r_[0.,np.full(len(w)-1,50.)]
    for _ in range(40):
        p = expit(x@w)
        g = x.T@(p-y) + penalty*w
        if np.max(abs(g)) < 1e-8:
            return w
        H = (x.T*(p*(1-p)))@x + np.diag(penalty)
        w -= np.linalg.solve(H,g)
    raise ValueError("optimizer failed to converge")


def design(x, mu, sd):
    return np.column_stack([np.ones(len(x)),np.clip((x-mu)/sd,-4,4)])


def estimate(x, plus, minus):
    mu = x.mean(axis=0)
    sd = x.std(axis=0)
    sd[sd==0] = 1
    A = design(x,mu,sd)
    return dict(mean=mu.tolist(),sd=sd.tolist(),up=fit_head(A,plus).tolist(),
                down=fit_head(A,minus).tolist())


def points(x, fit):
    A = design(x,np.array(fit["mean"]),np.array(fit["sd"]))
    spread = expit(A@fit["up"])-expit(A@fit["down"])
    return np.rint(spread*10**8).astype(np.int64)


def train(block, candidates, x, past):
    cutoff = block-121*DAY
    times = candidates.t.to_numpy()
    ids = np.flatnonzero((times>=block-661*DAY)&(times+37*M<=cutoff))
    i = candidates.i.to_numpy()[ids]
    check(len(ids)>0 and i.max()+37<=len(past),"future training price")
    # Require complete volume over [T,T+37m), including both training endpoints.
    active = np.lib.stride_tricks.sliding_window_view(past[:,4],37)[i].min(axis=1)>0
    i = i[active]
    fast = past[i+33,0]-past[i+3,0]
    slow = past[i+36,0]-past[i+6,0]
    plus = (fast>0)&(slow>0)
    minus = (fast<0)&(slow<0)
    ids = ids[active]
    data = dict(block=block,lo=block-661*DAY,cutoff=cutoff,rank_start=block-120*DAY,
                first=int(times[ids[0]]),last=int(times[ids[-1]]),n=len(i),
                discarded=int((~active).sum()),long=int(plus.sum()),short=int(minus.sum()))
    out = {tag:estimate(x[ids,:n],plus,minus) for tag,n in SIZE.items()}
    return data,out


def walk(t, score, reference_end, next_free):
    """Ranks use every strictly earlier same-side candidate, including suppressed calls."""
    order = {1:[], -1:[]}
    queue = deque()
    rows = []
    for j,(now,s) in enumerate(zip(t,score,strict=True)):
        while queue and queue[0][0]<now-120*DAY:
            _,direction,old = queue.popleft()
            values = order[direction]
            values.pop(bisect_left(values,old))
        side = int(np.sign(s))
        history = order.get(side,[])
        ge = len(history)-bisect_left(history,abs(s))
        if now>=reference_end:
            if not side:
                code = "flat"
            elif len(history)<100:
                code = "short_history"
            elif ge>=48:
                code = "rank"
            elif now<next_free:
                code = "cooldown"
            else:
                code = "send"
                next_free = now+60*M
            rows.append((j,len(history),ge,code))
        if side:
            insort(history,abs(s))
            queue.append((now,side,abs(s)))
    return rows,next_free


def locked_h():
    check(digest(OLD)==H_HASH, "old direction pin")
    v = pd.read_csv(OLD,usecols=["panel","window","t","O"]).query("panel=='H'").sort_values("t")
    v = v.rename(columns={"panel":"clock","O":"direction"})
    check(len(v)==737 and v.t.is_unique and (v.t.diff().dropna()>=60*M).all(), "H clock")
    return v


def predict(p,s,until=END):
    table,counts = candidate(p,s)
    t = table.t.to_numpy()
    x = matrix(p,s,table.i.to_numpy())
    timers = {code:0 for code in CLOCKS}
    periods,models,actions = [],[],[]
    # Candidate populations for ranks include past ineligible output tails.
    for block,stop in zip(DATES[:-1],DATES[1:],strict=True):
        if block>=until:
            break
        window = "primary" if block<SPANS["recent"][0] else "recent"
        train_end = (block-121*DAY-START)//M
        data,fit = train(block,table,x,p[:train_end])
        periods.append(data)
        models.append(dict(block=block,**fit))
        ids = np.flatnonzero((t>=block-120*DAY)&(t<min(stop,until))&
                             (t+37*M<=SPANS[window][1]))
        full = points(x[ids], fit["full"])
        u = points(x[ids,:SIZE["U"]], fit["U"])
        for code in CLOCKS:
            sel = table[code].to_numpy()[ids]
            loc = ids[sel]
            score = full[sel]
            logged,timers[code] = walk(t[loc],score,block,timers[code])
            row = pd.DataFrame(logged, columns=["j","prior","ge","reason"])
            j = row.pop("j").to_numpy(dtype=np.int64)
            active = loc[j]
            row["t"] = t[active]
            row["block"] = block
            row["window"] = window
            row["clock"] = code
            row["score"] = score[j]
            row["direction"] = np.sign(score[j]).astype(int)
            row["score_U"] = u[sel][j]
            row["U"] = np.sign(row.score_U).astype(int)
            row[SIMPLE] = simple(x[active])
            actions.append(row)
    state = pd.concat(actions,ignore_index=True).sort_values(["t","clock"],ignore_index=True)
    selected = state.loc[state.reason=="send"].copy()
    h = locked_h()[["clock","window","t","direction"]]
    view = pd.concat([selected[["clock","window","t","direction"]],h[h.t<until]], ignore_index=True)
    view = view.sort_values(["t","clock"],ignore_index=True)
    check(not view.duplicated(["t","clock"]).any(), "clock collision")
    for method,g in view.groupby("clock"):
        check((g.t.diff().dropna()>=60*M).all() and (abs(g.direction)==1).all(),method)
    return counts,pd.DataFrame(periods),models,state,view


def run(folder,out):
    check(not out.exists(),"use a fresh output directory")
    p,s = [load(folder,x+".npy") for x in ("perp","spot")]
    totals,periods,models,actions,view = predict(p,s)
    out.mkdir(parents=True)
    dump(dict(candidate=totals,features=COLUMNS,fits=models),out/"models.json")
    save(periods,out/"training.csv")
    save(actions,out/"states.csv.gz")
    save(view,out/"selected.csv")
    disposition = actions.groupby(["window","clock","reason"]).size().reset_index(name="n")
    save(disposition,out/"reasons.csv")
    print(view.groupby(["window","clock","direction"]).size().unstack())
    print("distinct",view.t.nunique())


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
