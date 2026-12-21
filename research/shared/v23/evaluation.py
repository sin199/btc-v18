"""Historical evaluation on fixed clocks, including overlapping legacy signal diagnostics."""

import numpy as np
import pandas as pd

from engine import ORIGIN, SHARED, SHORT, STEP, TREND, VERS, budget, terminal


def archives(venue, start, end):
    legacy = pd.read_csv(VERS/"results/decisions.csv.gz").query("venue == @venue").set_index("i")
    result = {}
    for name in ("V15", "V16", "V17.1", "V18"):
        result[name] = legacy[name].dropna().astype(int)
    w09 = pd.read_csv(SHARED/"w09-diagnosis/results/calls.csv.gz")
    w09 = w09.query("period == 'main' and venue == @venue")
    for name, source in (("V19", "Archive"), ("V20", "V20")):
        result[name] = w09.query("policy == @source").set_index("i").side
    votes = pd.read_csv(SHARED/"v22-recovery/initial/ledger.csv.gz")
    result["V22"] = votes.query("venue == @venue and track == 'legacy'").set_index("i").flow30
    if venue == "bn":
        board = pd.read_json(SHARED/"v21-board/public/compare.json")
        result["V21"] = board.query("version == 'V21'").assign(
            i=(board.t-ORIGIN)//STEP-1).set_index("i").side
    return {name: row.loc[start:end-1].loc[lambda x: x != 0].sort_index()
            for name, row in result.items() if not row.empty}


def evaluate_legacy(bars, legacy, cash):
    rows = []
    for name, calls in legacy.items():
        horizon = TREND if name in ("V16", "V21") else 6 if name in ("V15", "V17.1", "V22") else SHORT
        net = [terminal(bars, i, int(s), horizon, cash) for i, s in calls.items()]
        if net:
            rows.append(dict(model=name, minutes=horizon*5, n=len(net), mean_bp=np.mean(net),
                             wins=np.count_nonzero(np.asarray(net) > 0)))
    return pd.DataFrame(rows)


def event_records(bars, venue, start, end):
    # Reconstruct the archived event's eligible decision slots from the original price requirements.
    original = pd.read_csv(SHARED/"w09-diagnosis/results/events.csv.gz")
    original = original.query("venue == @venue and period == 'main' and policy == 'Archive'")
    o, c = bars.open.to_numpy(), bars.close.to_numpy()
    events = []
    for e, s, first in original[["e", "side", "first"]].itertuples(index=False, name=None):
        if not start+12 <= e < end:
            continue
        assert s*(c[e]/c[e-12]-1) >= .01-1e-12
        slots = [i for i in range(e-12, min(first, e-1))
                 if s*(c[e]/c[i]-1) >= .0075-1e-12 and s*(c[e]/o[i+2]-1) >= .005-1e-12]
        events.append((e, s, first, slots))
    return sorted(events)


def match_alerts(calls, events):
    used = set()
    early = 0
    for _, side, first, slots in events:
        for i in slots:
            if i not in used and calls.get(i) in (0, side):
                used.add(i)
                early += (first-i)*300-15 >= 600
                break
    return len(used), early


def evaluate_alerts(bars, ledger, legacy, venue, start, end, cash):
    events = event_records(bars, venue, start, end)
    calls = {label: dict.fromkeys(ledger.index[ledger[col].eq("sent")], 0)
             for label, col in (("V23", "alert"), ("Vol", "basic_alert"))}
    for name in ("V18", "V19"):
        calls[name] = legacy[name].to_dict()
        raw = bars.index.isin(legacy[name].index)
        chosen = budget(raw, start, end) == "sent"
        calls[name+"-budget"] = legacy[name][legacy[name].index.isin(bars.index[chosen])].to_dict()
        calls[name+"-budget-neutral"] = dict.fromkeys(calls[name+"-budget"], 0)
    results = []
    for name, sent in calls.items():
        hits, early = match_alerts(sent, events)
        enough = sum(max(terminal(bars, i, s, SHORT, cash) for s in (1, -1)) > 0 for i in sent)
        results.append(dict(model=name, alerts=len(sent), events=len(events), hits=hits, early=early,
                            unmatched=len(sent)-hits, enough=enough))
    return pd.DataFrame(results)


def evaluate_direction(bars, ledger, legacy, cash):
    at = ledger[ledger.alert == "sent"]
    comparison = {"V23": at.side, "Momentum60": at.basic_side,
                  "V15-intersection": legacy["V15"].reindex(at.index, fill_value=0)}
    rows = []
    for name, sides in comparison.items():
        first, returns, terminal_rights = [], [], []
        for i, s in sides.items():
            if not s:
                continue
            entry = bars.at[i+2, "open"]
            change = bars.close.iloc[i+2:i+SHORT+1].to_numpy()/entry-1
            trigger = np.flatnonzero(np.abs(change) >= .0025)
            first.append(bool(len(trigger) and np.sign(change[trigger[0]]) == s))
            terminal_rights.append(change[-1]*s > 0)
            returns.append(terminal(bars, i, int(s), SHORT, cash))
        rows.append(dict(model=name, opportunities=len(at), sent=len(returns), first_right=sum(first),
                         final_right=sum(terminal_rights), net_positive=sum(x > 0 for x in returns),
                         mean_bp=np.mean(returns) if returns else np.nan, per_opportunity_bp=sum(returns)/len(at)))
    return pd.DataFrame(rows)


def evaluate_trades(trades):
    summary = []
    for label, group in [("all", trades), *trades.groupby("window")]:
        for mode, rows in group.groupby("mode", sort=False):
            rows = rows.sort_values("exit_t", kind="stable")
            net = rows.net.to_numpy()
            equity = np.r_[0., net.cumsum()]
            maximum = np.maximum.accumulate(equity)
            daily = rows.groupby(rows.t//86_400_000).net.sum()
            run = max((len(chunk) for chunk in "".join("1" if v < 0 else "0" for v in net).split("0")), default=0)
            summary.append(dict(window=label, mode=mode, n=len(net), net=net.sum(), stress=rows.stress.sum(),
                                drawdown=(maximum-equity).max(), without_best=net.sum()-net.max(),
                                without_best_two_days=daily.sum()-daily.nlargest(2).sum(),
                                loss_streak=run, mean_bp=rows.net_bp.mean()))
    return pd.DataFrame(summary)
