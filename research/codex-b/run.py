"""Recompute Codex B research tables offline."""
import argparse
import gzip
from itertools import product
import os
from pathlib import Path

for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[key] = "1"

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score

from evaluate import (bootstrap_weights, bounds, events_in_range, fills, intervals, ledger,
                      match, summary, targets)
from features import D, HERE, N, RESEARCH, load, matrices
import models

PRICE_METHODS = ("momentum", "volatility", "price_logit", "price_tree", "daily_oi",
                 "price_experts", "price_event")
MICRO_METHODS = ("price_tree", "flow", "absorption", "positions", "flow_experts", "flow_event")
EVENT_METHODS = {"price_event": "price", "flow_event": "absorption"}


def score(method, x, gross, target, train, predict, trend, volatility, split):
    if method in {"momentum", "volatility"}:
        amplitude = abs(trend[predict]) if method == "momentum" else volatility[predict]
        return np.column_stack([np.where(trend[predict] > 0, amplitude, 0),
                                np.where(trend[predict] < 0, amplitude, 0)])
    if method == "price_logit":
        return models.direction(x["linear"], gross, train, predict, linear=True)
    if method in EVENT_METHODS:
        return models.events(x[EVENT_METHODS[method]], target, train, predict)
    if method in {"price_experts", "flow_experts"}:
        name = "price" if method == "price_experts" else "absorption"
        return models.specialists(x[name], gross, trend, volatility, train, predict, split)
    name = "price" if method == "price_tree" else method
    return models.direction(x[name], gross, train, predict)


def fold_slices(day, available):
    def part(start, end):
        return np.flatnonzero(available & (ix >= start * D) & (ix + 12 < end * D))

    ix = np.arange(N)
    train, cal, test = part(day - 90, day - 30), part(day - 30, day), part(day, day + 30)
    if not (train[-1] + 12 < cal[0] and cal[-1] + 12 < test[0] and test[-1] + 12 < (day + 30) * D):
        raise ValueError(f"Fold labels overlap on day {day}")
    return train, cal, test


def walk(venue, scope, days, available, methods, x, gross, target, trend, vol, tables):
    preceding = dict.fromkeys(methods, -10)
    for day in days:
        train, cal, test = fold_slices(day, available)
        predict = np.r_[cal, test]
        split = np.median(vol[train])
        for method in methods:
            if method == "funding" and day < 335:
                continue
            probs = score(method, x, gross, target, train, predict, trend, vol, split)
            if not np.isfinite(probs).all():
                raise ValueError((venue, scope, day, method, "non-finite score"))
            cut = np.quantile(probs[:len(cal)].max(axis=1), 0.98)
            forecast = probs[len(cal):]
            side = models.choose(forecast, cut)
            for slot in np.flatnonzero(side):
                if test[slot] <= preceding[method] + 6:
                    side[slot] = 0
                else:
                    preceding[method] = test[slot]
            info = dict(venue=venue, scope=scope, method=method, fold=day)
            tables["folds"].append(dict(
                **info, train=len(train), cal=len(cal), test=len(test), excluded=30 * D - 12 - len(test),
                train_first=int(train[0]), train_label_last=int(train[-1] + 12),
                cal_first=int(cal[0]), cal_label_last=int(cal[-1] + 12), test_first=int(test[0]),
                test_label_last=int(test[-1] + 12), cut=cut, vol_cut=split,
                extra_last3_train=np.isfinite(x["funding"][train, -3:]).all(1).sum(),
                depth_train=(np.isfinite(x["depth"][train, -6:]).all(1).sum() if "depth" in x else 0),
            ))
            frame = pd.DataFrame(dict(**info, i=test, side=side,
                                      high_vol=vol[test] >= split, trend_side=np.where(trend[test] >= 0, 1, -1)))
            tables["decisions"].append(frame)
            for j, name in enumerate(("long", "short")):
                positive = target[test, j]
                tables["ranking"].append(dict(**info, side=name, rows=len(test), prevalence=positive.mean(),
                                              ap=average_precision_score(positive, forecast[:, j])))


