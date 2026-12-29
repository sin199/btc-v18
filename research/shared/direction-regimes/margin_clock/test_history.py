"""No network access during tests."""
from unittest import TestCase
from .history import decode, pages, Page, START, M, END, SIDES


class History(TestCase):
    def test_http_embargo(self):
        from .history import holdoff
        self.assertEqual(holdoff("HTTP/2 429\r\nRetry-After: 325\r\n", 310), 327)
        self.assertEqual(holdoff("retry-after: 25", 310), 310)

    def test_time_range(self):
        for side in SIDES:
            plan = [p for p in pages() if p.side == side]
            self.assertEqual((plan[0].start, plan[-1].end), (START, END))
            self.assertTrue(all(a.end == b.start for a, b in zip(plan, plan[1:])))
            self.assertTrue(all(p.end - p.start <= M*9600 for p in plan))
            self.assertIn(f"end={END-1}&", plan[-1].url)

    def test_zero_vs_missing(self):
        page = Page("long", START, START+3*M)
        raw = f'[[{START},0],[{START+2*M},2.000000015]]'.encode()
        v, s = decode(page, raw)
        self.assertEqual(v.tolist(), [0, -1, 200000002])
        self.assertEqual((s["gaps"], s["rounded"]), (1, 1))

    def test_bad_inputs(self):
        from json import dumps
        page = Page("short", START, START+2*M)
        good = [START, 10]
        for rows in ([good, good], [[START-1, 5]], [[START+M, 9], good],
                     [[START+M*2, 5]], [[START+1, 5]], [[START, -2]], [[START, True]],
                     [[START, None]], [[START, 1, 2]], ["error", 10020], {}):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                decode(page, dumps(rows).encode())
