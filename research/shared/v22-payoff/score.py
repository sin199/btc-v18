"""Settlement from sealed decisions only. Missing arrivals never count as abstentions."""
import json
from pathlib import Path
import sys

import numpy as np

from collect import START, TEST, H, F
from feed import records, table, emit, sha

ARMS = ("P","S","J","plus")
DAYS = 168
N = DAYS*6


def settle(a,t,s,delay=1):
    i = (t-START)//F+delay
    p,q = a[i,0],a[i+5,3]
    if not np.isfinite(p+q):
        return (np.nan,)*6
    gross = (q-p)*s*1e4/p
    turnover = 1+q/p
    return p,q,gross,gross-7*turnover,gross-15*turnover,turnover


def weights(seed):
    starts = np.random.default_rng(seed).integers(DAYS,size=(10000,24))
    days = (starts[:,:,None]+np.arange(7)).reshape(-1,DAYS)%DAYS
    return np.array([np.bincount(d,minlength=DAYS) for d in days])


def interval(x,draw):
    rows = x.reshape(DAYS,6)
    n = draw @ np.isfinite(rows).sum(1)
    total = draw @ np.nansum(rows,axis=1)
    valid = total[n>0]/n[n>0]
    if not len(valid):
        return np.nan,np.nan,0
    lo,hi = np.quantile(valid,[1/240,239/240])
    return lo,hi,len(valid)


def mean(x):
    return np.nanmean(x) if np.isfinite(x).any() else np.nan


def clean(row):
    return [x if isinstance(x,str) or np.isfinite(x) else None for x in row]


def compare(name,x,draw,predict_n,changed,late):
    lo,hi,valid = interval(x,draw)
    n = int(np.isfinite(x).sum())
    enough = (predict_n>=.95*N*4 and n>=.98*N and valid>=9900 and
              changed>=(50 if name=="plus" else 100))
    best_excluded = np.nan
    stress = True
    if name=="plus":
        day = np.nansum(x.reshape(DAYS,6),axis=1).argmax()
        best_excluded = mean(np.delete(x.reshape(DAYS,6),day,axis=0))
        stress = (best_excluded>0 and np.isfinite(late).sum()>=.98*changed and mean(late)>0)
    verdict = ("INSUFFICIENT" if not enough else "PASS" if lo>0 and stress else "FAIL")
    return clean((name,n,changed,mean(x),lo,hi,valid,best_excluded,verdict))


