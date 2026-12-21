"""Build the V23 common ledger and self-contained historical replay page."""

import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd

from engine import START, TREND, VENUES, funding_cache, portfolio, read_market, signals
from evaluation import archives, evaluate_alerts, evaluate_direction, evaluate_legacy, evaluate_trades

HERE = Path(__file__).resolve().parent
GZIP = {"method": "gzip", "mtime": 0}
ACTION_COLS = ["i", "t", "window", "regime", "side", "room_bp", "alert",
               "action", "why", "close", "stop_price", "max_chase_bp"]


def records(frame):
    return json.loads(frame.to_json(orient="records", double_precision=10))


def build(out, include_board=True):
    out.mkdir(parents=True, exist_ok=True)
    all_tables = {name: [] for name in ("summary", "direction", "alerts", "legacy", "decisions", "trades", "fills")}
    descriptions = {}
    for venue, contract in VENUES.items():
        bars, rates = read_market(venue)
        start, end = START, len(bars)-TREND
        cash = funding_cache(bars, rates)
        decisions = signals(bars, start, end)
        ledger, trades, fills = portfolio(bars, decisions, start, end, cash)
        ledger = ledger.rename_axis("i").reset_index()
        previous = archives(venue, start, end)
        tables = dict(
            summary=evaluate_trades(trades),
            direction=evaluate_direction(bars, ledger.set_index("i"), previous, cash),
            alerts=evaluate_alerts(bars, ledger.set_index("i"), previous, venue, start, end, cash),
            legacy=evaluate_legacy(bars, previous, cash),
            decisions=ledger, trades=trades, fills=fills,
        )
        for name, frame in tables.items():
            all_tables[name].append(frame.assign(venue=venue))
        shown = (ledger.window.ne("") | ledger.alert.eq("sent")).to_numpy()
        shown[-1] = True
        descriptions[venue] = dict(contract=contract, **{
            "from": int(ledger.t.iloc[0]), "to": int(ledger.t.iloc[-1])},
            elapsed=len(ledger), alert_count=int(ledger.alert.eq("sent").sum()),
            closed=int(trades["mode"].eq("managed").sum()),
            actions=records(ledger.loc[shown, ACTION_COLS]))
    result = {}
    for name, parts in all_tables.items():
        frame = pd.concat(parts, ignore_index=True)
        result[name] = frame
        zipped = name == "decisions"
        frame.to_csv(out/(name + (".csv.gz" if zipped else ".csv")), index=False,
                     float_format="%.8f", compression=GZIP if zipped else None)
    if include_board:
        payload = {name: records(result[name]) for name in ("summary", "trades", "fills", "alerts", "direction", "legacy")}
        payload["venues"] = descriptions
        data = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
        template = (HERE/"board.html").read_text()
        marker = "__V23_REPLAY_JSON__"
        if template.count(marker) != 1:
            raise ValueError("Expected one replay data marker")
        (out/"V23.html").write_text(template.replace(marker, data))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE/"results")
    parser.add_argument("--csv-only", action="store_true")
    args = parser.parse_args()
    tables = build(args.output, not args.csv_only)
    print(tables["summary"].round(2).to_string(index=False))
