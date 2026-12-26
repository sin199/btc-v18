import unittest
from depth.health import SideWatch


class OneSide(unittest.TestCase):
    def test_only_after_ten(self):
        watch = SideWatch()
        result = [watch.update(i,(5,9,1,i)) for i in range(11)]
        self.assertEqual(result,[0]*9+[1,1])
        self.assertEqual(watch.update(11,(6,9,1,11)),0)

    def test_flats_and_minimum_changes(self):
        for count,expected in [(0,0),(3,0),(4,2),(9,2)]:
            w = SideWatch()
            for j in range(10):
                result = w.update(j,(min(j,count),1,2,5))
            self.assertEqual(result,expected)

    def test_hole_and_bad_order(self):
        w = SideWatch()
        for i in range(10):
            w.update(i,(1,2,i,4))
        self.assertEqual(w.update(11,(1,2,11,4)),0)
        self.assertEqual(w.update(12,None),0)
        self.assertEqual(w.update(13,(1,2,13,4)),0)
        with self.assertRaises(ValueError):
            w.update(13,(1,2,13,4))


if __name__=='__main__':
    unittest.main()