def evaluate(w,choices,forecasts,a,out):
    assert len(choices)==N and len(forecasts)==N*4
    out.mkdir()
    filled = np.zeros((4,N),bool)
    side = np.zeros((4,N),int)
    at = np.full((4,N),-1,dtype=np.int64)
    fallback = np.zeros((4,N),bool)
    values = np.full((4,N,7),np.nan)
    ledger = []
    for i,row in enumerate(choices):
        block = int(row["block"])
        assert block==TEST+(i+(N if w=="B" else 0))*4*H
        for k,name in enumerate(ARMS):
            key = name if k<3 else "J"
            state = "missing"
            t = s = forced = None
            z = values[k,i]
            if row[key]:
                t,s = int(row[key]),int(row[key+"_s"])
                assert (t-block) in range(0,4*H,H) and s in (-1,1)
                at[k,i],side[k,i] = t,s
                forced = int(row[key+"_forced"])
                fallback[k,i] = bool(forced)
                if k==3 and row["plus"]=="0":
                    state = "abstain"
                    z[2:] = 0
                else:
                    assert k!=3 or row["plus"]=="1"
                    filled[k,i] = True
                    z[:6] = settle(a,t,s)
                    z[6] = settle(a,t,s,2)[3]
                    state = "priced" if np.isfinite(z[3]) else "unpriced"
            ledger.append([block,name,state,t,s,forced,*clean(z)])
    table(out/"ledger.csv","block arm state T side forced entry close gross net pressure turnover late_net",ledger)

    # The two timing comparisons use an identical set of blocks.
    net = values[:,:,3]
    common = np.isfinite(net[:3]).all(0)
    plus = filled[3] & np.isfinite(net[3])
    valid = np.isfinite(net)
    summary = []
    for k,name in enumerate(ARMS):
        use = plus if k==3 else common
        gross,paid,fees,turn,late = values[k,use,2:].T
        n = len(gross)
        yes = gross>0
        summary.append(clean((name,filled[k].sum(),(filled[k]&valid[k]).sum(),
                              (fallback[k]&filled[k]).sum(),n,(side[k,use]>0).sum(),yes.sum(),
                              mean(yes),mean(gross[yes]),mean(gross[~yes]),(paid>0).sum(),
                              mean(gross),mean(paid),mean(fees),
                              gross.sum()/turn.sum() if n else np.nan,
                              np.isfinite(late).sum(),mean(late))))
    table(out/"summary.csv","arm selected priced forced evaluated long right accuracy "
          "mean_right mean_wrong positive_net gross net pressure break_even_per_side n_late late_net",summary)

    errors = []
    n_pred = sum(bool(z["p"]) for z in forecasts)
    for r in forecasts:
        if r["p"]:
            g = settle(a,int(r["T"]),1)[2]
            if np.isfinite(g):
                p,u,d = (float(r[key]) for key in ("p","U","D"))
                y = .5*(1+np.sign(g))
                errors.append(((p-y)**2,abs(p*u+(1-p)*d-abs(g)),
                               abs((u+d)/2-abs(g)),(p*u-(1-p)*d-g)**2,
                               ((2*p-1)*(u+d)/2-g)**2))
    err = np.array(errors).reshape(-1,5)
    table(out/"forecast.csv","predictions priced brier mae_abs_joint mae_abs_symmetric "
          "mse_signed_joint mse_signed_symmetric", [clean((n_pred,len(err),*(mean(col) for col in err.T)))])
    tests,attrib = [],[]
    draws = weights(22081 if w=="A" else 22082)
    for k,tag in enumerate(("J-P","J-S")):
        change = common & (at[k]!=at[2])
        diff = np.where(common,net[2]-net[k],np.nan)
        tests.append(compare(tag,diff,draws,n_pred,int(change.sum()),None))
        attrib.append(clean((tag,change.sum(),mean(diff[change]),(diff[change]>0).sum(),
                             mean(net[2,change]),mean(net[k,change]),
                             (side[k,change]!=side[2,change]).sum())))
    tests.append(compare("plus",net[3],draws,n_pred,int(plus.sum()),values[3,plus,6]))
    table(out/"tests.csv","contrast blocks changed_or_active mean_bp low high valid "
          "without_best_day verdict",tests)
    table(out/"changed.csv","contrast blocks difference_bp wins J_bp control_bp opposite",attrib)
    print(w,n_pred,summary,tests)
    return {x[0]:x[-1] for x in tests}


def main(inputs,frozen,dest):
    assert __debug__
    for file,h in json.loads((frozen/"manifest.json").read_text()).items():
        assert sha(frozen/file)==h
    assert json.loads((inputs/"quality.json").read_text())["bars"]==sha(inputs/"bars.npy")
    a = np.load(inputs/"bars.npy",allow_pickle=False)
    choices = list(records(frozen/"choices.csv"))
    forecasts = list(records(frozen/"predictions.csv.gz"))
    assert len(choices)==N*2 and len(forecasts)==N*8
    dest.mkdir()
    selections = {}
    for j,name in enumerate(("A","B")):
        selections[name] = evaluate(name,choices[N*j:N*(j+1)],
                                    forecasts[4*N*j:4*N*(j+1)],a,dest/name)
    emit(dest/"verdict.json",dict(segments=selections,
            timing=all(r["J-P"]==r["J-S"]=="PASS" for r in selections.values()),
            economic=all(r["plus"]=="PASS" for r in selections.values())))


if __name__=="__main__":
    main(*map(Path,sys.argv[1:]))
