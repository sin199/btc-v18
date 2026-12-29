"""Toy histories only. No outcome data is required for the selection logic."""
import unittest
from .chronology_lock import Candidate,select,M,DAY


def event(minute,passed=0,side=-1,key="V",start=0):
    return Candidate(20*DAY+minute*M,20*DAY+start*M,"primary",side,key,passed)


class Chronology(unittest.TestCase):
    def test_only_latest_mature_same_type_is_claimed(self):
        history=[event(0,1),event(1,1),event(2,1,1),event(3,1,key="KV"),event(5,1),
                 event(59),event(62),event(63),event(64),event(65),event(70),event(120)]
        r=list(select(history))
        self.assertEqual([d["anchor"] for d in r if d["arm"]=="Q"],[history[j].t for j in [1,0,4]])
        self.assertEqual([d["kept"] for d in r],[1,0,0,0,0,1,0,0])

    def test_age_boundaries_and_block_reset(self):
        self.assertEqual(len(list(select([event(0,1),event(10080)]))),2)
        self.assertEqual(len(list(select([event(0,1),event(10081)]))),1)
        self.assertEqual(len(list(select([event(0,1),event(60)]))),2)
        self.assertEqual(len(list(select([event(0,1),event(60,start=60)]))),1)
        r=list(select([event(0,1),event(40,1,start=40),event(60,1,start=40)]))
        self.assertEqual([d["kept"] for d in r],[1,0,1])

    def test_reject_out_of_order(self):
        for m in (2,3):
            with self.assertRaises(ValueError):
                list(select([event(3,1),event(m)]))

    def test_integer_minute_prefixes(self):
        data=[event(i,int(i%15==0),1 if i%2 else -1) for i in range(200)]
        all_rows=list(select(data))
        for i,r in enumerate(data):
            self.assertEqual(list(select(data[:i+1])),[a for a in all_rows if a["t"]<=r.t])
