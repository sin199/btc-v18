"""Form boundaries before joining the decision to any simulated fill."""
from pathlib import Path
from hashlib import sha256
import numpy as np
import pandas as pd
from boundary import quote

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
D = 288
N = 365*D
EXITS = ("Frozen", "Reset", "Response")
SENSITIVITY = {"p_minus5":(-.05, 5, 2), "p_plus5":(.05, 5, 2),
               "low_cost":(0, 2, 0), "high_cost":(0, 10, 5)}


def check():
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    for line in (HERE/"INPUTS.sha256").read_text().splitlines():
        wanted, path = line.split("  ")
        if sha256((HERE/path).read_bytes()).hexdigest() != wanted:
            raise ValueError(path)


def load(k):
    name, width = ("binance.bin", 10) if k == "bn" else ("okx.bin", 9)
    b = np.fromfile(ROOT/name, dtype="<f8").reshape(N, width)[:, :6]
    assert np.array_equal(b[:, 0], 1765843200000+np.arange(N)*300000)
    assert np.isfinite(b).all() and (b[:, 1:5] > 0).all()
    assert (b[:, 3] <= np.minimum(b[:, 1], b[:, 4])).all()
    assert (b[:, 2] >= np.maximum(b[:, 1], b[:, 4])).all()
    issued = pd.read_csv(HERE.parent/"w03-abstain/results/alerts.csv.gz",
                         usecols=["venue","method","i","s","t","phase"])
    issued = issued[(issued.method == "Neutral") & (issued.venue == k)].sort_values("i")
    assert issued.i.is_unique and issued.s.isin([-1,1]).all()
    np.testing.assert_array_equal(issued.t, b[issued.i, 0]+300000)
    return b, issued.i.to_numpy(), issued.s.to_numpy()


def inputs(c, indices, sides):
    log_r = np.diff(np.log(c), prepend=np.nan)
    rms = np.sqrt(pd.Series(log_r**2).rolling(12).mean().to_numpy()[indices])
    assert (rms > 0).all()
    c0, c1 = c[indices], c[indices+1]
    z = sides*(c1/c0-1)/rms
    state = np.select([z > .5, z < -.5], ["advanced","pulled"], default="middle")
    return c0, c1, rms, z, state


def estimate(outcomes, same=None):
    """State cells shrink toward the same-venue historical distribution."""
    positive = outcomes > 0
    if len(outcomes) < 30 or positive.all() or not positive.any():
        return None
    weight = np.ones(len(outcomes)) if same is None else same.astype(float)+30/len(outcomes)
    p = weight[positive].sum()/weight.sum()
    w = np.average(outcomes[positive], weights=weight[positive])
    loss = -np.average(outcomes[~positive], weights=weight[~positive])
    return p, w, loss


def predict(c, indices, sides):
    """c may end at the latest decision close. Outcomes are sliced only when due."""
    assert (np.diff(indices) > 0).all() and indices[-1]+1 < len(c)
    c0, c1, rms, z, state = inputs(c, indices, sides)
    rows = []
    for pos, i in enumerate(indices):
        if i < 155*D:
            continue
        left, right = np.searchsorted(indices, [i-60*D, i-12])
        j = slice(left, right)
        assert right <= pos and right > left and indices[right-1]+12 < i
        same = state[j] == state[pos]
        previous = c[indices[j]+12]
        s, now = sides[pos], c1[pos]
        row = dict(i=i, s=s, c0=c0[pos], c1=now, vol=rms[pos], z=z[pos], state=state[pos],
                   n=right-left, similar=same.sum(), first_input=indices[left],
                   last_label=indices[right-1]+12, no_chase=s*(now-c0[pos]) <= 0)
        for model in EXITS:
            anchor = c0 if model == "Frozen" else c1
            outcomes = sides[j]*(previous/anchor[j]-1)/rms[j]
            fit = estimate(outcomes, same if model == "Response" else None)
            choices = {model:(0,5,2)}
            if model == "Response":
                choices.update(SENSITIVITY)
            for key, (delta, fee, slip) in choices.items():
                row[key] = False
                if fit is None:
                    continue
                p, w, loss = fit
                good = anchor[pos]*(1+s*rms[pos]*w)
                bad = anchor[pos]*(1-s*rms[pos]*loss)
                if min(good,bad) <= 0:
                    continue
                prob = np.clip(p+delta, 0., 1.)
                values = quote(s, now, good, bad, prob, fee, slip)
                row[key] = values.pop("accepted")
                if key in EXITS:
                    values.update(p=prob, favorable=good, unfavorable=bad)
                else:
                    values = {"bound":values["bound"]}
                row.update({key+"_"+field:v for field,v in values.items()})
        rows.append(row)
    return pd.DataFrame(rows)
