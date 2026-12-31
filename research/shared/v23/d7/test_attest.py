"""Offline checks. No GitHub writes, scheduled runs, trade requests or invented research records."""
from copy import deepcopy
import unittest

import attest as a
from evidence_rows import SLOTS,as_csv


def setup():
    # Actual four already public digests plus strictly synthetic boundary cases.
    seed=(a.DIR/'initial-digests.tsv').read_bytes()
    rows=[[r[k] for k in ('slot','bar','issued','saved_exchange')]+['valid',r['issue_sha256'],r['receipt_sha256'],'']
          for r in a.parse(seed)]
    for i,b in enumerate(SLOTS[4:],5):
        if i==6:
            rows.append([i,b,'','','missed','','','a'*64])
        elif i>10:
            rows.append([i,b,'','','not due','','',''])
        else:
            rows.append([i,b,b+6000,b+6020,'no auxiliary' if i==7 else 'valid','b'*64,'c'*64,''])
    index=as_csv('slot bar issued saved_exchange status issue_sha256 receipt_sha256 missing_sha256',rows,'\t')
    table=a.HEADER+a.encoded(index,5,10)
    events=[]
    for j,(i,k,h) in enumerate(a.verify_rows(index,table,seed)):
        commit='1'*40 if j else a.INITIAL
        number=j+1
        link=f'https://github.com/sin199/btc-v18/actions/runs/{number}'
        run={'head_sha':commit,'id':number,'event':'push','head_branch':'research/shared',
             'name':'V23 research checks','repository':'sin199/btc-v18','html_url':link,
             'created_at':'2026-12-31T09:45:27Z' if j else '2026-12-31T09:16:54Z'}
        events.append(dict(first=i,last=k,attachment_sha256=h,commit=commit,run=run))
    return index,table,seed,events


class Proof(unittest.TestCase):
    def test_timing(self):
        x,t,s,r=setup()
        def check():
            return a.tally(x,t,s,r,full=False)
        z=check()
        self.assertEqual([z['accepted'],z['confirmed'],z['remaining']],[9,9,0])
        self.assertEqual(z['groups'][0]['min_margin_ms'],796686)
        self.assertEqual(z['groups'][1]['min_margin_ms'],278000)
        r[1]['run']['created_at']='2026-12-31T09:50:05Z'
        self.assertEqual(check()['confirmed'],9)
        r[1]['run']['created_at']='2026-12-31T09:50:06Z'
        self.assertEqual(check()['confirmed'],8)
        r[1]['run']=None
        self.assertEqual(check()['confirmed'],4)
        self.assertEqual(check()['remaining'],5)
        with self.assertRaisesRegex(ValueError,'uncommitted'):
            a.tally(x,t,s,r)

    def test_provenance(self):
        x,t,s,r=setup()
        for bad in [{'head_sha':'2'*40},{'event':'pull_request'},{'repository':'wrong'},
                    {'head_branch':'main'},{'html_url':'https://example.org'},
                    {'created_at':'2026-12-31T09:00:00Z'}]:
            copy=deepcopy(r)
            copy[1]['run'].update(bad)
            with self.assertRaises(ValueError):
                a.tally(x,t,s,copy,full=False)

    def test_bytes(self):
        x,t,s,r=setup()
        for bad in [x.replace(b'b'*64,b'f'*64,1),x.replace(b'missed',b'valid'),
                    x.replace(b'\n',b'\r\n'),x.replace(b'9c7d9253',b'4c7d9253')]:
            with self.assertRaises(ValueError):
                a.verify_rows(bad,t,s)
        with self.assertRaises(ValueError):
            a.encoded(x,5,11)
        with self.assertRaisesRegex(ValueError,'future'):
            a.encoded(x,11,12)
        with self.assertRaises(ValueError):
            a.verify_rows(x,t+a.encoded(x,5,10),s)
        with self.assertRaises(ValueError):
            a.verify_rows(x,a.HEADER+a.encoded(x,6,10),s)
        with self.assertRaises(ValueError):
            a.verify_rows(x,t[:-1],s)


if __name__=='__main__':
    unittest.main()
