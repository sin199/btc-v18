from unittest import TestCase
import numpy as np
import pandas as pd

from receipt_path.path import lookup
from . import grade


class Scoring(TestCase):
    def test_quote_deadline(self):
        t, p = lookup(np.array([130000, 300000]), np.array([4, 7]), np.array(
            [120000, 120001, 130000, 299999, 300000]))
        self.assertEqual(t.tolist(), [0, 130000, 130000, 300000, 300000])
        self.assertEqual(p.tolist(), [0, 4, 4, 7, 7])

    def test_zero_and_funding(self):
        f = dict(window="primary", month="2024-01", Wait=1, Swap=1, minutes=2,
                 source_0=1, source_5=1, source_10080=1, event=100, **dict.fromkeys(grade.RULES, 1))
        z = pd.DataFrame([dict(f, received=i*3600000, USD=k, actual=v, early=v, priced=p,
                              move=v*10 if p else np.nan, fee=2, turnover=2)
                          for i, (k, v, p) in enumerate([(-1, -1, 1), (0, 1, 1), (1, 0, 1), (1, 0, 0)])])
        result = grade.decisions(z)
        q = result[(result.rule == "USD") & (result.calendar == "Swap")]
        self.assertEqual(q.correct.tolist(), [1, 0, 0, 0])
        self.assertEqual(q.net7.iloc[0], -2.)
        self.assertEqual(q.funded.sum(), 2)
        self.assertEqual(q.fixed.sum(), 1)
        self.assertEqual(q.spoiled.sum(), 1)
        self.assertTrue(np.isnan(q.net7.iloc[1]))
        report = grade.summary(result)
        r = report.query("window=='primary' & calendar=='Wait' & rule=='USD' & minutes==2 & side=='all'").iloc[0]
        self.assertEqual((r.n, r.correct, r.issued, r.accuracy, r.flat, r.priced), (4, 1, 3, .25, 1, 2))

    def test_cycle_comparator(self):
        rows = []
        for calendar in grade.CALENDARS:
            for lag in [2, 5]:
                for i, mo in enumerate(grade.RANGES["primary"]):
                    n = 25 if i < 5 else 24
                    for k in grade.RULES:
                        good = {"USD": 10, "X": 20*(i % 2), "Local": 20*(1-i % 2)}.get(k, 0)
                        rows.append(dict(window="primary", calendar=calendar, minutes=lag, rule=k,
                                         side="all", month=mo, n=n, correct=good))
        pair = grade.paired(pd.DataFrame(rows))
        self.assertTrue((pair.loc[pair.comparison == "best", "high"] == 0).all())
        self.assertTrue((pair.loc[pair.comparison == "best", "low"] < 0).all())
        self.assertTrue((pair.loc[pair.comparison == "X", "high"] > 0).all())
