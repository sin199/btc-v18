from unittest import TestCase
import json
import numpy as np
import pandas as pd
from .model import base_x, extended, target, clean_training_rows, estimate, score, block
from .common import START, M


class Forecast(TestCase):
    def test_label_agreement_required(self):
        p = np.ones((300, 7), dtype=np.int64)
        d = np.array([12, 90, 165, 230])
        p[d+2, 0] = 100
        p[d+5, 0] = 101
        p[d+32, 0] = [102, 90, 98, 100]
        p[d+35, 0] = [103, 100, 102, 99]
        self.assertEqual(target(p, d).tolist(), [[1, 0], [0, 1], [0, 0], [0, 0]])

    def test_training_end_excludes_next_minute(self):
        p = np.ones((4000, 7), dtype=np.int64)
        d = np.array([109, 110, 200, 964, 965])
        p[144, 4] = 0
        self.assertEqual(clean_training_rows(p, d, 2440).tolist(), [200, 964])

    def test_controls_and_flat_limits(self):
        a = np.full((130, 7), 100, dtype=np.int64)
        d = np.array([101])
        a[:, 5] = 50
        a[101:] = -100
        b = base_x(a, d)
        self.assertEqual(b.tolist(), [[0., 0., 0., 0., 0., 0., .5, .5, 0.]])
        a[100, 3] = a[100, 1] = 102
        b = base_x(a, d)
        self.assertEqual(b.tolist(), [[200., 200., 200., 200., 0., 0., 1., 1., 200.]])
        m = np.zeros((130, 2), dtype=np.int64)
        m[96, 1] = 10**8
        m[97:] = 10**12
        x = extended(b, m, d, 5)
        np.testing.assert_allclose(x[0, 9:], np.log(2)*np.array([0, 1, -1, -1, -1, 200]))

    def test_constant_and_balanced(self):
        b = np.zeros((80, 3))
        y = np.tile([[1, 0], [0, 1]], (40, 1))
        fit = estimate(b, y)
        self.assertEqual(fit["scale"], [1., 1., 1.])
        self.assertEqual(score(b, fit).tolist(), [0]*80)

    def test_poisoning_after_decision_and_in_purge_cannot_change_predictions(self):
        rng = np.random.default_rng(9901)
        p = np.full((8000, 7), 100000, dtype=np.int64)
        p[:, 0] += rng.integers(-10, 11, len(p))
        p[:, 3] = p[:, 0]
        p[:, 1] = 100020
        p[:, 2] = 99980
        p[:, 5] = rng.integers(0, 100000, len(p))
        m = rng.integers(1, 10**10, size=(len(p), 2))
        calls = pd.DataFrame(dict(d=[START+7200*M], margin=[1], net15=[-1]))
        def one():
            f, fits, out = block(p, m, np.arange(200, 7800, 5), 5, START+7000*M, calls)
            return json.dumps(fits, allow_nan=False), out.to_dict()
        ref = one()
        p[5560:7000] = -1
        p[7200:] = -1
        m[7196:] = 10**14
        self.assertEqual(ref, one())
