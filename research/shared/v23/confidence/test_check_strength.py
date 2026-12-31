"""No look-ahead, no replacement for missing slots and no tolerance for a rank change."""
from copy import deepcopy
from unittest import TestCase, main

from check_strength import check
from field_audit import GRID, TERMS, T


class TestStrength(TestCase):
    def setUp(self):
        t = GRID[2]
        self.tape = [[t-k*T, 100, 100, 100, 100, 1] for k in range(288, -1, -1)]
        self.rows = [dict(t=GRID[1], missing=True), dict(t=t, calls=[
            dict(h=h, c1=0, level=0) for h in TERMS])]

    def test_no_future_or_missing(self):
        a = check(self.rows, self.tape)
        self.assertEqual(a[0], 3)
        self.assertEqual(a[1][1], GRID[2])
        self.assertEqual(a[1][2], 0)
        self.assertIsNone(a[2])
        self.assertEqual(a, check(self.rows, self.tape+[[GRID[3],100,120,60,120,1]]))
        self.assertEqual(check(self.rows[:1], [])[0], 0)

    def test_bad_data(self):
        for bad in (dict(c1=1),dict(level=1),dict(h=60)):
            trial = deepcopy(self.rows)
            trial[1]['calls'][0].update(bad)
            with self.assertRaises(ValueError):
                check(trial,self.tape)
        with self.assertRaises(ValueError):
            check(self.rows, self.tape+self.tape[:1])
        with self.assertRaises(ValueError):
            check(self.rows, self.tape[:-1]+[[GRID[2],100,100,100,100,0]])


if __name__ == '__main__':
    main()
