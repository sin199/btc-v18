"""Integrity tests for the follow-up evidence and run-level reports."""
from pathlib import Path
from copy import deepcopy

import tempfile
import unittest
from unittest.mock import patch
import certify
import crosscheck
import diagnose
from test_score import row
from test_paired import T, PRICE, pair, synthetic, observe


def fixture():
    r = dict(issued=T+4100,bar=T)
    q = synthetic()
    req = ('synthetic-0',r,0,'sample',q)
    alt = dict(t=T+4150,price=PRICE-1,previous_t=T+3600,previous_trade_id=50,
               previous_price=PRICE,trade_id=51,received=T+30000,cross_received=T+31000)
    ticks = [[50,T+3600,PRICE],[51,T+4150,PRICE-1]]
    data = dict(key=req[0],sha256='sample',open=alt,
                page=dict(after=54,limit=8,received=T+25000,ticks=ticks))
    return req,data


class Evidence(unittest.TestCase):
    def test_new_open(self):
        req,data=fixture()
        with patch.object(observe,'now',return_value=T+50000):
            self.assertEqual(crosscheck.validate(req,data),data)
            for ix,value in [(0,49),(1,T+3700),(2,PRICE-1)]:
                wrong=deepcopy(data)
                wrong['page']['ticks'][0][ix]=value
                with self.assertRaises(ValueError):
                    crosscheck.validate(req,wrong)
            bad=deepcopy(data)
            bad['open']['price']=PRICE+3
            with self.assertRaises(ValueError):
                crosscheck.validate(req,bad)

    def test_end(self):
        r = dict(issued=T+4100)
        q = pair(r,45)
        req = ('synthetic-45',r,45,'answer-hash',q)
        ticks = [[q[p+'trade_id'],q[p+'t'],q[p+'price']] for p in ('previous_','')]
        data = dict(sha256=req[3],key=req[0],
                    page=dict(after=1115,limit=8,received=q['cross_received'],ticks=ticks))
        with patch.object(observe,'now',return_value=q['cross_received']):
            self.assertEqual(crosscheck.validate(req,data),data)
            ticks[0][2] += 1
            with self.assertRaises(ValueError):
                crosscheck.validate(req,data)

    def test_pack(self):
        req,data=fixture()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'x.gz'
            crosscheck.pack({req[0]:data},path)
            self.assertEqual(list(crosscheck.read_cache(path)),[data])
            with self.assertRaises(FileExistsError):
                crosscheck.pack({req[0]:data},path)
            other = Path(tmp)/'other.gz'
            crosscheck.pack({req[0]:data},other)
            self.assertEqual(other.read_bytes(),path.read_bytes())

    def test_late_commit(self):
        r=dict(issued=T+4100)
        ack=dict(git_ms=T+5000,confirmed_ms=T+1804100)
        times=certify.check_time(r,ack)
        self.assertEqual(times['before_git'],1)
        self.assertEqual(times['before_readback'],0)
        self.assertIsNone(times['before_http'])
        ack.update(git_ms=T+1805000,confirmed_ms=T+1806800,http_date_ms=T+1807000)
        self.assertFalse(certify.check_time(r,ack)['before_git'])
        with self.assertRaises(ValueError):
            certify.check_time(r,dict(git_ms=T+3000,confirmed_ms=T+5000))

    def test_runs(self):
        data=[row(0,1,1,1,state='missing'),row(1,1,-1,-1),dict(state='missed'),
              row(3,1,-1,1),row(4,-1,-1,-1)]
        s=diagnose.run_stats(data,'d1')
        self.assertEqual([s[k] for k in ('up_longest','up_runs','down_runs','segments')],[2,2,1,3])
        self.assertEqual(s['first_verified'],2)
        self.assertEqual(s['first_correct'],2)
        self.assertEqual(s['extra_verified'],1)
        self.assertEqual(s['extra_correct'],0)
        self.assertEqual(diagnose.run_stats(data,'d2')['segments'],3)

    def test_changed_anchor(self):
        req,data=fixture()
        r=dict(row(0,1,-1,-1,when=4100),bar=T,start_id=50,price=PRICE,
               end_price=PRICE-.5,quote_age_ms=500)
        stats=diagnose.sensitivity([r],{'okx-'+str(T)+'-0':data})
        self.assertEqual(stats['d1']['gained'],1)
        self.assertEqual(stats['d2']['lost'],1)
        self.assertEqual(stats['sign_changes'],1)
        self.assertEqual(diagnose.sensitivity([r],{})['missing_pairs'],1)


if __name__=='__main__':
    unittest.main()
