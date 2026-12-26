import unittest
import numpy as np
from depth.parse import signals, EPOCH, K
from depth.audit_book import calculate


class Book(unittest.TestCase):
    def setUp(self):
        book = np.ones((150,5))
        book[:,0] = EPOCH+np.arange(len(book))*K
        self.t = np.array([EPOCH+100*K])
        self.flow = np.array([.5])
        book[86:96,1:] = np.array([3.,1.,6.,2.])
        self.book = book

    def test_exclusive_cut(self):
        a,x = signals(self.book,self.t,self.flow)
        np.testing.assert_allclose(x,[[.5,.5,.5,.5,np.log(4.),np.log(2.),-np.log(2.),.5*np.log(2.)]])
        self.book[96:,:] = np.nan
        self.book[:36,:] = np.nan
        b,y = calculate(self.t,self.book,self.flow)
        self.assertEqual(a.tolist(),b.tolist())
        np.testing.assert_allclose(x,y)
        self.assertEqual(b[0],'ready')

    def test_missing_snapshot_thresholds(self):
        for where,expected in (([94,95],'stale'),([89,91,95],'thin5'),(range(36,47),'thin25'),
                               ([86,88]+list(range(46,56)),'ready')):
            copy = self.book.copy()
            copy[where,:] = np.nan
            reason,x = signals(copy,self.t,self.flow)
            self.assertEqual(reason[0],expected)
            why,y = calculate(self.t,copy,self.flow)
            self.assertEqual(why[0],expected)
            np.testing.assert_allclose(x,y,equal_nan=True)


if __name__=='__main__':
    unittest.main()
