"""Counterfactual sensitivity to corrected past bars. Does not read or compute strategy outcomes."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from onset_clock.features import candidate, matrix, COLUMNS
from onset_clock.predict import points, walk
from onset_clock.audit_lock import decisions
from ..base import START, M, DAY, inputs, check, save, dump, digest
from ..independent import verify_files
from .audit_learn import target
from .learn import DATES, RECENT, PHASE, ROOT, SEL, training, fingerprint


def past(b,table,x,p):
    end = (b-121*DAY-START)//M
    clip = p[:end]
    model,stat = training(b,table,x,clip)
    # Reconstruct label identity with direct distances and independent volume counts.
    i = table.i.to_numpy()
    rows = i[(i>=(b-661*DAY-START)//M)&(i+37<=end)]
    missing = np.r_[0,np.cumsum(clip[:,6]==0)]
    active = rows[missing[rows+37]==missing[rows]]
    labels = target(clip,active)
    stamp = START+active*M
    check(fingerprint(np.column_stack([stamp,labels]))==stat["labels_sha256"],"label replay")
    return model,pd.Series(labels[:,2],index=stamp)


def sample(p,s):
    table,_ = candidate(p,s)
    x = matrix(p,s,table.i.to_numpy())
    ix = table.index[table.K]
    out = pd.DataFrame(x[ix],columns=COLUMNS,index=table.loc[ix,"t"].to_numpy())
    return table,x,out


def compute(panel,treat):
    _,_,market = panel
    next_free = last_sent = 0
    frames = []
    for b,stop,model in zip(DATES[:-1],DATES[1:],treat,strict=True):
        window = "primary" if b<RECENT else "recent"
        pack = market[(market.index>=b-120*DAY)&(market.index<stop)&
                      (market.index+37*M<=PHASE[window][1])]
        t = pack.index.to_numpy()
        score = points(pack.to_numpy(),model)
        send,next_free = walk(t,score,b,next_free)
        n,g,status,last_sent = decisions(t,score,b,last_sent)
        idx = np.flatnonzero(t>=b)
        raw = pd.DataFrame(send,columns=["ix","prior","ge","reason"])
        check(np.array_equal(raw["ix"],idx) and np.array_equal(raw.reason,status[idx]) and
              np.array_equal(raw.prior,n[idx]) and np.array_equal(raw["ge"],g[idx]),"chronological rank")
        frames.append(pd.DataFrame(dict(block=b,window=window,score=score[idx],
                         d=np.sign(score[idx]),reason=status[idx],prior=n[idx],ge=g[idx]),index=t[idx]))
    return pd.concat(frames)


def changes(baseline,other,key):
    for w in PHASE:
        base = baseline[baseline.window==w]
        copy = other[other.window==w]
        common = base.index.intersection(copy.index)
        x,y = base.loc[common],copy.loc[common]
        selected_old = base[base.reason=="send"]
        selected_new = copy[copy.reason=="send"]
        keep = selected_old.index.intersection(selected_new.index)
        yield dict(scope=key,window=w,old_candidates=len(base),copy_candidates=len(copy),
            added=len(copy)-len(common),removed=len(base)-len(common),common=len(common),
            score_changed=int((x.score!=y.score).sum()),sign_changed=int((x.d!=y.d).sum()),
            original_cooldown=int((base.reason=="cooldown").sum()),
            copy_cooldown=int((copy.reason=="cooldown").sum()),reason_changed=int((x.reason!=y.reason).sum()),
            old_n=len(selected_old),copy_n=len(selected_new),retained=len(keep),
            dropped=len(selected_old)-len(keep),new=len(selected_new)-len(keep),
            flipped=int((base.loc[keep].d!=copy.loc[keep].d).sum()))


def run(minutes,dest):
    verify_files(ROOT,"LOCK")
    verify_files(SEL/"integrity","CHECKED")
    path = minutes/"perp.npy"
    checksum = digest(path)
    p,s = inputs(minutes)
    original = json.loads((ROOT/"model/weights.json").read_text())["fits"]
    corrections = pd.read_csv(SEL/"integrity/overall/discrepancies.csv")
    alt = np.array(p,copy=True)
    idx = (corrections["at"].to_numpy()-START)//M
    new = corrections.filter(regex="^raw_").to_numpy()
    fixed = (new[:,6]>0)&(new[:,4]>0)&(new[:,:4]>0).all(1)
    check(len(np.unique(idx))==272 and fixed.sum()==239 and not np.shares_memory(p,alt) and
          np.array_equal(p[idx],corrections.filter(regex="^kline_").to_numpy()),"isolated copy")
    alt[idx[fixed]] = new[fixed]
    u,v = sample(p,s),sample(alt,s)
    stats = []
    models = [[],[]]
    for b,spec in zip(DATES[:-1],original,strict=True):
        a,raw = past(b,*u[:2],p)
        c,rep = past(b,*v[:2],alt)
        for key in a:
            np.testing.assert_allclose(a[key],spec["model"][key],rtol=1e-10,atol=1e-10)
        models[0].append(a)
        models[1].append(c)
        shared = raw.index.intersection(rep.index)
        stats.append(dict(block=b,training_old=len(raw),training_copy=len(rep),
              removed=len(raw)-len(shared),added=len(rep)-len(shared),
              common_label_change=int((raw.loc[shared]!=rep.loc[shared]).sum()),
              up_old=int((raw==1).sum()),up_copy=int((rep==1).sum()),
              down_old=int((raw==-1).sum()),down_copy=int((rep==-1).sum())))
    baseline = compute(u,models[0])
    truth = pd.read_csv(ROOT/"locked/candidates.csv.gz").set_index("t")
    mapping = {"score":"score_S","d":"S","reason":"reason_S","prior":"prior_S","ge":"ge_S"}
    check(baseline.index.equals(truth.index),"base chronology")
    for col in baseline:
        check(np.array_equal(baseline[col],truth[mapping.get(col,col)]),col)
    counts,individual = [],[]
    for name,view,coeff in (("training",u,models[1]),("inputs",v,models[0]),("both",v,models[1])):
        result = compute(view,coeff)
        counts.extend(changes(baseline,result,name))
        delta = baseline[["d","reason"]].join(result[["d","reason"]],lsuffix="_base",rsuffix="_copy",how="outer")
        sent = (delta.reason_base=="send")|(delta.reason_copy=="send")
        diff = delta[sent&((delta.d_base!=delta.d_copy)|(delta.reason_base!=delta.reason_copy))]
        individual.append(diff.assign(scope=name,t=diff.index))
    check(digest(path)==checksum and np.array_equal(p[idx],corrections.filter(regex="^kline_").to_numpy()),
          "original changed")
    dest.mkdir(exist_ok=False,parents=True)
    save(pd.DataFrame(stats),dest/"training.csv")
    save(pd.DataFrame(counts),dest/"differences.csv")
    save(pd.concat(individual,ignore_index=True),dest/"alerts.csv")
    dump(dict(replaced_in_memory=int(fixed.sum()),kept_empty=int((~fixed).sum()),
         checked_series=4,locked_time_count=len(baseline),past_label_checks=12,
         original_sha256=checksum,scored_outcomes=False),dest/"check.json")
    print(pd.DataFrame(stats).to_string(index=False))
    print(pd.DataFrame(counts).to_string(index=False))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
