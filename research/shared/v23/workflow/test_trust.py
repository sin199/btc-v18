"""Synthetic Git regressions for the AT01 trust root; no real case changes."""
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import gate
import trust


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(obj, sort_keys=True) + "\n").encode())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TrustTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.work = self.root / trust.PREFIX
        self.case_root = self.root / trust.CASES
        self.markers = self.root / trust.REGISTRY
        self.staging = self.root / trust.STAGING
        self.git("init", "-q")
        self.git("config", "user.name", "AT01 Test")
        self.git("config", "user.email", "at01@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.autocrlf", "false")
        # Real historical anchor is used read-only; only synthetic registration
        # data are changed in these temporary repositories.
        shutil.copytree(gate.CASES / "LC03", self.case_root / "LC03")
        (self.root / "origin.csv").write_bytes(b"synthetic public source\n")
        self.anchor = self.commit("bootstrap")
        self.repo = trust.Git(self.root)
        self.bootstrap = trust.case_trees(self.repo, self.anchor)
        self.origin = {"commit": self.anchor, "path": "origin.csv",
                       "blob": self.git("rev-parse", self.anchor + ":origin.csv")}
        self.markers.mkdir()
        self.mark("LC03", self.bootstrap["LC03"])
        self.initial = self.commit("initial ledger")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root,
                                       stderr=subprocess.STDOUT, text=True).strip()

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message, "--allow-empty")
        return self.git("rev-parse", "HEAD")

    def mark(self, name, oid):
        (self.markers / f"{name}.{oid}.anchor").write_bytes(b"")

    def verify(self, base=None):
        return trust.verify_history(self.repo, self.git("rev-parse", "HEAD"),
                                    base=base, anchor=self.anchor,
                                    bootstrap=self.bootstrap)

    def sample(self, name, *, reuse=None, origin=None, index=0,
               premature=False, mutate_lock=False):
        """Prepare staged synthetic case, commit the four evidence stages."""
        stage = self.staging / name
        stage.mkdir(parents=True)
        original = gate.CASES / "LC03"
        plan = gate.read_json(original / "plan.json")
        plan.update(id=name, expected_n=1, question="Synthetic regression only")
        write_json(stage / "plan.json", plan)
        s = {"case_id": name, "evidence": "historical_replay",
             "sources": [origin or self.origin],
             "reuse": reuse or {"kind": "new", "cases": []}}
        write_json(stage / "source.json", s)
        lock = list(gate.rows(original / "locked.csv", gate.LOCK))[index]
        obs = [r for r in gate.rows(original / "observed.csv", gate.OBS) if r["t"] == lock["t"]]
        if premature:
            (stage / "observed.csv").write_text("premature", encoding="utf-8")
        refs = {"plan": self.commit("plan " + name)}
        if premature:
            (stage / "observed.csv").unlink()
        def csv_file(path, fields, rows):
            with path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)
        csv_file(stage / "locked.csv", gate.LOCK, [lock])
        refs["predictions"] = self.commit("predictions " + name)
        csv_file(stage / "observed.csv", gate.OBS, obs)
        if mutate_lock:
            # Whitespace-only mutation retains meaning but changes locked bytes.
            (stage / "locked.csv").write_bytes((stage / "locked.csv").read_bytes() + b"\n")
        refs["outcomes"] = self.commit("outcomes " + name)
        write_json(stage / "expected.json", gate.validate_evidence(stage)["metrics"])
        hashes = {f: digest(stage / f) for f in trust.PAYLOADS}
        report = {"case_id": name, "sha256": hashes,
                  "source_sha256": digest(stage / "source.json"), "notes": "synthetic test"}
        write_json(stage / "review-report.json", report)
        refs["review"] = self.commit("review " + name)
        case = self.case_root / name
        case.mkdir()
        for f in trust.PAYLOADS:
            shutil.copyfile(stage / f, case / f)
        review = {**refs, "sha256": hashes, "provenance": {
            "schema": 1, "source_sha256": digest(stage / "source.json"),
            "review_report_sha256": digest(stage / "review-report.json")}}
        write_json(case / "review.json", review)
        return case, review

    def register(self, case):
        self.git("add", "-A")
        tree = self.git("write-tree")
        oid = self.git("rev-parse", tree + ":" + trust.CASES + "/" + case.name)
        [p.unlink() for p in self.markers.glob(case.name + ".*.anchor")]
        self.mark(case.name, oid)
        return self.commit("register " + case.name)

    def test_bootstrap_and_valid_registration(self):
        self.assertEqual(self.verify(), self.bootstrap)
        case, _ = self.sample("S1")
        self.register(case)
        self.assertIn("S1", self.verify())

    def test_rebased_after_bad_push_and_exact_restoration(self):
        case, review = self.sample("S1")
        good = self.register(case)
        accepted = self.verify()
        exact = {p.name: p.read_bytes() for p in case.iterdir()}
        plan = gate.read_json(case / "plan.json")
        plan["start"] = "2024-01"
        write_json(case / "plan.json", plan)
        review["sha256"]["plan.json"] = digest(case / "plan.json")
        write_json(case / "review.json", review)
        bad = self.register(case)
        with self.assertRaisesRegex(trust.Rejected, "FROZEN"):
            self.verify(base=good)
        nxt = self.commit("unrelated follow-up")
        with self.assertRaisesRegex(trust.Rejected, "FROZEN"):
            self.verify(base=bad)
        for f, content in exact.items():
            (case / f).write_bytes(content)
        self.register(case)
        self.assertEqual(self.verify(base=nxt), accepted)

    def test_ledger_removal_and_case_deletion_fail(self):
        case, _ = self.sample("S1")
        self.register(case)
        shutil.rmtree(case)
        [p.unlink() for p in self.markers.glob("S1.*.anchor")]
        self.commit("delete case and marker")
        with self.assertRaisesRegex(trust.Rejected, "FROZEN"):
            self.verify()

    def test_ledger_replacement_even_without_case_change_fails(self):
        case, _ = self.sample("S1")
        self.register(case)
        [p.unlink() for p in self.markers.glob("S1.*.anchor")]
        self.mark("S1", "1" * 40)
        self.commit("replace registry marker")
        with self.assertRaisesRegex(trust.Rejected, "FROZEN"):
            self.verify()

    def test_case_mode_change_fails(self):
        case, _ = self.sample("S1")
        self.register(case)
        self.git("update-index", "--chmod=+x", str(case / "plan.json"))
        self.git("commit", "-qm", "mode drift")
        with self.assertRaisesRegex(trust.Rejected, "FROZEN"):
            self.verify()

    def test_invalid_first_registration_is_not_trusted(self):
        case, review = self.sample("S1")
        correct = (case / "review.json").read_bytes()
        review["plan"] = "1" * 40
        write_json(case / "review.json", review)
        bad = self.register(case)
        with self.assertRaisesRegex(trust.Rejected, "NOT_VERIFIED SOURCE"):
            self.verify()
        (case / "review.json").write_bytes(correct)
        self.register(case)
        self.assertIn("S1", self.verify(base=bad))

    def test_wrong_stage_order(self):
        case, review = self.sample("S1")
        review["plan"], review["predictions"] = review["predictions"], review["plan"]
        write_json(case / "review.json", review)
        self.register(case)
        with self.assertRaisesRegex(trust.Rejected, "SOURCE_ORDER"):
            self.verify()

    def test_existing_but_unrelated_source_commit(self):
        case, review = self.sample("S1")
        other = self.git("commit-tree", self.git("rev-parse", "HEAD^{tree}"), "-m", "orphan")
        review["review"] = other
        write_json(case / "review.json", review)
        self.register(case)
        with self.assertRaisesRegex(trust.Rejected, "SOURCE_ORDER"):
            self.verify()

    def test_premature_stage(self):
        case, _ = self.sample("S1", premature=True)
        self.register(case)
        with self.assertRaisesRegex(trust.Rejected, "STAGE"):
            self.verify()

    def test_rewritten_stage_payload(self):
        case, _ = self.sample("S1", mutate_lock=True)
        self.register(case)
        with self.assertRaisesRegex(trust.Rejected, "SOURCE_DIGEST|STAGE"):
            self.verify()

    def test_wrong_origin_blob(self):
        case, _ = self.sample("S1", origin={**self.origin, "blob": "2" * 40})
        self.register(case)
        with self.assertRaisesRegex(trust.Rejected, "SOURCE_DIGEST"):
            self.verify()

    def test_wrong_origin_path(self):
        case, _ = self.sample("S1", origin={**self.origin, "path": "missing.csv"})
        self.register(case)
        with self.assertRaisesRegex(trust.Rejected, "SOURCE_DIGEST"):
            self.verify()

    def test_review_report_binding(self):
        case, review = self.sample("S1")
        review["provenance"]["review_report_sha256"] = "0" * 64
        write_json(case / "review.json", review)
        self.register(case)
        with self.assertRaisesRegex(trust.Rejected, "SOURCE_DIGEST"):
            self.verify()

    def test_duplicate_cohort_requires_reuse(self):
        first, _ = self.sample("S1")
        self.register(first)
        second, _ = self.sample("S2")
        self.register(second)
        with self.assertRaisesRegex(trust.Rejected, "REUSE"):
            self.verify()

    def test_explicit_replay(self):
        first, _ = self.sample("S1")
        self.register(first)
        second, _ = self.sample("S2", reuse={"kind": "replay", "cases": ["S1"]})
        self.register(second)
        self.assertEqual(set(self.verify()), {"LC03", "S1", "S2"})

    def test_retained_staging(self):
        case, _ = self.sample("S1")
        self.register(case)
        (self.staging / "S1" / "source.json").unlink()
        self.commit("remove staged source")
        with self.assertRaisesRegex(trust.Rejected, "STAGING"):
            self.verify()

    def test_missing_historical_blob_never_reanchors(self):
        case, review = self.sample("S1")
        good = self.register(case)
        old_blob = self.git("rev-parse", good + ":" + trust.CASES + "/S1/review.json")
        review["provenance"]["review_report_sha256"] = "0" * 64
        write_json(case / "review.json", review)
        bad = self.register(case)
        # Simulate a sparse checkout or object loss. A previously accepted
        # historical payload cannot be read; the checker must fail closed.
        obj = self.root / ".git" / "objects" / old_blob[:2] / old_blob[2:]
        self.assertTrue(obj.is_file())
        # Git makes loose objects read-only. Windows disallows unlink until
        # the disposable fixture object has its write bit restored.
        obj.chmod(0o600)
        obj.unlink()
        self.commit("later push")
        with self.assertRaisesRegex(trust.NotVerified, "NOT_VERIFIED"):
            self.verify(base=bad)

    def test_missing_provenance_not_legacy_exemption(self):
        case, review = self.sample("S1")
        review.pop("provenance")
        write_json(case / "review.json", review)
        self.register(case)
        with self.assertRaisesRegex(trust.Rejected, "provenance schema"):
            self.verify()

    def test_registry_duplicate_id(self):
        case, _ = self.sample("S1")
        self.register(case)
        self.mark("S1", "2" * 40)
        self.commit("duplicate marker")
        with self.assertRaisesRegex(trust.Rejected, "REGISTRY"):
            self.verify()

    def test_shallow_history_fails_closed(self):
        self.git("config", "uploadpack.allowFilter", "true")
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.check_call(["git", "clone", "-q", "--depth", "1",
                                   self.root.as_uri(), tmp])
            with self.assertRaisesRegex((trust.Rejected, trust.NotVerified), "NOT_VERIFIED"):
                trust.verify_history(trust.Git(tmp), self.initial, anchor=self.anchor,
                                     bootstrap=self.bootstrap)

    def test_missing_side_parent_history_fails_closed(self):
        branch = self.git("branch", "--show-current")
        self.git("checkout", "-qb", "candidate")
        case, review = self.sample("S1")
        self.register(case)
        self.git("checkout", "-q", branch)
        self.commit("concurrent target")
        self.git("merge", "-q", "--no-ff", "candidate", "-m", "PR candidate")
        self.assertIn("S1", self.verify())
        # Simulate loss of a reachable side-branch commit, not a fake SHA.
        # The complete ancestry scan must fail rather than treat the prior
        # valid registration as an unreachable claim and silently skip it.
        oid = review["predictions"]
        obj = self.root / ".git" / "objects" / oid[:2] / oid[2:]
        self.assertTrue(obj.is_file())
        # Git makes loose objects read-only. Windows disallows unlink until
        # the disposable fixture object has its write bit restored.
        obj.chmod(0o600)
        obj.unlink()
        with self.assertRaisesRegex(trust.NotVerified, "NOT_VERIFIED"):
            self.verify()

    def test_first_parent_not_merely_ancestor(self):
        self.git("checkout", "-q", "--orphan", "unrelated")
        self.git("rm", "-rf", ".")
        self.commit("unrelated root")
        self.git("merge", "-q", "--allow-unrelated-histories", "--no-ff", self.initial,
                 "-m", "merge anchor as second parent")
        with self.assertRaisesRegex(trust.Rejected, "first-parent"):
            self.verify()

    def test_merge_candidate_preserves_target_anchors(self):
        branch = self.git("branch", "--show-current")
        self.git("checkout", "-qb", "candidate")
        case, _ = self.sample("S1")
        self.register(case)
        self.git("checkout", "-q", branch)
        base = self.commit("concurrent unrelated target change")
        self.git("merge", "-q", "--no-ff", "candidate", "-m", "PR candidate")
        self.assertIn("S1", self.verify(base=base))


if __name__ == "__main__":
    unittest.main()
