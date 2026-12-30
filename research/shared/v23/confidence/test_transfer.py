"""Run without network calls, historical files or a live clock."""
from unittest import TestCase, main
from unittest.mock import patch
from urllib.error import HTTPError

from transfer import (FOLD_LIST, D, H, pd, np, hourly, first_each, compare,
                      check_fold, HORIZONS, fixed_choices, STEP)
from transfer_inputs import (YEAR, BOUNDARY, page_frame, ranges, acquire, feeds,
                             inventory_page, validate_inventory)
from availability import schedule, PLANNED
from transfer import enrich, validate, HERE
from capture import read


class TransferTests(TestCase):
    def test_fixed_years(self):
        fixed_choices()
        self.assertEqual(sum(e-s-H for s,e in FOLD_LIST),104976)
        self.assertEqual([FOLD_LIST[0][0],FOLD_LIST[-1][1]],[YEAR,2*YEAR])
        for years in (2,3):
            pages=list(ranges(YEAR*years))
            self.assertEqual(sum(n for _,n in pages),YEAR*years)
            self.assertEqual(pages[0][0],BOUNDARY)
            for a,b in zip(pages,pages[1:]):
                self.assertEqual(a[0]-a[1]*STEP,b[0])
            e,n=pages[-1]
            self.assertEqual(e-n*STEP,BOUNDARY-YEAR*years*STEP)
        with self.assertRaises(ValueError):
            list(ranges(YEAR))

    def test_zeros_only_in_inventory(self):
        r=read(HERE/'inputs/zero-page.json.gz')
        rows=inventory_page(r['rows'],r['end'],300)
        self.assertEqual(sum(x[-1]==0 for x in rows),7)
        bad=next(row.copy() for row in r['rows'] if row[5]=='0')
        bad[2]=str(float(bad[2])+10)
        with self.assertRaises(feeds.FeedError):
            inventory_page([bad],int(bad[0])+STEP,1)

    def test_fold_quarantine(self):
        b=pd.DataFrame(dict(t=BOUNDARY+np.arange(2*YEAR)*STEP,
            open=100.,high=100.,low=100.,close=100.,volume=1.))
        self.assertEqual(PLANNED,104976)
        self.assertTrue(all(f['eligible'] for f in schedule(b)))
        b.loc[YEAR+35*D,'volume']=0
        validate_inventory(b)
        with self.assertRaises(ValueError):
            validate(b)
        rows=schedule(b)
        self.assertTrue(rows[0]['eligible'])
        self.assertEqual(rows[1]['test_zero'],1)
        self.assertFalse(rows[1]['eligible'])
        self.assertTrue(all(f['train_zero']==1 for f in rows[2:]))
        self.assertFalse(any(f['eligible'] for f in rows[2:]))
        with self.assertRaisesRegex(ValueError,'eligible folds'):
            enrich(b,pd.DataFrame(),[])
        b.loc[YEAR+35*D,'volume']=1
        b.loc[10*D,'volume']=0
        early=schedule(b)
        self.assertFalse(early[0]['eligible'])
        self.assertTrue(all(f['eligible'] for f in early[1:]))
        b.loc[10*D,'high']=110
        with self.assertRaises(ValueError):
            schedule(b)
        b.loc[10*D,'volume']=-1
        with self.assertRaises(ValueError):
            schedule(b)

    def test_corrupt_page(self):
        rows=[[BOUNDARY-STEP,1.,2.,1.,2.,30.],[BOUNDARY,2.,3.,2.,2.,40.]]
        self.assertEqual(page_frame(rows,BOUNDARY,2).iloc[-1].volume,40.)
        for broken in (rows[:1],rows[::-1],[rows[0],rows[0]]):
            with self.assertRaises(ValueError):
                page_frame(broken,BOUNDARY,2)

    def test_explicit_denials_stop(self):
        def denied(*_):
            raise feeds.FeedError('HTTP 403') from HTTPError('https://www.okx.com',403,
                                                             'refused',{},None)
        with patch('transfer_inputs.market',side_effect=denied) as req, \
                patch('transfer_inputs.time.time',return_value=100), \
                patch('transfer_inputs.time.sleep') as sleep:
            with self.assertRaises(feeds.FeedError):
                acquire(BOUNDARY,300)
            req.assert_called_once()
            sleep.assert_not_called()

    def test_only_known_prices(self):
        start,stop=31*D,32*D
        b=pd.DataFrame({'close':200+np.cos(np.arange(stop)/10.)})
        threshold,r=hourly(b,start,stop)
        other=b.copy()
        other.loc[start+3:,'close']*=1.02
        later,t=hourly(other,start,stop)
        self.assertEqual(later,threshold)
        np.testing.assert_array_equal(r[:3],t[:3])
        self.assertNotEqual(r[3],t[3])
        self.assertAlmostEqual(r[0],np.log(b.close.iat[start]/b.close.iat[start-12]))
        known=np.log(b.close/b.close.shift(12)).iloc[start-30*D:start]
        self.assertAlmostEqual(threshold,np.quantile(np.abs(known),.90))

    def test_eligibility(self):
        days=np.array([0,0,0,1,1,2,3,3,3,3])
        candidates=np.array([False,True,True,False,False,True,True,False,True,False])
        np.testing.assert_array_equal(np.flatnonzero(first_each(days,candidates)),[1,5,6])
        self.assertFalse(first_each(days,~(days>=0)).any())

    def test_bad_truth_or_time(self):
        b=pd.DataFrame({'close':np.arange(55)+100,'t':np.arange(55)*STEP})
        start=20
        idx=np.arange(start,55-H)
        z=pd.DataFrame(dict(idx=idx,t=idx*STEP,ref=b.close.values[idx],segment=start*STEP,
                            fit_end=(start-1)*STEP))
        for h in HORIZONS:
            z['y_'+str(h)]=1
            z['close_'+str(h)]=b.close.values[idx+h//5]
        check_fold(b,z,start,len(b))
        for k in ('idx','t','segment','fit_end','y_30','close_30','ref'):
            wrong=z.copy()
            wrong.loc[2,k]+=1
            with self.assertRaises(ValueError):
                check_fold(b,wrong,start,len(b))

    def test_equal_actual_counts_wrong(self):
        z=pd.DataFrame(dict(y_30=[1,1,0,-1],g2_30=[1,-1,1,-1],d1_30=[-1,1,-1,-1],
            simple=[True,True,True,False],response_30=[1,-1,1,-1],
            response_bin30=[3,3,3,1],reverse=[1,-1,0,1],ref=[100]*4,
            close_30=[101,101,100,99]))
        r=compare(z,np.ones((10000,2)),np.array([0,0,1,1]))
        self.assertEqual(r['vs_reversal']['hits'],1)
        self.assertEqual(r['vs_d1']['hits'],1)
        self.assertEqual(r['vs_d1']['other_only_right'],1)
        self.assertEqual(r['vs_d1']['c1_only_right'],1)
        self.assertEqual(r['movement']['net_wins'],1)
        compact=compare(z.astype({'g2_30':'int8'}),np.ones((10000,2)),np.array([0,0,1,1]))
        self.assertEqual(compact,r)
        self.assertEqual(r['simple']['hits'],1)
        self.assertEqual(r['overlap']['n'],3)
        self.assertEqual(r['first_daily']['n'],2)
        self.assertEqual(r['first_daily']['hits'],1)


if __name__=='__main__':
    main()
