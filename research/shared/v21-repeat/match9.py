"""Match repeated decisions within a preselected period, shift, window and side."""
from decimal import Decimal

import pandas as pd

COLUMNS = ["t", "control_t", "weight", "age_ratio", "vol_ratio", "adx_diff"]
RATIO = Decimal("1.5")
GAP = Decimal("7.5")


def pairs(g):
    """All eligible controls, reused across targets. Uses only decision-time fields."""
    fields = ["t", "episode", "age", "vol", "adx", "chosen"]
    eligible = g.loc[g["prior"] >= 1, fields].dropna().sort_values("t")
    if eligible.t.duplicated().any():
        raise ValueError("Expected one decision per timestamp in the fixed group")

    result = []
    for _, group in eligible.groupby((eligible.t // 3_600_000) % 24):
        targets, controls = [], []
        for r in group.itertuples(index=False):
            # Decimal comparison keeps published boundary values such as
            # 33.2 - 25.7 exactly on the inclusive ADX cutoff.
            age, vol, adx = (Decimal(str(n)) for n in (r.age, r.vol, r.adx))
            if not all(x.is_finite() for x in (age, vol, adx)) or min(age, vol) <= 0:
                continue
            (targets if r.chosen else controls).append((r.t, r.episode, age, vol, adx))

        for t, episode, age, vol, adx in targets:
            matches = []
            for other, key, a, v, x in controls:
                if key == episode or abs(adx-x) > GAP:
                    continue
                if max(age,a) > RATIO*min(age,a) or max(vol,v) > RATIO*min(vol,v):
                    continue
                matches.append((other, float(max(age,a)/min(age,a)),
                                float(max(vol,v)/min(vol,v)), float(abs(adx-x))))
            if matches:
                weight = 1.0 / len(matches)
                result.extend((t, other, weight, ar, vr, gap) for other, ar, vr, gap in matches)
    return pd.DataFrame(result, columns=COLUMNS).astype(
        {"t":"int64", "control_t":"int64", **{c:"float64" for c in COLUMNS[2:]}}
    ).sort_values(["t","control_t"], ignore_index=True)
