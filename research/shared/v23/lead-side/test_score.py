import unittest
from score import CUTS, M, coverage, np, pd, timing


class TestScore(unittest.TestCase):
    def test_five_minute_uncertainty(self):
        tape = np.full((8, 1), 10000)
        delay = np.zeros(8, int)
        r = dict(t=CUTS[0], lag=2, first=5, entry_ms=990, entry=10000)
        self.assertEqual(timing(r, tape, delay), 'uncertain')
        tape[7, 0] = 9980
        self.assertEqual(timing(r, tape, delay), 'early')
        delay[7] = 990
        self.assertEqual(timing(r, tape, delay), 'confirmed')

    def test_wave_limits(self):
        u = pd.DataFrame(dict(t=[0, 60*M], side=[1, -1]))
        w = pd.DataFrame(dict(touch=np.array([4, 5, 29, 30, 65])*M+2*M,
                              side=[1, 1, -1, 1, -1], anchor=[0, 0, 0, 0, 62*M]))
        self.assertEqual(coverage(u, w, 2), dict(waves=5, caught=2, late=1, wrong=1, silent=2))


if __name__ == '__main__':
    unittest.main()
