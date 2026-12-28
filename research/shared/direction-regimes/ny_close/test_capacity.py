"""Prove on short calendars, including ambiguous and unavailable labels."""
from itertools import product, combinations_with_replacement
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import numpy as np

from .capacity import classes, maximum, parse, validate, scope
from .audit_capacity import bucket


def exhaustive(rows):
    n = len(rows)
    best = 0
    for acts in product((0,1,2),repeat=n):
        size = sum(d!=0 for d in acts)
        if size>best and all(10*sum(bool(d & item[j]) for d,item in zip(acts,rows,strict=True))
                             >=7*size for j in range(2)):
            best = size
    return best


class Calendars(unittest.TestCase):
    def test_all_direction_sets(self):
        masks = list(product(range(4),repeat=2))
        for a,b in masks:
            cls = classes(np.array([a]),np.array([b]))
            x,y = ({v for v in (1,2) if v & u} for u in (a,b))
            self.assertEqual(cls[bucket(x,y)],1)
        for rows in combinations_with_replacement(masks,3):
            self.assertEqual(maximum(classes(*np.asarray(rows).T)),exhaustive(rows))

    def test_minimum_joint(self):
        self.assertLess(maximum((239,412,0,0,0)),600)
        self.assertGreaterEqual(maximum((240,411,0,0,0)),600)
        self.assertEqual(maximum((145,22,130,36,318)),290)

    def test_time_only(self):
        with TemporaryDirectory() as folder:
            file = Path(folder)/"calendar.csv"
            lo,hi,k = scope("2023-12","2026-06")
            self.assertEqual(k,30)
            file.write_text(f"method,t\nNY,{lo}\n")
            self.assertEqual(len(validate(parse(file),lo,hi)),1)
            for bad in ("method,t,d\nM,1701388800000,1\n",
                        f"method,t\nNY,{hi}\n",f"method,t\nNY,{lo}\nNY,{lo}\n"):
                file.write_text(bad)
                with self.assertRaises(ValueError):
                    validate(parse(file),lo,hi)


if __name__=="__main__":
    unittest.main()
