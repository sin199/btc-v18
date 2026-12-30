import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np

from .flow import GAP, SPAN, N, agree, pressure, rounded
from .source import BAD, bounds, parse, schedule


class TestFlow(unittest.TestCase):
    def test_rolls(self):
        jobs = list(schedule())
        self.assertEqual(len(jobs), 160)
        self.assertEqual(jobs[0].name, "BTCUSDT_220325-1m-2021-11.zip")
        self.assertEqual(jobs[-1].name, "BTCUSD_261225-1m-2026-11.zip")
        self.assertEqual(len(set(j.symbol for j in jobs)), 40)
        for k in range(0, len(jobs), 4):
            block = jobs[k:k+4]
            self.assertEqual(len({i.symbol for i in block}), 1)
            self.assertEqual(block[0].roll, block[1].month)
            self.assertEqual(bounds(block[0])[1], bounds(block[1])[0])
            self.assertEqual(bounds(block[2])[1], bounds(block[3])[0])

    def test_units_and_zero_vs_gap(self):
        for job, v, q, expected in [(list(schedule())[0], "0.005", "0.001", -3),
                                    (list(schedule())[4], "5", "3", 1)]:
            start, _ = bounds(job)
            with TemporaryDirectory() as tmp:
                f = Path(tmp)/job.name
                with ZipFile(f, "w") as z:
                    z.writestr(f.stem+".csv", f"{start},8,8,7,7,{v},{start+59999},0,2,{q},0,0\n"
                               f"{start+60000},7,7,7,7,0,{start+119999},0,0,0,0,0\n")
                flow, report = parse(job, f)
                self.assertEqual((report["rows"], report["zero"]), (2, 1))
                self.assertEqual(flow[:3].tolist(), [expected, 0, BAD])
                with ZipFile(f, "w") as z:
                    z.writestr(f.stem+".csv", f"{start},8,8,7,7,1,{start+59999},0,2,2,0,0\n")
                with self.assertRaises(ValueError):
                    parse(job, f)

    def test_trailing_only(self):
        x = np.ones(SPAN+30, dtype="<i8")
        h = np.array([SPAN-1, SPAN, SPAN+5, SPAN+10, SPAN+15])
        x[SPAN:SPAN+15] = -1
        before = pressure(x, h)
        self.assertEqual(before.tolist(), [GAP, 10000, 3333, -3333, -10000])
        x[SPAN+15:] = BAD
        np.testing.assert_array_equal(before, pressure(x, h))
        x[0] = BAD
        self.assertEqual(pressure(x, h)[1], GAP)
        self.assertEqual(pressure(x, h)[2], 3333)
        self.assertEqual(pressure(np.zeros_like(x), h)[1], GAP)
        x[0] = 1
        x[SPAN:SPAN+15] = -7
        self.assertEqual(pressure(x, h)[4], -70000)

    def test_ties_even_and_common_sign(self):
        s = np.full(4, N*20000**2, dtype=np.int64)
        np.testing.assert_array_equal(rounded(np.array([1, 3, 5, -7]), s), [0, 2, 2, -4])
        u = np.array([1, 0, 8, -7, GAP, 3])
        c = np.array([-9, 4, 6, -9, 0, GAP])
        self.assertEqual(agree(u, c).tolist(), [0, 0, 6, -7, GAP, GAP])


if __name__ == "__main__":
    unittest.main()