def variants(venue, decisions, bars, all_events):
    for (scope, method), group in decisions.groupby(["scope", "method"], sort=False):
        if scope == "year":
            windows = [("year", 95), ("year_last90", 275)]
        elif method == "funding":
            windows = [("micro_last30", 335)]
        else:
            windows = [("micro", 275), ("micro_last30", 335)]
        for window, low in windows:
            rows = group[group.fold >= low]
            events = pd.concat([events_in_range(all_events, f, f + 30) for f in sorted(rows.fold.unique())])
            alerts = ledger(venue, bars, rows[rows.side != 0].sort_values("i"))
            yield window, method, low, rows, alerts, events
    old = pd.read_csv(RESEARCH / "ref/alerts.csv")
    old = old[(old.k == venue) & old.method.isin(["R15", "Neutral", "Price"])]
    for method, group in old.groupby("method"):
        rows = group.rename(columns={"s": "side"})[["i", "side"]].sort_values("i")
        rows["fold"] = 275 + 30 * ((rows.i // D - 275) // 30)
        rows = rows[rows.i + 12 < (rows.fold + 30) * D]
        events = pd.concat([events_in_range(all_events, f, f + 30) for f in (275, 305, 335)])
        yield "year_last90", "R15_" + method, 275, None, ledger(venue, bars, rows), events


def summarize(venue, decisions, bars, ev, target, tables):
    boot = {}
    weights = {days: bootstrap_weights(days) for days in (30, 90, 270)}
    for window, method, low, rows, alerts, events in variants(venue, decisions, bars, ev):
        keys = dict(venue=venue, scope=window, method=method)
        events = match(events, alerts, bars)
        tables["alerts"].append(alerts.drop(columns=["venue", "scope", "method"], errors="ignore").assign(**keys))
        tables["events"].append(events.assign(**keys))
        span = 365 - low
        quantities = intervals(alerts, events, low, weights[span])
        boot[window, method] = quantities
        for name, s in [("all", 0), ("long", 1), ("short", -1)]:
            a = alerts if not s else alerts[alerts.side == s]
            e = events if not s else events[events.side == s]
            net, recall = quantities if not s else intervals(a, e, low, weights[span])
            net_lo, net_hi = bounds(net)
            rec_lo, rec_hi = bounds(recall)
            eligible_n = len(rows) if rows is not None else None
            candidates = None
            opportunity_fpr = np.nan
            if rows is not None:
                eligible_rows = rows.i.to_numpy(dtype=int)
                candidate_mask = (target[eligible_rows, 0 if s == 1 else 1]
                                  if s else target[eligible_rows].any(axis=1))
                fired = rows.side.to_numpy() == s if s else rows.side.to_numpy() != 0
                candidates = int(candidate_mask.sum())
                negatives = ~candidate_mask
                if negatives.any():
                    opportunity_fpr = (fired & negatives).sum() / negatives.sum()
            tables["summary"].append(dict(
                **keys, side=name, eligible=eligible_n,
                observe=(eligible_n - len(alerts)) if eligible_n is not None and not s else None,
                event_candidate_bars=candidates, opportunity_fpr=opportunity_fpr,
                **summary(a, e), net_lo=net_lo, net_hi=net_hi, recall_lo=rec_lo, recall_hi=rec_hi,
            ))
        for fold in range(low, 365, 30):
            a = alerts[alerts.fold == fold]
            e = events[(events.i >= fold * D) & (events.i < (fold + 30) * D)]
            tables["periods"].append(dict(**keys, fold=fold, **summary(a, e)))
        for name, grp in [("high_vol", True), ("low_vol", False)]:
            if "high_vol" in alerts:
                a = alerts[alerts.high_vol == grp]
                tables["regimes"].append(dict(
                    **keys, regime=name, alerts=len(a), accuracy=a.correct.mean(),
                    delayed_accuracy=a.delayed_correct.mean(), net_bp=a.net_bp.mean(),
                    hits=a.hit.sum(), continuation=(a.side == a.trend_side).sum(),
                ))
        i, s = alerts.i.to_numpy(dtype=int), alerts.side.to_numpy(dtype=int)
        for delay, fee, slip in product((0, 5, 10), (2, 5, 10), (0, 2, 5)):
            _, _, gross, net = fills(bars, i, s, delay, fee, slip)
            for name, select in [("all", np.ones(len(s), bool)), ("long", s == 1), ("short", s == -1)]:
                g, n = gross[select], net[select]
                tables["costs"].append(dict(
                    **keys, side=name, delay_min=delay, fee_bp=fee, slip_bp=slip, count=len(n),
                    delayed_accuracy=(g > 0).mean() if len(g) else np.nan,
                    gross_bp=g.mean() if len(g) else np.nan,
                    net_bp=n.mean() if len(n) else np.nan,
                    net_positive=(n > 0).mean() if len(n) else np.nan,
                ))
    for (scope, method), (net, recall) in boot.items():
        base = "price_tree"
        if method == base:
            continue
        base_net, base_recall = boot[scope, base]
        net_lo, net_hi = bounds(net - base_net)
        rec_lo, rec_hi = bounds(recall - base_recall)
        tables["comparisons"].append(dict(
            venue=venue, scope=scope, method=method, baseline=base,
            net_delta_lo=net_lo, net_delta_hi=net_hi, recall_delta_lo=rec_lo, recall_delta_hi=rec_hi,
        ))


def write_tables(tables, directory):
    directory.mkdir(parents=True, exist_ok=True)
    for name, data in tables.items():
        result = pd.concat(data, ignore_index=True) if isinstance(data[0], pd.DataFrame) else pd.DataFrame(data)
        if name == "decisions":
            with (directory / "decisions.csv.gz").open("wb") as fp:
                with gzip.GzipFile(filename="", mode="wb", fileobj=fp, mtime=0) as compressed:
                    compressed.write(result.to_csv(index=False, lineterminator="\n").encode())
        else:
            result.to_csv(directory / f"{name}.csv", index=False, float_format="%.10g", lineterminator="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE / "results")
    args = parser.parse_args()
    tables = {name: [] for name in ("summary", "folds", "ranking", "costs", "periods", "regimes",
                                    "comparisons", "alerts", "events", "decisions")}
    for venue in ("bn", "okx"):
        print(f"{venue}: load and verify input", flush=True)
        bars = load(venue)
        gross, targets_by_side, ev = targets(bars)
        x, trend, vol, flow_mask = matrices(venue, bars)
        price_mask = np.isfinite(x["price"]).all(1)
        offset = len(tables["decisions"])
        print(f"{venue}: price and daily OI folds", flush=True)
        walk(venue, "year", range(95, 365, 30), price_mask, PRICE_METHODS,
             x, gross, targets_by_side, trend, vol, tables)
        print(f"{venue}: active flow, positioning and event folds", flush=True)
        methods = MICRO_METHODS + ("funding",) + (("depth",) if venue == "bn" else ())
        walk(venue, "micro", range(275, 365, 30), price_mask & flow_mask, methods,
             x, gross, targets_by_side, trend, vol, tables)
        decisions = pd.concat(tables["decisions"][offset:], ignore_index=True)
        summarize(venue, decisions, bars, ev, targets_by_side, tables)
    write_tables(tables, args.output)


if __name__ == "__main__":
    main()
