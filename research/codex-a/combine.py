"""Deterministic combination on closed-bar decisions. No access to outcomes."""
import numpy as np

RULES = ("P", "B", "P+B", "E", "ED", "EDF", "P+EDF", "A")


def cooldown(i, side):
    result = np.zeros(len(i), dtype=np.int8)
    last = -10
    for j in np.flatnonzero(side):
        if i[j] > last + 6:
            result[j] = side[j]
            last = i[j]
    return result


def combine(frame):
    i, p, b, d, e, f = (frame[k].to_numpy(dtype=int) for k in ("i","P","B","D","E","F"))
    assert (np.diff(i)>0).all()
    assert np.isin(np.c_[p,b,d,e,f], [-1,0,1]).all()
    ed = np.where(e==d, e, 0)
    edf = np.where(ed==f, ed, 0)
    veto = (p!=0) & (d==-p) & (f==-p)
    # sign on {-1,0,1} sums coalesces agreement and cancels a tie.
    merged = np.sign(p+edf)
    candidates = dict(P=p, B=b, E=e, ED=ed, EDF=edf, A=np.where(veto, 0, merged))
    candidates["P+B"] = np.sign(p+b)
    candidates["P+EDF"] = merged
    out = frame.copy()
    out["conflict_B"] = (p*b==-1)
    out["conflict_EDF"] = (p*edf==-1)
    out["veto"] = veto
    for name in RULES:
        proposal = candidates[name]
        out["raw_"+name] = proposal
        out["sent_"+name] = cooldown(i, proposal)
    assert np.array_equal(out.sent_P, p) and np.array_equal(out.sent_B, b)
    return out
