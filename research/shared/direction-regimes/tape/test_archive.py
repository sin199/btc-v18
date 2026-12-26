from unittest import TestCase
from tape.archive import HEADER,primary
from tape.independent import group,lower
from tape.source import segments,DAY
import numpy as np


def sample():
    header=(HEADER+'\r\n').encode()
    records=b'\r\n'.join([
        b'10,100.1,0.051,1,1,1000,false',
        b'11,100.2,0.002,2,2,1000,True',
        b'12,99.3,0.0030,3,3,1999,True',
        b'13,99.7,0.001,4,4,3000,false',
        b'14,100.0,0.001,5,5,4000,True',
    ])
    return header,records


class Decode(TestCase):
    def test_midnight_is_split_once(self):
        byday = segments([(DAY-1800)*1000])
        self.assertEqual(byday['1970-01-01'],[(84600,86400,0,0)])
        self.assertEqual(byday['1970-01-02'],[(0,360,0,1800)])

    def test_range_ends_first_id_and_no_fill(self):
        header,records=sample()
        for text in (header+records,records+b'\n'):
            ranges=[(1,4,0,0)]
            a,n,g,d=primary(text,0,ranges)
            b=group(text,0,ranges)
            self.assertEqual((n,g,d),(5,0,0))
            np.testing.assert_array_equal(a,b)
            np.testing.assert_array_equal(a,[[1000,10010,10020,9930,9930,51,5,3],
                                            [0]*8,[3000,9970,9970,9970,9970,1,0,1]])

    def test_bisection(self):
        _,text=sample()
        for term in (b'',b'\n'):
            v=text+term
            for stamp in (-1,1000,1001,1999,2000,3000,4000,4001):
                i=sum(len(x) for x in v.splitlines(keepends=True) if int(x.split(b',')[5])<stamp)
                self.assertEqual(lower(v,0,stamp),i)

    def test_time_inversion(self):
        a,b=sample()
        data=a+b.replace(b',1999,',b',3001,')
        ranges=[(0,5,0,0)]
        x,n,_,d=primary(data,0,ranges)
        self.assertEqual(d,1)
        np.testing.assert_array_equal(x,group(data,0,ranges,False))
