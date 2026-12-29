"""Store only the eligible 120-day history of derived net changes needed for the offline ranking audit."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from .common import START, PRIMARY, DAY, M, AGES, verify, perp, positions, save


def seed(p, m):
    clock = np.arange(PRIMARY-120*DAY, PRIMARY, 5*M)
    i = (clock-START)//M
    quiet = np.fromiter((p[k-61:k, 4].min() > 0 and
                         p[k-11:k, 1].max()*500 <= p[k-11:k, 2].min()*501 for k in i),
                        bool, count=len(i))
    ready = []
    for age in AGES:
        j = i-age
        present = np.fromiter((m[end-60:end+1].min() >= 0 for end in j), bool, count=len(i))
        delta = m[j]-m[j-15]
        eligible = quiet & present
        ready.append(pd.DataFrame(dict(age=age, d=clock[eligible],
                                       net15=(delta[:, 0]-delta[:, 1])[eligible])))
    return pd.concat(ready, ignore_index=True)


if __name__ == "__main__":
    verify("INPUTS", "MARKET")
    path, history, output = map(Path, sys.argv[1:])
    pre = seed(perp(path), positions(history))
    save(pre, output)
    print("eligible historical comparisons", len(pre))
