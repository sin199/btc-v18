from unittest import TestCase
from near.inputs import TEST, DAY, MIN
from near.tape import SPAN, schedule,folder
from pathlib import Path


class TestTape(TestCase):
    def test_cross_day_and_overlapping(self):
        start=TEST+DAY
        p=schedule([start,start-8*MIN,start+7*MIN,start+60*MIN])
        self.assertEqual(p['2026-06-01'],[(0,86400-8*60,86400,0)])
        self.assertEqual(p['2026-06-02'],[(0,0,7*60+SPAN,0),(0,3600,3600+SPAN,0)])

    def test_storage_and_grid(self):
        with self.assertRaises(ValueError):
            schedule([TEST+500])
        a=folder(Path('.'),schedule([TEST]))
        self.assertNotEqual(a,folder(Path('.'),schedule([TEST+MIN])))
