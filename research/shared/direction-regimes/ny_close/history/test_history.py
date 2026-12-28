"""Adversarial calendars for the fixed historical comparison. No network access."""
from contextlib import redirect_stdout
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import pandas as pd

from .calls import proposal
from .audit_calls import roster
from .grade import grade, ledger, summarise, paired, decision
from .audit_grade import inspect
from ..design import save, dump


class Earlier(unittest.TestCase):
    def test_visibility(self):
        p = np.full((50,6),10.0)
        p[:,0] = np.arange(50)*60000
        s = p[:48].copy()
        self.assertEqual(proposal(p,s)["side"],0)
        p[-1,4] = 11
        self.assertEqual(proposal(p,s)["side"],-1)
        p[-1,4] = 9
        self.assertEqual(proposal(p,s)["side"],1)
        s[-1,5] = 0
        self.assertEqual(proposal(p,s)["side"],0)
        s[-1,5] = np.nan
        self.assertEqual(proposal(p,s)["side"],0)
        with self.assertRaises(ValueError):
            proposal(p,p[2:])

    def test_precondition(self):
        rows = []
        for j,(side,pre,hit) in enumerate([(1,-1,300),(-1,-1,1799),(0,-1,600),
                                           (1,0,301),(1,-1,299),(1,-1,1800)]):
            rows.append(dict(day="2020-01-01",clock="15:50",t=j,d=1,lag=180,method="unit",
                             flag=0,entry=10000,end=10015,pre_sec=pre,hit_sec=hit,first_side=side))
        d = grade(pd.DataFrame(rows))
        self.assertEqual(d.available.tolist(),[1,1,0,0,0,0])
        self.assertEqual(d.lead_ok.tolist(),[1,0,0,0,0,0])
        self.assertEqual(d.lead_wrong.tolist(),[0,1,0,0,0,0])
        self.assertAlmostEqual(d.net_bp[0],.9895)
        self.assertAlmostEqual(d.stress_bp[0],-15.0225)

    def test_all_slots_artificial_outcomes(self):
        # Cross-check the complete registered dimensions without looking at any real outcomes.
        with TemporaryDirectory() as folder:
            where = Path(folder)
            q,flags = [],[]
            for i,(_,_,t) in enumerate(roster()):
                flags.append(dict(t=t,flag=int(i%13==0)))
                for lag in (180,360):
                    j = i+lag//180
                    q.append(dict(t=t,lag=lag,entry=0 if j%43==0 else 100001,
                                  end=0 if j%71==0 else 100001+(j%21-10)*31,
                                  first_side=j%3-1 if j%7 and j%43 else 0,
                                  hit_sec=j%2000 if j%7 and j%43 else -1,
                                  pre_sec=-1 if j%11 else 32))
            save(pd.DataFrame(q),where/"quotes.csv.gz")
            save(pd.DataFrame(flags),where/"quality.csv")
            x = ledger(where)
            s = summarise(x)
            for label,data in (("summary.csv",s),("comparison.csv",paired(x)),
                               ("ledger.csv.gz",x),("monthly.csv",summarise(x,True))):
                save(data,where/label)
            dump(decision(s),where/"targets.json")
            with redirect_stdout(io.StringIO()):
                inspect(where,where,where/"audit.json")
            self.assertEqual(len(x),8000)


if __name__=="__main__":
    unittest.main()
