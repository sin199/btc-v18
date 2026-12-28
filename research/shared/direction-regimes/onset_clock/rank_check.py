"""Compare candidate availability and ranks under two archives at the locked weights only."""
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .audit_lock import rebuild, decisions
from .exposure import eligibility, replacement
from .features import CLOCKS, COLUMNS, matrix
from .predict import points, walk
from .source import ROOT, M, DAY, DATES, SPANS, load, check, save, dump
from .tape import check_files


LOCK = ROOT/"locked"
ORDER = ["window","clock","t","block","score","direction","prior","ge","reason"]


def independent_scores(x,fit):
    def probability(side):
        weights = np.array(fit[side])
        # Direct intercept and slope accumulation; compare before ranking.
        val = np.full(len(x),weights[0])
        for c,w in enumerate(weights[1:]):
            z = (x[:,c]-fit["mean"][c])/fit["sd"][c]
            val += w*np.clip(z,-4.,4.)
        return 1/(1+np.exp(-val))
    return np.rint(1e8*(probability("up")-probability("down"))).astype(np.int64)


def replay(p,s,source):
    table,stats = eligibility(p,s)
    authority = json.loads((ROOT/"exposure/audit.json").read_text())
    check(stats==authority[source],source)
    frozen = json.loads((LOCK/"models.json").read_text())
    check(frozen["features"]==COLUMNS,"feature order")
    rows = []
    ix = table.i.to_numpy()
    t = table.t.to_numpy()
    main = matrix(p,s,ix)
    via_slices = np.vstack([rebuild(p,s,q) for q in np.array_split(ix,29)])
    np.testing.assert_allclose(main,via_slices,atol=1e-12,rtol=1e-12)
    free,previous = dict.fromkeys(CLOCKS,0),dict.fromkeys(CLOCKS,-60*M)
    n_score = 0
    for start,end,model in zip(DATES[:-1],DATES[1:],frozen["fits"],strict=True):
        check(model["block"]==start,"as-of version")
        label = "primary" if start<SPANS["recent"][0] else "recent"
        loc = np.flatnonzero((t>=start-120*DAY)&(t<end)&(t+37*M<=SPANS[label][1]))
        scores = points(main[loc],model["full"])
        ref = independent_scores(via_slices[loc],model["full"])
        np.testing.assert_array_equal(scores,ref)
        n_score += len(scores)
        for name in CLOCKS:
            subset = table[name].to_numpy()[loc]
            when = t[loc[subset]]
            z = scores[subset]
            first,free[name] = walk(when,z,start,free[name])
            past,g,e,previous[name] = decisions(when,ref[subset],start,previous[name])
            check(free[name]==previous[name]+60*M,"timer")
            frame = pd.DataFrame(first,columns=["j","prior","ge","reason"])
            j = frame.pop("j").to_numpy()
            np.testing.assert_array_equal(j,np.flatnonzero(when>=start))
            for k,v in zip(["prior","ge","reason"],[past,g,e],strict=True):
                np.testing.assert_array_equal(frame[k],v[j])
            rows.append(frame.assign(window=label,clock=name,t=when[j],block=start,
                                     score=z[j],direction=np.sign(z[j]))[ORDER])
        print("matched",source,start,flush=True)
    all_rows = pd.concat(rows).sort_values(["clock","t"],ignore_index=True)
    if source=="original":
        states = pd.read_csv(LOCK/"states.csv.gz")[ORDER].sort_values(["clock","t"],ignore_index=True)
        pd.testing.assert_frame_equal(all_rows,states,check_exact=True)
    check(not all_rows.duplicated(["clock","t"]).any(),"duplicate opportunity")
    summary = dict(clocked=len(all_rows),scores_with_history=n_score,
                   rows_sha256=sha256(all_rows.to_csv(index=False,lineterminator="\n").encode()).hexdigest())
    return all_rows,summary


def compare(original,other,out):
    overlap = pd.read_csv(ROOT/"exposure/overlap.csv")
    data = original.merge(other,on=["window","clock","block","t"],how="outer",
                          validate="one_to_one",suffixes=("_old","_new"),indicator=True)
    common = data._merge.eq("both")
    fields = ["score","direction","prior","ge","reason"]
    for k in fields:
        data[k+"_diff"] = common & data[k+"_old"].ne(data[k+"_new"])
    added = data._merge.eq("right_only")
    lost = data._merge.eq("left_only")
    changed = (~common)|data.score_diff|data.direction_diff|data.ge_diff|data.prior_diff|data.reason_diff
    original_sent = data.reason_old.eq("send")
    alt_sent = data.reason_new.eq("send")
    data["one_dispatch"] = original_sent^alt_sent
    data["reversed"] = original_sent & alt_sent & data.direction_diff
    data["first_added"] = alt_sent & ~original_sent
    data["removed"] = original_sent & ~alt_sent
    data["sent"] = original_sent
    data["alt_sent"] = alt_sent
    data["old_eligible"],data["new_eligible"] = ~added,~lost
    data["common"] = common
    data["any_diff"] = changed
    data["selection_changed"] = ((data.reason_old.isin(["send","cooldown"]))^
                                 (data.reason_new.isin(["send","cooldown"])))
    for k in ["score","direction","prior","ge","reason","any"]:
        data["sent_"+k+"_diff"] = data[k+"_diff"] & original_sent
    counts = ["old_eligible","new_eligible","common","sent","alt_sent","removed","first_added",
              "reversed","selection_changed"]+[k for k in data if k.endswith("_diff")]
    results = data.groupby(["window","clock"],sort=True)[counts].sum().reset_index()
    report = overlap[overlap.stage=="send"].set_index(["window","clock"])
    for row in results.itertuples():
        info = report.loc[(row.window,row.clock)]
        check(row.sent==info.n and row.sent_score_diff<=info.feature_changed,
              "direct score exposure")
        check(max(row.sent_prior_diff,row.sent_ge_diff)<=info.prior_pool_exposure+info.feature_changed,
              "unexpected change in ranking inputs")
    # Only rows with differences and consequences need per-row inspection.
    full = data.loc[changed & ((original_sent|alt_sent)|data.reason_diff|data.score_diff|~common)]
    save(full.sort_values(["clock","t"]),out/"trace.csv")
    save(results,out/"summary.csv")
    print(results.to_string(index=False))


def run(folder,out):
    check_files("DESIGN","LOCK","MEASURE","MARKET","RESULTS")
    p,s = load(folder,"perp.npy"),load(folder,"spot.npy")
    alt,_,_,_ = replacement(ROOT/"exposure",p)
    a,first = replay(p,s,"original")
    b,second = replay(alt,s,"alternative")
    out.mkdir(exist_ok=False,parents=True)
    compare(a,b,out)
    dump(dict(original=first,alternative=second),out/"validation.json")


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
