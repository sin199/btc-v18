"""Targeted offline regressions for continuity, receipt freshness and delayed denominators."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest

from audit import MARKET, observation, score, verify_pair
from feed import NoEvidence, before_bar, replay_stream, SYMBOL
from observe import accept_origin, early_shape, once, times


B=times()[0][0]


def frame(c,t,data,action=None):
    row={'arg':{'channel':c,'instId':SYMBOL},'data':[dict(ts=str(t),**data)]}
    if action:
        row['action']=action
    return [t+2,(t-B+250000)*1000000,row]


def book(t,seq,prior,bids,asks,action='update'):
    return frame('books',t,dict(seqId=seq,prevSeqId=prior,bids=bids,asks=asks),action)


def trade(t,i,side='buy'):
    return frame('trades-all',t,dict(tradeId=i,side=side,instId=SYMBOL,px='50000.1',sz='0.14'))


def fake_origin():
    source={name:None for name in ('flow','trend','price_only')}
    return dict(bar=B,issueAt=B+9000,baseline=dict(g2=[1,0,-1],d1=[-1,1,-1],hourSide=1),
                candidate=dict(controls=source,direction=-1),
                start=dict(venue='okx',t=B+8900,trade_id=700,price=50000,receivedAt=B+8990))


class Cases(unittest.TestCase):
    def test_continuity_snapshot_delete_and_same_ms(self):
        a=book(B-200000,10,-1,[['50000','2'],['49999','1']],[['50002','3']], 'snapshot')
        b=book(B-100000,16,10,[['50000','0']],[['50002','6']])
        c=book(B-100000,17,16,[['50001','4']],[])
        d=book(B+100,17,17,[],[])
        self.assertEqual([p['bid'] for p in replay_stream('books',[a,b,c,d])],[50000,49999,50001,50001])
        bad=deepcopy(c)
        bad[2]['data'][0]['prevSeqId']=11
        with self.assertRaisesRegex(NoEvidence,'sequence'):
            replay_stream('books',[a,b,bad])
        with self.assertRaisesRegex(NoEvidence,'snapshot'):
            replay_stream('books',[b])
        t=[trade(B+k,i) for k,i in [(0,1),(0,2),(1,3),(2,4)]]
        self.assertEqual([r['id'] for r in replay_stream('trades-all',t)],[1,2,3,4])
        with self.assertRaisesRegex(NoEvidence,'ID gap'):
            replay_stream('trades-all',[t[0],t[2]])
        with self.assertRaisesRegex(NoEvidence,'received clock'):
            replay_stream('trades-all',[t[2],t[1]])

    def test_post_bar_watermark_is_required_and_excluded(self):
        pts=[{'t':B-140000},{'t':B-10000},{'t':B-900},{'t':B+1}]
        a,b=before_bar(B,pts,pts)
        self.assertTrue(all(row['t']<B for row in a+b))
        with self.assertRaisesRegex(NoEvidence,'coverage'):
            before_bar(B,pts[:-1],pts)
        with self.assertRaisesRegex(NoEvidence,'coverage'):
            before_bar(B,pts,pts[1:])
        missing=early_shape({'bar':B,'failures':{'trades-all':'closed'}})
        self.assertIsNone(missing['direction'])

    def test_first_quote_must_join_the_venue_clock(self):
        start={'receivedAt':B+7327,'clock':{'deviceReceivedAt':B+7300},'t':B+6300}
        self.assertEqual(accept_origin(B,start,B+7600,B+6000),B+7627)
        with self.assertRaisesRegex(NoEvidence,'align'):
            accept_origin(B,start,B+15000,B+14000)
        with self.assertRaisesRegex(NoEvidence,'align'):
            accept_origin(B,start,B+7527,B+7500)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'unique.json'
            a=once(p,{'signed':B})
            self.assertEqual(sha256(p.read_bytes()).hexdigest(),a)
            with self.assertRaises(FileExistsError):
                once(p,{'signed':B+1})
            self.assertEqual(sha256(p.read_bytes()).hexdigest(),a)

    def pair(self):
        o=fake_origin()
        receipt={'issueSha256':'c'*64}
        due=o['issueAt']+120000
        a=dict(instId=SYMBOL,ts=str(due-10),tradeId='1000',px='50100',sz='0.1')
        b=dict(instId=SYMBOL,ts=str(due+3000),tradeId='1001',px='50101',sz='0.05')
        pages=[]
        for j,(suffix,rows) in enumerate([('2&after='+str(due)+'&limit=1',[a]),
              ('1&after=1002&limit=2',[b,a]),('1&before=999&after=1002&limit=2',[a,b])]):
            data=json.dumps({'code':'0','data':rows})
            t=due+19000+j*900
            pages.append(dict(url=MARKET+suffix,status=200,sha256=sha256(data.encode()).hexdigest(),
                              body=data,requested=t,received=t+700))
        p=dict(bar=B,issueAt=o['issueAt'],due=due,offset=2,issueSha256='c'*64,pages=pages,
               previous=dict(id=1000,t=due-10,price=50100),next=dict(id=1001,t=due+3000,price=50101))
        return o,receipt,p

    def test_raw_adjacent_prices_and_not_available_at_cutoff(self):
        o,r,p=self.pair()
        self.assertEqual(verify_pair(p,o,r,2,p['due']+30000)['id'],1001)
        for mutate in [lambda q:q.update(issueSha256='x'),lambda q:q['previous'].update(id=999),
                       lambda q:q['pages'][2].update(sha256='x')]:
            x=deepcopy(p)
            mutate(x)
            with self.assertRaises(NoEvidence):
                verify_pair(x,o,r,2,p['due']+30000)
        with self.assertRaisesRegex(NoEvidence,'page'):
            verify_pair(p,o,r,2,p['due']+19900)

    def test_delay_uses_a_new_full_interval_and_ties_fail(self):
        origin=fake_origin()
        t=origin['issueAt']
        row={'origin':origin,'points':{2:{'id':800,'t':t+120000,'price':49700},
              30:{'id':980,'t':t+1800000,'price':49900},
              32:{'id':990,'t':t+1920000,'price':49800},
              5:{'id':801,'t':t+300000,'price':49600},
              35:{'id':991,'t':t+2100000,'price':49600}}}
        immediate=observation(row,30,'quote',t+2200000,True)
        two=observation(row,30,'late2',t+2200000,True)
        five=observation(row,30,'late5',t+2200000,True)
        self.assertEqual([o['actual'] for o in (immediate,two,five)],[-1,1,0])
        book=score([immediate,two,five],'book')
        self.assertEqual((book['correct'],book['checked'],book['missing']),(1,3,0))
        self.assertEqual(book['same']['always_up']['control'],1)
        self.assertEqual(book['same']['always_down']['control'],1)
        del row['points'][5]
        five=observation(row,30,'late5',t+2200000,True)
        self.assertEqual(score([five],'book')['missing'],1)


if __name__=='__main__':
    unittest.main()
