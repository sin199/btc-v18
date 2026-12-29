"""Post-result attribution using a two-by-two swap of frozen clocks and sides."""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd

from evaluate import HERE, SYMBOL, load_joint, load_market, predict_sides, trade_result, load, outcomes


def swapped(venue, fresh):
    joint_model = load_joint(venue)
    previous = load(venue)
    bars, funds, start = load_market(venue, fresh)
    idx, choices, old, new = predict_sides(bars, start, venue, joint_model)
    ratios = {"V23": old/previous["cuts"], "joint": new/joint_model["cuts"]}
    y = outcomes(bars)
    rows = []
    for clock in ("V23", "joint"):
        fire = np.flatnonzero(choices[clock])
        possible_fills = possible_joint = 0
        for i in idx[fire]:
            possible_fills += any(y[s]["valid"][i] for s in (1,-1))
            possible_joint += any(y["direction"][i]==s and y[s]["win"][i] for s in (1,-1))
        for direction in ("V23","joint"):
            raw = np.sign(ratios[direction][fire,0]-ratios[direction][fire,1]).astype(int)
            sides = np.where(raw == 0, choices[clock][fire], raw)
            if clock == direction:
                np.testing.assert_array_equal(sides, choices[clock][fire])
            filled, hits, net = [], [], []
            for i, side in zip(idx[fire], sides, strict=True):
                y_side = y[side]
                filled.append(y_side["valid"][i])
                hits.append(y["direction"][i]==side and y_side["win"][i])
                net.append(trade_result(bars, y_side, i, int(bars.t.iat[i]), side, funds)["net_bp"])
            rows.append(dict(period="fresh" if fresh else "archive", venue=venue, calendar=clock,
                             direction=direction, alerts=len(fire), fills=sum(filled), joint=sum(hits),
                             net=np.mean(net), possible_fills=possible_fills, possible_joint=possible_joint))
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE/"results"/"attribution.csv")
    args = parser.parse_args()
    rows = pd.DataFrame([r for fresh in (None,HERE/"inputs") for v in SYMBOL for r in swapped(v,fresh)])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    rows.to_csv(args.out, index=False, float_format="%.8f")
    print(rows.query("period == 'fresh'").round(4).to_string(index=False))
