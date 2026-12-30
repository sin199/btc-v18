"""A fourth, explanatory cell and a one-block-old forecast. No new selection or test prices."""
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd

from margin_clock.common import M, START, check, perp, save, write_json
from margin_clock.model import estimate, score, target
from .flow import HERE, read_grid, verify
from .predict import train_frame, features, BASIC


def run(bars, grid_dir, dest):
    verify("ORIGIN", "INPUT", "FLOW", "GRID", "ENGINE", "LOCK", "TRANSFER")
    grid, p = read_grid(grid_dir), perp(bars)
    calls = pd.read_csv(HERE/"lock/calls.csv")
    model = json.loads((HERE/"lock/models.json").read_text())
    outputs, specs = [], []
    prior = None
    for block in model["blocks"]:
        a = block["start"]
        rows = train_frame(p, grid, a)
        f = p[:(a-START)//M-1440]
        fit = estimate(features(f, rows)[:, :len(BASIC)], target(f, rows.h.to_numpy()+1))
        specs.append(dict(start=a, n=len(rows), fit=fit))
        part = calls[calls.block == a]
        pred = part[["clock", "d", "block"]].copy()
        idx = (part.h-START)//(5*M)
        x = features(p, grid.iloc[idx])
        check((score(x, block["fits"]["First"]) == part.z_First).all(), "frozen score")
        pred["z_CloseBase"] = score(x[:, :len(BASIC)], fit)
        pred["CloseBase"] = np.sign(pred.z_CloseBase)
        pred["prior_block"] = prior["start"] if prior else 0
        pred["z_Prior"] = score(x, prior["fits"]["First"]) if prior else 0
        pred["Prior"] = np.sign(pred.z_Prior)
        pred["Agree"] = np.where((pred.Prior == part.First) & (pred.prior_block > 0), pred.Prior, 0)
        outputs.append(pred)
        prior = block
    dest.mkdir()
    signals = pd.concat(outputs, ignore_index=True)
    save(signals, dest/"extra.csv")
    write_json(dest/"base.json", specs)
    data = calls.merge(signals, how="inner", on=["clock", "d", "block"], validate="1:1")
    check(len(data) == len(calls), "all decisions")
    switch = []
    for clock, g in data.groupby("clock"):
        prev = None
        for block, group in g.groupby("block"):
            same = int((group.First == group.WithQ).sum())
            past = int((group.Prior == group.WithQ).sum()) if prev else 0
            z = dict(clock=clock, block=block, month=group.month.min(), n=len(group), same=same,
                     prior_n=prev["n"] if prev else 0, prior_same=prev["same"] if prev else 0,
                     prior_now=past, stable=int((group.Agree != 0).sum()), q_present=int((group.q != 0).sum()))
            if prev:
                z["mix_pp"] = 100*(past/len(group)-prev["same"]/prev["n"])
                z["refit_pp"] = 100*(same-past)/len(group)
            switch.append(z)
            prev = z
    save(pd.DataFrame(switch), dest/"switch.csv")


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
