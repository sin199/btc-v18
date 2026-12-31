"""Read existing frozen objectives and invoke the original G2 guard."""
import json
from pathlib import Path
import subprocess
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "d6"), str(HERE.parent / "forward"), str(HERE.parent / "supervised")]
import check_g2
import core
import v23q as q

old = check_g2.original


def predictions(venue, tape, indices, origin=None):
    """Return two venue-specific frozen model scores and official guard directions."""
    d1, d6, l1 = old.d1.load(venue), old.d6.load(venue), check_g2.local.load(venue)
    x = core.features(tape).loc[indices, d1["features"]].to_numpy()
    a = np.column_stack([
        np.where(core.probability(pair[0], x)[:, 1] + core.probability(pair[1], x)[:, 1] > 1, 1, -1)
        for pair in d1["heads"]
    ])
    b = old.d6.predict(tape, d6)[indices]
    c = check_g2.local.predict(tape, l1)[indices]
    np.testing.assert_array_equal(indices, np.arange(indices[0], indices[-1]+1))
    data = dict(venue=venue, bars=tape.iloc[indices[0]-12:indices[-1]+1].to_dict("records"),
                base=a.tolist(), scores=b.tolist(), cuts=d6["cuts"], localScores=c.tolist(), origin=origin)
    if origin is not None and len(indices) != 1:
        raise ValueError("an observed quote applies to one decision")
    script = check_g2.GUARD.replace("localScores}", "localScores, origin}").replace(
        "{venue,t,price:close}).shown", "origin ?? {venue,t,price:close}).shown")
    result = subprocess.check_output(["node", "--input-type=module", "-e", script],
                                     cwd=check_g2.LIVE, input=json.dumps(data, allow_nan=False), text=True)
    guard = np.asarray(json.loads(result), dtype=int)
    assert guard.shape == a.shape
    return a, np.sign(b).astype(int), np.sign(c).astype(int), guard
