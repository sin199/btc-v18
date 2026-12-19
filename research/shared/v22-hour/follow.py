"""Post-result attribution only. No fitting or alternative trading rules."""
import csv
import gzip
from math import fsum, isclose
from pathlib import Path
import sys

from market import write_table


def split(frozen,results,dest):
    effects, payouts, gaps = [], [], []
    for name in ("E","L"):
        with gzip.open(frozen/name/"clock.csv.gz","rt") as f:
            missing = [r for r in csv.DictReader(f) if not r["H"]]
        def count(k):
            return sum(int(row[k]) for row in missing)
        both = sum(r["recent_gap"]==r["volume_gap"]=="1" for r in missing)
        recent = count("recent_gap")-both
        past = count("volume_gap")-both
        gaps.append((name,len(missing),recent,past,both,len(missing)-recent-past-both,
                     count("partial_gap"),count("basis_gap"),count("H_hour_gap")))

        with (results/name/"calls.csv").open() as f:
            priced = [r for r in csv.DictReader(f) if r["d30"]]
        kept = [x for x in priced if x["keep"]=="1"]
        dropped = [x for x in priced if x["keep"]=="0"]
        added = [x for x in priced if x["gained"]=="1"]
        for subset,seq in (("all",priced),("keep",kept),("reject",dropped),("gained",added)):
            yes = [float(x["gross_bp"]) for x in seq if x["d30"]=="1"]
            no = [float(x["gross_bp"]) for x in seq if x["d30"]=="0"]
            positive = sum(float(x["net_bp"])>0 for x in seq)
            assert all(x>0 for x in yes) and all(x<=0 for x in no)
            n = len(seq)
            payouts.append((name,subset,n,len(yes),positive,
                            fsum(yes)/len(yes) if yes else None,fsum(no)/len(no) if no else None,
                            fsum(yes)/n if n else None,fsum(no)/n if n else None))
        if priced:
            def contribution(group):
                return fsum(float(x["net_bp"]) for x in group)/len(priced)
            before = contribution(priced)
            expected = before*len(kept)/len(priced)
            after = contribution(kept)
            assert isclose(after-before,-contribution(dropped),abs_tol=1e-10)
            effects.append((name,len(priced),len(kept),before,expected,after,
                            expected-before,after-expected,after-before))
    dest.mkdir()
    write_table(dest/"missing.csv","window missing recent_only prior_only both neither "
                "partial_overlap basis_overlap hour_overlap",gaps)
    write_table(dest/"payoff.csv","window group priced correct positive_net win_gross_bp "
                "other_gross_bp win_contribution_bp other_contribution_bp",payouts)
    write_table(dest/"count.csv","window priced kept all_bp random_bp selected_bp "
                "count_effect_bp selection_effect_bp total_change_bp",effects)


if __name__=="__main__":
    assert __debug__
    split(*map(Path,sys.argv[1:]))
