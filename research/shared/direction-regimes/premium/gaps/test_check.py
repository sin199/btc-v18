import unittest
import pandas as pd
from .check import flags, grade


class Bounds(unittest.TestCase):
    def test_unknown_and_flat(self):
        f=pd.DataFrame({'entry':[0,1,2,2,3],'end':[2,0,3,2,1]})
        self.assertEqual(grade(f).tolist(),[0,0,1,0,-1])

    def test_whole_interval(self):
        a=pd.DataFrame(dict(t=[0,1,2,3],right=[True,False,False,True],
                            error=[3,2,0,0],alt=[True,True,False,True]))
        for k in ['feature','watched','missing','month_missing','price_changed','changed','changed_first']:
            a[k]=False
        z=flags(a)
        self.assertEqual([z[x] for x in ['suspect','n','right','worst','best','month_right']],[2,4,2,1,3,3])
        self.assertEqual((z['worst_fraction'],z['best_fraction']),(.25,.75))
        a['error']=0
        self.assertEqual(flags(a)['best'],flags(a)['worst'])
        a['t']=0
        with self.assertRaises(ValueError):
            flags(a)
