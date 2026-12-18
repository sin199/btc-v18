"""Post-hoc breakdown of silent and busy periods. No threshold reselection."""
import argparse
from contextlib import chdir
from pathlib import Path
import subprocess
import tempfile

from stability import (HERE, ROOT, D, N, SEGMENTS, STOP, baseline, build, checked, load,
                       np, pd, process, targets, rematch)
from verify08 import read, schedule


def explain(frame,b,k,lo,hi,detail):
    events = [x for x in targets(b[:,4],b[:,1],hi) if x[0]>=lo+12]
    test = frame[~frame.cal]
    lookup = test.set_index("i")
    sent = schedule(test)
    matched = rematch(events,sent)
    for seg,part in test.groupby("seg"):
        cut = part.cut.unique().item()
        start,end = seg*D,(seg+30)*D
        above = part[(part.side!=0)&(part.score>=cut)]
        alerts = [i for i in sent if start<=i<end]
        reasons = dict(no_window=0,missing=0,below_or_tie=0,opposite_only=0,cooldown=0,used=0,early=0)
        ratios = []
        for (e,s,first,window),row in zip(events,matched.itertuples(),strict=True):
            if not start<=e<end:
                continue
            eligible = [i for i in window if i+3<=first and i<hi-12]
            ready = lookup.loc[[i for i in eligible if i in lookup.index]]
            cross = ready[(ready.side!=0)&(ready.score>=ready.cut)]
            same = cross[cross.side==s]
            if len(ready):
                ratios.append((ready.score/ready.cut).max())
            reason = ("early" if row.lead_s>=615 else "no_window" if not eligible else
                      "missing" if ready.empty else "below_or_tie" if cross.empty else
                      "opposite_only" if same.empty else "cooldown" if not set(same.index)&sent.keys()
                      else "used")
            reasons[reason] += 1
            detail.append(dict(venue=k,seg=seg,e=e,side=s,first=first,
                         utc_close=pd.to_datetime(b[e,0]+300000,unit="ms"),
                         matched_i=row.i,reason=reason,slots=len(eligible),valid=len(ready),
                         above=len(cross),same=len(same),best_score_ratio=(ready.score/ready.cut).max()))
        yield dict(venue=k,seg=seg,utc_open_start=pd.to_datetime(b[start,0],unit="ms").date(),
                   cal_cut=cut,test_q98=part.score.quantile(.98),raw=len(above),sent=len(alerts),
                   active_days=len(set(i//D for i in alerts)),events=sum(reasons.values()),
                   median_best_ratio=np.median(ratios),**reasons)


def main(out):
    if not __debug__ or out.exists():
        raise RuntimeError("Use assertions and a new directory")
    for name in ("INPUTS.sha256","SHA256SUMS"):
        subprocess.run(["sha256sum","--quiet","-c",name],check=True,cwd=HERE)
    recent = read("results/scores.csv.gz")
    prior = read("earlier/alerts.csv")
    rows,detail = [],[]
    with tempfile.TemporaryDirectory() as folder:
        temp = Path(folder).resolve()
        candidate = temp/"onset"
        candidate.mkdir()
        build(candidate)
        subprocess.run(["g++","-O3","-std=c++17","-shared","-fPIC",str(checked("paths.cpp")),
                        "-o",str(temp/"calc.so")],check=True)
        for k in ("bn","okx"):
            with chdir(ROOT):
                b = load(k)
            _,frame,test = process(k,b,*baseline(k,b,temp),candidate,SEGMENTS)
            old = prior[prior.venue==k]
            np.testing.assert_array_equal(test[test.Onset!=0].Onset,old[old.Onset!=0].Onset)
            np.testing.assert_array_equal(test[test.Onset!=0].i,old[old.Onset!=0].i)
            rows.extend(explain(frame,b,k,95*D,STOP,detail))
            rows.extend(explain(recent[recent.venue==k],b,k,STOP,N,detail))
    events = pd.DataFrame(detail)
    assert not events.duplicated(["venue","e"]).any()
    a = read("audit/events.csv")
    joined = events.merge(a,on=["venue","seg","e","side","first"],validate="1:1",suffixes=("","_ref"))
    assert len(joined)==len(a)==(events.seg>=275).sum()
    np.testing.assert_array_equal(joined.reason=="early",joined.Onset_early)
    np.testing.assert_equal(joined.matched_i.to_numpy(),joined.Onset.to_numpy())
    out.mkdir(parents=True)
    pd.DataFrame(rows).to_csv(out/"coverage.csv",index=False)
    events.to_csv(out/"events.csv",index=False)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    main(parser.parse_args().output.resolve())
