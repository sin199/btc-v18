"""Retrospective upper bounds. Never emit an oracle-selected list of times."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from .common import verify, check, save, HERE

CHOICES = {"original": ("B", "X"), "update": ("X10", "X11"),
           "menu": ("B", "X", "X01", "X10", "X11", "B1", "F1", "fade")}


def ceiling(n, a, b, c):
    return min(n, a+min(b, c), (n+a)//2)


def describe(frame):
    primary = frame.loc[frame.age == 5]
    out = []
    for (arm, window), data in primary.groupby(["arm", "window"]):
        for menu, cols in CHOICES.items():
            if arm == "P" and menu == "menu":
                cols += ("O",)
            parts = [data[data.wait == lag].sort_values("d") for lag in (2, 5)]
            check(parts[0].d.tolist() == parts[1].d.tolist(), "shared opportunity")
            masks = []
            for part in parts:
                hit = (part[list(cols)].to_numpy()*part.actual.to_numpy()[:, None] == 1)
                masks.append(hit.any(1))
            p, q = masks
            n = int(len(p))
            goal = 600 if window == "primary" else 120
            a, b, c, x = (int(m.sum()) for m in (p & q, p & ~q, ~p & q, ~(p | q)))
            size = max(z for z in range(n+1) if 10*ceiling(z, a, b, c) >= 7*z)
            needed = (7*n+9)//10
            out.append(dict(arm=arm, window=window, menu=menu, n=n, need=needed,
                            max2=a+b, max5=a+c, further2=max(0, needed-a-b),
                            further5=max(0, needed-a-c), both=a, only2=b, only5=c,
                            neither=x, target=goal, after_deletion=size,
                            retained_ceiling=ceiling(goal, a, b, c) if n >= goal else None,
                            possible=int(size >= goal)))
    return pd.DataFrame(out)


def run(path):
    verify("INPUTS", "RECEIPTS", "UPDATE_LOCK", "CONFIRM")
    ledger = pd.read_csv(HERE/"observations/ledger.csv.gz").query("age == 5")
    new = pd.read_csv(HERE/"updates.csv")
    frame = ledger.merge(new, on=["arm", "window", "month", "d", "block", "wait", "b"],
                         validate="one_to_one")
    check(len(frame) == len(ledger) == len(new), "matched inputs")
    report = describe(frame)
    save(report, path)
    print(report[["window", "arm", "menu", "n", "max2", "max5", "after_deletion"]].to_string(index=False))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
