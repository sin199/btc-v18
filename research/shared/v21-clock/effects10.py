"""Three-factor clock switches and exact, per-opportunity Shapley attribution."""
from itertools import permutations

import numpy as np
import pandas as pd
from pandas.api.types import is_bool_dtype, is_complex_dtype, is_numeric_dtype

FACTORS = ("trend", "fund", "memory")
STATES = tuple(f"s{i:03b}" for i in range(8))


def switches(frame):
    """Each bit selects the original (0) or shifted (1) factor; all must pass."""
    names = [f+suffix for f in FACTORS for suffix in ("0","4")]
    if not frame.columns.is_unique or not set(names).issubset(frame.columns):
        raise ValueError("Expected one original and one shifted column per factor")
    cols = frame[names]
    if not all(is_bool_dtype(d) for d in cols.dtypes) or cols.isna().any().any():
        raise ValueError("Clock factors must be booleans without missing values")
    flags = cols.to_numpy(dtype=bool)
    states = {}
    for name in STATES:
        idx = [2*i+int(bit) for i,bit in enumerate(name[1:])]
        states[name] = flags[:,idx].all(axis=1)
    return pd.DataFrame(states, index=frame.index)


def decompose(payoffs):
    """Average each marginal change across all six paths from s000 to s111."""
    if not payoffs.columns.is_unique or set(payoffs.columns)!=set(STATES):
        raise ValueError("Expected exactly the eight states s000 through s111")
    if not all(is_numeric_dtype(d) and not is_bool_dtype(d) and not is_complex_dtype(d)
               for d in payoffs.dtypes):
        raise ValueError("Payoffs must be real numbers")
    x = payoffs[list(STATES)].to_numpy(dtype=float, na_value=np.nan)
    if not np.isfinite(x).all():
        raise ValueError("Missing or non-finite payoffs cannot be treated as skipped trades")
    effects = np.zeros((len(x),3))
    for order in permutations(range(3)):
        before = 0
        for factor in order:
            after = before | (4 >> factor)
            effects[:,factor] += x[:,after] - x[:,before]
            before = after
    return pd.DataFrame(effects/6, index=payoffs.index, columns=[f+"_effect" for f in FACTORS])
