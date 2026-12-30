from unittest import TestCase
import numpy as np
import pandas as pd
from .evaluate import expand, RULES


class Checks(TestCase):
    def test_silent_and_flat(self):
        f = pd.DataFrame([dict({k: 1 for k in RULES}, Lead=-1, FxLead=0, event=0, fee=0., turns=2.,
                               e_flag=0, f_flag=0, actual=outcome, move=move)
                          for outcome, move in [(-1, -17.), (0, 0.), (0, np.nan)]])
        z = expand(f)
        h = z[z.rule == "Lead"]
        self.assertEqual(h.correct.tolist(), [1, 0, 0])
        self.assertEqual(h.fixed.tolist(), [1, 0, 0])
        self.assertEqual(h.priced.tolist(), [1, 1, 0])
        self.assertEqual(h.net7.iloc[0], 3.)
        fx = z[z.rule == "FxLead"]
        self.assertEqual(fx.correct.sum(), 0)
        self.assertEqual(fx.issued.sum(), 0)
        self.assertTrue(fx.net7.isna().all())
