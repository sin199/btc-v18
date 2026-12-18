import tempfile
import unittest
from pathlib import Path

from model import F, STEP, decide, state, update
from observe import digest, once, timely


class TestForecast(unittest.TestCase):
    def test_run_and_reset(self):
        row = (100, 102, 98, 101, 10)
        window = [row]*76
        prev = state()
        for j, v in enumerate([20, 10, 20, 20]):
            window = window[1:] + [(*row[:4], v)]
            result = decide(F+STEP*j, window, prev)
            self.assertEqual(result["V"]["level"], [2, 1, 3, 5][j])
            self.assertFalse(result["R"]["fire"])
            prev = update(prev, result)
        self.assertTrue(result["V"]["fire"])
        self.assertEqual(result["V"]["dense"], 5)
        self.assertEqual(result["M"], 0)
        self.assertEqual(result["L"], 1)
        self.assertEqual(prev["V"]["level"], 0)
        self.assertEqual(decide(F+STEP*4, window, prev)["V"]["reason"], "block")

    def test_boundary_and_gap(self):
        prev = state()
        edge = (F//(48*STEP)+1)*48*STEP
        prev["V"].update(level=4, last=edge-STEP)
        rows = [(100, 102, 98, 101, i) for i in range(1, 77)]
        self.assertEqual(decide(edge, rows, prev)["V"]["reason"], "cooldown")
        self.assertEqual(decide(edge+5*STEP, rows, prev)["V"]["level"], 0)
        prev["V"]["last"] = 0
        self.assertEqual(decide(edge, rows, prev)["V"]["level"], 2)
        rows[-2] = None
        self.assertEqual(decide(edge, rows, prev)["V"]["reason"], "gap")

    def test_exact_tie_and_flat(self):
        rows = [(101, 101, 101, 101, 1)]*76
        x = decide(F, rows, state())
        self.assertEqual((x["L"], x["M"], x["V"]["rank"], x["R"]["rank"]), (0, 0, 0, 0))

    def test_cutoff_and_no_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            p = folder / f"{F}.json"
            pred = dict(t=F)
            once(p, dict(recorded_ms=F+STEP, prediction=pred))
            with self.assertRaises(FileExistsError):
                once(p, dict(duplicate=True))
            proof = folder / f"{F}.proof.json"
            once(proof, dict(sha256=digest(p.read_bytes()), completed_ms=F+STEP+10))
            self.assertIsNone(timely(folder, F))
            once(folder/f"{F}.ack.json", dict(proof_sha=digest(proof.read_bytes()),
                                               proof_synced_ms=F+STEP+60_001))
            self.assertIsNone(timely(folder, F))


if __name__ == "__main__":
    unittest.main()

