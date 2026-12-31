"""Single-fault tests for the LC03 evidence gate."""

import csv
import shutil
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from gate import validate_evidence


SAMPLE = Path(__file__).parent / "cases" / "LC03"


class EvidenceFaultTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.case = Path(temp.name)
        for name in ("plan.json", "locked.csv", "observed.csv"):
            shutil.copyfile(SAMPLE / name, self.case / name)
        validate_evidence(self.case)

    def reject(self, code, mutate, filename="observed.csv"):
        path = self.case / filename
        with path.open(newline="", encoding="utf-8") as stream:
            rows = list(csv.DictReader(stream))
        fields = list(rows[0])
        mutate(rows)
        with path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        # Same mutated bytes, first through the minimal CSV readability control.
        with path.open(newline="", encoding="utf-8") as stream:
            parsed = list(csv.DictReader(stream, strict=True))
        self.assertTrue(parsed)
        self.assertEqual(rows, parsed)
        with self.assertRaisesRegex(ValueError, rf"\b{code}\b"):
            validate_evidence(self.case)

    def test_lookahead(self):
        def future(rows):
            rows[0]["feature_end"] = str(int(rows[0]["decision"]) + 1)
        self.reject("LOOKAHEAD", future, "locked.csv")

    def test_embargo(self):
        self.reject("EMBARGO", lambda r: r[0].update(train_last=r[0]["train_cut"]), "locked.csv")

    def test_duplicate(self):
        self.reject("DUPLICATE", lambda r: r.insert(1, r[0]), "locked.csv")

    def test_missing(self):
        self.reject("MISSING", lambda r: r.pop(0))

    def test_delay(self):
        def wrong_delay(rows):
            next(row for row in rows if row["arm"] == "A")["delay"] = "3"
        self.reject("DELAY", wrong_delay)

    def test_hit(self):
        self.reject("HIT", lambda r: r[0].update(hit=str(1 - int(r[0]["hit"]))))

    def test_cost(self):
        self.reject("COST", lambda r: r[0].update(net14=str(Decimal(r[0]["net14"]) + 14)))

    def test_unknown(self):
        self.reject("UNKNOWN", lambda r: r[0].update(t=str(int(r[0]["t"]) + 1)))

    def test_nonfinite(self):
        self.reject("NONFINITE", lambda r: r[0].update(net30="NaN"))


if __name__ == "__main__":
    unittest.main()
