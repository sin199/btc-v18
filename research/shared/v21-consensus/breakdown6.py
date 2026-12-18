"""Descriptive annual counts and contributions of large losses, other losses and wins."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

from market6 import read, save


def breakdown(book):
    active = book[(book.window=="open") & (book.period=="main") &
                  book.group.isin(["agree","split"]) & (book.status=="fill")]
    for (venue,group),rows in active.groupby(["venue","group"]):
        year = pd.to_datetime(rows.t,unit="ms",utc=True).dt.year
        for k,g in [("all",rows),*rows.groupby(year)]:
            x = g.funded
            masks = {"large":x<=-100,"small":(x<0)&(x>-100),"win":x>0,"flat":x==0}
            data = dict(venue=venue,group=group,year=k,n=len(x),mean_bp=x.mean(),
                        top3_bp=x.nlargest(3).sum(),sum_bp=x.sum())
            total = 0
            for key,mask in masks.items():
                y = x[mask]
                data[key+"_n"] = len(y)
                data[key+"_rate"] = mask.mean()
                data[key+"_mean_bp"] = y.mean()
                data[key+"_contribution_bp"] = y.sum()/len(x)
                total += len(y)
            assert total==len(x)
            np.testing.assert_allclose(sum(data[key+"_contribution_bp"] for key in masks),
                                       x.mean(),atol=1e-8)
            yield data


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--results",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    args = cli.parse_args()
    save(pd.DataFrame(breakdown(read(args.results/"trades.csv.gz"))),args.output)
