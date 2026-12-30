"""Compare the independent implementations without using any candidate forecast."""
import unittest

import numpy as np
import pandas as pd

from . import metrics, portable
from .audit_bands import replay
from .bound import limit
from .information import auc
from .model import PREDICTIONS
from .test_metrics import fixture


class ReviewTests(unittest.TestCase):
    def test_metric_recomputation(self):
        raw = fixture().assign(entry=100, end=[101, 101, 99, 100])
        records = raw.to_dict("records")
        for name in ("Flow", "Agree"):
            for s in (0, 1, -1):
                ans = metrics.summary(raw, name, s)
                saved = {k: str(v) for k, v in ans.items()}
                portable.compare(saved, portable.evaluate(records, name, s), [])
        for k in ("Flow", "Agree"):
            fast = records
            lag = raw.assign(side=[-1, -1, 0, 1])
            slow = lag.to_dict("records")
            result = {k: str(v) for k, v in metrics.both(raw, lag, k).items()}
            portable.compare(result, portable.dual(fast, slow, k), [])
        ref = portable.dynamic(fast, slow, "Agree")
        self.assertEqual(ref, limit(raw.side.to_numpy(), lag.side.to_numpy(),
                                    raw.Flow.to_numpy(), raw.Agree.to_numpy()))

    def test_bootstrap_alternate_route(self):
        rng = np.random.default_rng(971)
        tab = pd.concat([fixture().assign(month=m) for m in range(12)])
        for name in PREDICTIONS:
            tab[name] = rng.integers(-1, 2, len(tab))
        left = metrics.inference(tab)[0]
        right = replay(tab.to_dict("records"))
        for item in left:
            portable.compare({k: str(v) for k, v in item.items()}, right[item["target"]], ["target"])

    def test_rank_tie(self):
        actual = np.array([True, False, True, False])
        self.assertEqual(auc(actual, np.array([2, 1, 1, 0])), 0.875)
        self.assertEqual(auc(np.zeros(4, dtype=bool), np.arange(4)), "")


if __name__ == "__main__":
    unittest.main()
