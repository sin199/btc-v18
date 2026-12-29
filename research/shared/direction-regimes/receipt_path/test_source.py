"""Boundary and stream tests. Run with the compiled decoder as the sole argument."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import unittest

import numpy as np
from .archive import windows
from .bundle import compress, pack
from .expiry import live, interval
from .schedule import START, DAY

EXE = None


def line(order, price, when):
    return f"{order},{price},1.00,1234.56,{START+when},true\n"


class Decode(unittest.TestCase):
    def run_day(self, tape, ok=True):
        result = subprocess.run([str(EXE), str(START), "0", "500", "800", "1300"],
                                input=tape.encode(), capture_output=True)
        self.assertEqual(result.returncode == 0, ok)
        return result

    def test_merge_and_utc(self):
        self.assertEqual(windows([START+10000, START+600000, START+5000000], START),
                         [[0, 2710000], [4940000, 7110000]])
        self.assertEqual(windows([START+DAY-8000], START+DAY), [[0, 2102000]])

    def test_first_extrema_last_exclusive(self):
        data = "id,price,qty,quote_qty,time,is_buyer_maker\n"
        items = [(1, "10.20", 1), (2, "12", 1), (3, "8.21", 1), (5, "9.700", 1),
                 (6, "1.5", 500), (7, "1", 800), (8, "2", 1299), (9, "3", 1300)]
        r = self.run_day(data+"".join(line(*value) for value in items))
        raw = np.frombuffer(r.stdout[:-34560], dtype="<i4").reshape(-1, 6)
        self.assertEqual(raw.tolist(), [[1, 1020, 1200, 821, 970, 4], [800, 100, 100, 100, 100, 1],
                                        [1299, 200, 200, 200, 200, 1]])
        grid = np.zeros((1440, 3), dtype="<i8")
        grid[0] = [START+1, 1020, len(items)]
        self.assertEqual(sha256(grid.tobytes()).digest(), sha256(r.stdout[-34560:]).digest())
        self.assertEqual(r.stderr.strip(), b"8 1 1")

    def test_fail_closed(self):
        for bad in (line(1, "5.123", 10), line(1, "1", -1), line(3, "1", DAY), "",
                    line(1, "1", 7)+line(1, "1", 8), line(1, "1", 9)+line(2, "1", 8)):
            self.run_day(bad, False)

    def test_masks_and_anchor(self):
        a = np.array([[-1, 3, 7, 1, 5, 3], [0, 2, 4, 1, 2, 3], [5, 2, 3, 2, 2, 2],
                      [50000, 8, 9, 7, 9, 2], [120000, 4, 8, 4, 4, 2],
                      [309999, 2, 2, 2, 2, 1], [310000, 1, 1, 1, 1, 1],
                      [1920000, 8, 9, 8, 8, 4], [2109999, 11, 11, 11, 11, 1]], dtype="<i4")
        ref, spine, left, right, hi, lo = compress(a)
        self.assertEqual(ref.tolist(), [-1, 5])
        self.assertEqual(spine.tolist(), [[0, 4, 1], [50000, 9, 1]])
        self.assertEqual(left.tolist(), [[120000, 4], [309999, 2]])
        self.assertEqual(right.tolist(), [[120000, 8], [309999, 11]])
        self.assertEqual((hi[0], lo[0], hi[1], lo[1], hi[-1]), (4, 1, 0, 0, 0))
        x = {}
        pack([left, right], "a", ["ms", "price"], x)
        self.assertEqual(np.cumsum(x["a_ms"]).tolist(), [120000, 309999, 120000, 309999])


class Gate(unittest.TestCase):
    def test_exact_touch_and_lag(self):
        front = [(0, 1000, 1000), (105000, 1001, 1000), (284999, 1001, 999)]
        self.assertEqual(interval(1000, 1, front), (120000, 120001))
        self.assertEqual(interval(1000, -1, front), (120000, 300000))
        self.assertTrue(live(1000, 1, front, 120000))
        self.assertFalse(live(1000, 1, front, 120001))
        self.assertFalse(live(1000, -1, front, 300000))
        self.assertFalse(live(1000, -1, [], 300000))
        self.assertFalse(live(0, 1, front, 120000))

    def test_random_prefixes(self):
        rng = np.random.default_rng(201229)
        for _ in range(300):
            times = np.sort(rng.choice(300000, size=32, replace=False))
            tape = list(zip(times, rng.integers(10000, 10012, 32), rng.integers(9989, 10001, 32)))
            for side in (1, -1):
                a, b = interval(10000, side, tape)
                for r in [120000, 300000, *rng.integers(120000, 300001, 10)]:
                    expected = live(10000, side, [v for v in tape if v[0] < r-15000], r)
                    self.assertEqual(expected, a <= r < b)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve()
    unittest.main()
