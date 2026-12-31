"""Boundary probes and regressions from the independent review."""
import copy
import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import gate
import run


class Boundaries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case = gate.CASES / "LC03"
        cls.plan = gate.read_json(cls.case / "plan.json")
        cls.lock = next(gate.rows(cls.case / "locked.csv", gate.LOCK))
        cls.obs = [r for r in gate.rows(cls.case / "observed.csv", gate.OBS)
                   if r["t"] == cls.lock["t"]]

    def sample(self):
        plan = dict(self.plan, expected_n=1)
        start, end, _ = gate.check_plan(plan)
        return gate.check_locks(plan, [self.lock], start, end)

    def test_off_grid_clone(self):
        clone = self.lock.copy()
        for k in ("t", "decision", "baseline_decision", "feature_end", "baseline_feature_end"):
            clone[k] = str(int(clone[k]) + 1)
        with self.assertRaisesRegex(ValueError, "GRID"):
            gate.check_locks(dict(self.plan, expected_n=2), [self.lock, clone],
                             *gate.check_plan(self.plan)[:2])

    def test_review_cannot_redefine_denominator(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / "LC03"
            shutil.copytree(self.case, case)
            p = case / "plan.json"
            p.write_text(json.dumps(dict(self.plan, start="2024-01")), encoding="utf8")
            info = gate.read_json(case / "review.json")
            info["sha256"]["plan.json"] = hashlib.sha256(p.read_bytes()).hexdigest()
            (case / "review.json").write_text(json.dumps(info), encoding="utf8")
            self.assertFalse(gate.validate_evidence(case)["diagnostics"]["frequency_20"])
            with self.assertRaisesRegex(ValueError, "ANCHOR"):
                gate.validate_archive(case)

    def test_observation_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / "LC03"
            shutil.copytree(self.case, case)
            with (case / "observed.csv").open("a", encoding="utf8") as stream:
                stream.write("\n")
            with self.assertRaisesRegex(ValueError, "DIGEST"):
                gate.validate_archive(case)

    def test_both_arms_embargo_side_and_clock(self):
        plan = dict(self.plan, expected_n=1)
        start, end, _ = gate.check_plan(plan)
        for arm in gate.ARMS.values():
            for field, value, reason in (
                ("train_last", int(self.lock["train_cut"]) - gate.EMBARGO, "EMBARGO"),
                ("side", 0, "SIDE"),
                ("feature_end", int(self.lock[arm + "decision"]) + 1, "LOOKAHEAD"),
                ("decision", int(self.lock[arm + "decision"]) + 1, "CLOCK"),
            ):
                lock = dict(self.lock, **{arm + field: str(value)})
                with self.assertRaisesRegex(ValueError, reason):
                    gate.check_locks(plan, [lock], start, end)

    def test_receipt_and_exit_windows(self):
        for i, row in enumerate(self.obs):
            due = int(self.lock[gate.ARMS[row["arm"]] + "decision"]) + int(row["delay"]) * gate.MINUTE
            for field, clock in (("entry_at", due), ("exit_at", due + 30 * gate.MINUTE)):
                for offset in (-1, 0, 9999, 10000):
                    sample = copy.deepcopy(self.obs)
                    sample[i][field] = str(clock + offset)
                    if offset in (0, 9999):
                        gate.summarize(self.sample(), sample)
                    else:
                        with self.assertRaisesRegex(ValueError, "QUOTE_CLOCK"):
                            gate.summarize(self.sample(), sample)

    def test_flat_is_incorrect_empty_side_is_unscored(self):
        sample = copy.deepcopy(self.obs)
        for r in sample:
            r.update(exit=r["entry"], funding="0", hit="0", net14="-14", net30="-30")
        stats = gate.summarize(self.sample(), sample)
        gate.compare(stats, gate.recount([self.lock], sample), "TIES")
        self.assertEqual(stats["A/2/all"], dict(n=1, hits=0, net14=-14, net30=-30))
        self.assertIsNone(stats["A/2/short"]["net14"])

    def test_reference_disagreement(self):
        expected = gate.read_json(self.case / "expected.json")
        expected["B/5/short"]["hits"] -= 1
        with patch.object(gate, "recount", return_value=expected):
            with self.assertRaisesRegex(ValueError, "INDEPENDENT"):
                gate.validate_evidence(self.case)

    def test_targets_are_separate(self):
        stats = {f"{a}/{d}/all": dict(n=20, hits=14 if a == "A" else 13, net30=-2)
                 for a in gate.ARMS for d in gate.DELAYS}
        t = gate.targets(stats, 1)
        self.assertTrue(t["direction_70"] and t["frequency_20"] and t["beats_both_delays"])
        self.assertFalse(t["positive_after_30bp"])
        stats["A/5/all"]["hits"] = 13
        t = gate.targets(stats, 2)
        self.assertFalse(t["direction_70"] or t["frequency_20"] or t["beats_both_delays"])


class ArchiveHistory(unittest.TestCase):
    def test_can_add_but_not_rewrite_or_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "nested" / "cases" / "old" / "review.json"
            path.parent.mkdir(parents=True)
            cwd = root / "nested"

            def git(*args):
                return run.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                               "-c", "commit.gpgSign=false", *args, cwd=root)

            def save():
                git("add", "-A")
                git("commit", "-qm", "fixture")
                return git("rev-parse", "HEAD")

            git("init", "-q")
            path.write_text("old")
            base = save()
            new = cwd / "cases" / "new"
            new.mkdir()
            (new / "review.json").write_text("new")
            save()
            run.check_base(base, cwd)
            path.write_text("changed")
            save()
            with self.assertRaisesRegex(ValueError, "FROZEN"):
                run.check_base(base, cwd)
            path.unlink()
            save()
            with self.assertRaisesRegex(ValueError, "FROZEN"):
                run.check_base(base, cwd)


if __name__ == "__main__":
    unittest.main()
