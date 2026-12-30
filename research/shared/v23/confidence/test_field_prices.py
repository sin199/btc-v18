"""No market calls. Check post-issue denominators, ID ordering and exact ties."""
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from copy import deepcopy
from field_prices import stats, prove, paired, confirmed


def example():
    row=dict(t=1000000,issued=1008300,trade=20000,quoted=1008000,price=100)
    pair=dict(t=1009000,trade_id=20001,previous_trade_id=20000,previous_t=1008000,
              price=101,received=1200000)
    obj=dict(t=row['t'],issued=row['issued'],received=1100000,
             start=[20000,1008000,100],next=[20001,1009000,101],post=pair)
    return row,obj


class CheckPrices(unittest.TestCase):
    def test_original_and_next(self):
        row,obj=example()
        self.assertIs(prove(row,obj),obj)
        for key,v in [('price',99),('quoted',1008001),('issued',1008299)]:
            with self.assertRaises(ValueError):
                prove({**row,key:v},obj)
        for k,v in [('t',1008299),('trade_id',20000),('previous_t',1008300),
                    ('previous_trade_id',19999),('price',99)]:
            bad=deepcopy(obj)
            bad['post'][k]=v
            with self.assertRaises(ValueError):
                prove(row,bad)
        obj['post']=None
        self.assertIsNone(prove(row,obj)['post'])

    def test_millisecond_tie(self):
        row,obj=example()
        row['issued']=obj['issued']=1008000
        obj['post'].update(t=1008000,previous_t=1007999,trade_id=19999,previous_trade_id=19998)
        self.assertEqual(prove(row,obj)['post']['trade_id'],19999)
        obj['post'].update(trade_id=20001,previous_trade_id=20000)
        with self.assertRaises(ValueError):
            prove(row,obj)

    def test_fixed_pairs(self):
        items,marks=[],{}
        for i,(s,exit_px,after,group,truth) in enumerate([
                (1,101,101,'select',1),(-1,99,98,'select',-1),(1,99,98,'select',-1),
                (1,99,None,'select',-1),(1,101,99,'weak',1),(1,100,99,'weak',0),
                (0,100,100,'quiet',0),(1,None,100,'select',None)]):
            items.append(dict(t=i,price=100,calls=[dict(h=30,g2=s,group=group,truth=truth,end_price=exit_px)]))
            marks[i]=dict(post=None if not after else dict(price=after))
        selected=paired(items,marks,30,'select')
        self.assertEqual([selected[k] for k in ('n','missing','hits','after_hits','spoiled','corrected')],
                         [3,1,2,1,2,1])
        full=paired(items,marks,30,'g2')
        self.assertEqual(full['n'],5)
        self.assertEqual(full['hits'],3)
        self.assertEqual(full['after_hits'],3)
        self.assertEqual(full['issued']['wins'],3)
        self.assertEqual(full['after']['wins'],3)
        self.assertEqual(stats([0,3,5,2])['median'],2.5)

    def test_cache(self):
        with TemporaryDirectory() as tmp:
            d=Path(tmp)
            def fetch():
                raise AssertionError('unexpected fetch')
            with self.assertRaises(ValueError):
                confirmed(d,'missing',fetch,True)
            self.assertEqual(confirmed(d,'example.json',lambda:dict(a=2),False),{'a':2})
            self.assertEqual(confirmed(d,'example.json',fetch,True),{'a':2})


if __name__=='__main__':
    unittest.main()
