"""Public-interface regression tests. Use fabricated inputs only."""
from pathlib import Path
import tempfile
import unittest
import pandas as pd

from .filter_file import validate,scope,parse


class Validation(unittest.TestCase):
    def setUp(self):
        self.lo,self.hi,k = scope("2023-12","2026-06")
        self.assertEqual(k,30)
        self.df = pd.DataFrame(dict(method=["A","A","A"],t=[self.lo+j*60000 for j in range(3)],
                                    d=[1,-1,0]))

    def test_unique_slots(self):
        self.assertEqual(len(validate(self.df,self.lo,self.hi)),2)
        for bad in [self.df.iloc[[0,1,0]],self.df.iloc[::-1],self.df.assign(t=self.df.t+1),
                    self.df.assign(t=self.df.t+315360000000),self.df.assign(d=3),
                    self.df.assign(method="=bad"),self.df.assign(d=0.3)]:
            with self.assertRaises(ValueError):
                validate(bad,self.lo,self.hi)

    def test_invalid_months(self):
        for a,b in [("2021-11","2023-02"),("2026-11","2027-01"),("2023-02","2023-02"),
                    ("2023-06","2023-03"),("2024-3","2024-08")]:
            with self.assertRaises(ValueError):
                scope(a,b)

    def test_time_units(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"a.csv"
            for row in ["A,1701388800,1","A,1701388800000,1.0","A,1701388800000,1,X"]:
                path.write_text("method,t,d\n"+row+"\n")
                with self.assertRaises(ValueError):
                    parse(path)
            self.df.to_csv(path,index=False)
            pd.testing.assert_frame_equal(parse(path),self.df)

    def test_archive_tail(self):
        lower,upper,_ = scope("2026-11","2026-12")
        for minute in (0,1,36):
            with self.assertRaises(ValueError):
                validate(self.df.iloc[:1].assign(t=upper-minute*60000),lower,upper)
        ok = self.df.iloc[:1].assign(t=upper-37*60000)
        self.assertEqual(len(validate(ok,lower,upper)),1)


if __name__=="__main__":
    unittest.main()
