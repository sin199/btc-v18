"""Hindsight upper bounds restricted to this roster. Never export future-derived calls."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from ny_close.joint import fit
from .base import SPANS,check,save


def run(results,dest):
    r=pd.read_csv(results/"ledger.csv.gz")
    output=[]
    for window in SPANS:
        k,floor=(600,100) if window=="primary" else (120,20)
        for method in ("X","allX","old","B","D"):
            group=r[(r.method==method)&(r.window==window)]
            a,b=(group[group.lag==lag].set_index("t").sort_index() for lag in (180,360))
            check(a.d.equals(b.d) and a.d.abs().eq(1).all(),"paired signs")
            part=list(zip(a.d,np.sign(a.end-a.entry),np.sign(b.end-b.entry),
                          a.first_side,b.first_side,a.first_side*a.eligible,b.first_side*b.eligible,strict=True))
            for metric in ("end","touch","advance","joint"):
                f,u,m=[fit(part,metric,floor,k,mode) for mode in ("original","free","changes")]
                check((f or 0)<=(u or 0)<=len(a) and ((u or 0)>=k)==(m is not None),"optimum")
                output.append(dict(window=window,method=method,goal=metric,n=len(a),side_min=floor,
                                   needed=k,fixed_max=f,free_max=u,min_changes=m))
    table=pd.DataFrame(output)
    for field in ("fixed_max","free_max","min_changes"):
        table[field]=table[field].astype("Int64")
    save(table,dest)
    print(len(table),"families")


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
