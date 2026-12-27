import unittest
from dataclasses import replace
from near.arrival.state import classify,Candle

A=Candle(0,60000,100000,100000,100000,100000,50)
B=Candle(60000,120000,100000,100000,100000,100000,50)


class Receipt(unittest.TestCase):
    def check(self,items,delay=180000,pad=60):
        return classify(0,delay,pad,100000,items)

    def test_cutoff_before_bar_close(self):
        def bars():
            yield A
            raise AssertionError('future read')
        self.assertEqual(self.check(bars(),179999).kind,'inside')
        self.assertEqual(self.check(bars(),180000,120).kind,'inside')
        self.assertEqual(self.check(bars(),119999).kind,'unknown')

    def test_hits_survive_reversion(self):
        for k in [replace(A,low=99800),replace(A,high=100200)]:
            s=self.check([k,B])
            self.assertEqual((s.kind,s.first_minute,s.last_price),('moved',0,100000))

    def test_missing_and_scrambled(self):
        for pair in ([A],[B,A],[A,A],[A,replace(B,volume=0)],[A,replace(B,low=100003)],
                     [A,replace(B,end_ms=120001)]):
            self.assertEqual(self.check(pair).kind,'unknown')

    def test_exact_distance_does_not_predict_direction(self):
        for c,s in [(100150,1),(99850,-1)]:
            bar=replace(B,high=max(100000,c),low=min(100000,c),close=c)
            a=self.check([A,bar])
            self.assertEqual((a.kind,a.warning_side),('near',s))
            self.assertEqual(self.check([A,replace(bar,close=c-s)]).kind,'inside')

    def test_wick_below_threshold(self):
        self.assertEqual(self.check([replace(A,high=100199),B]).kind,'inside')
