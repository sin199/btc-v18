"""Exercise the full local write -> receipt -> settlement lifecycle without network."""
from contextlib import ExitStack, redirect_stdout
import csv
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import audit
import ledger
import parsing
import runner
import test_parsing as wire
import test_signals as fake


T = ledger.FIRST
M = ledger.M


class Study(unittest.TestCase):
    def setUp(self):
        self.ctx = ExitStack()
        self.addCleanup(self.ctx.close)
        self.ctx.enter_context(redirect_stdout(io.StringIO()))
        self.root = Path(self.ctx.enter_context(TemporaryDirectory()))
        self.state = self.root / ".git" / "v2210"
        self.time = T - 235_000
        self.requests = []
        self.patch(runner, "ROOT", self.root)
        self.patch(ledger, "ROOT", self.root)
        self.patch(runner, "now", lambda: self.time)
        self.patch(runner.time, "sleep", lambda _: None)
        self.patch(runner, "request", self.request)
        self.patch(runner, "events", self.events)
        self.patch(runner, "remote", lambda: runner.git("rev-parse", "HEAD"))
        self.patch(wire, "T", T)
        self.patch(fake, "T", T)
        for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
            self.assertNotIn(k, runner.os.environ)
        runner.git("init", "-b", ledger.BRANCH)
        runner.git("config", "user.name", "Fixture")
        runner.git("config", "user.email", "fixture@example.invalid")
        runner.git("config", "core.hooksPath", "/dev/null")
        runner.git("config", "commit.gpgsign", "false")
        self.state.mkdir()
        for k, v in ledger.files(self.time).items():
            (self.root / k).write_text(v)
        runner.git("add", "--", *ledger.REPORTS)
        runner.git("commit", "-m", "fixture")

    def patch(self, obj, name, value):
        self.ctx.enter_context(patch.object(obj, name, value))

    def request(self, url):
        self.requests.append(url)
        kind = next(k for k in (*parsing.PATHS, "bars", "close") if parsing.url(T, k) == url)
        if kind == "book":
            data = [wire.book(self.time, "3" if self.time < T-90_000 else "2")]
        elif kind == "bars":
            data = list(fake.candles(0, -20).values())
        elif kind == "close":
            data = wire.candles(True)
        else:
            data = []
        return wire.response(kind, data, self.time) | {"retry": ""}

    def events(self):
        before = runner.git("rev-parse", "HEAD^")
        after = runner.git("rev-parse", "HEAD")
        return {after: dict(before=before, after=after, activity_type="push", ref=ledger.REF,
                            timestamp=ledger.stamp(T+21_000), id=999)}

    def tick(self, at):
        self.time = T+at
        runner.tick(self.state)
        return ledger.row(T, self.time)

    def start(self):
        self.tick(-235_000)
        # The late call reopens the disk cache. No process memory is needed.
        self.tick(-70_000)
        self.assertEqual(self.tick(20_000)["state"], "UNVERIFIED")

    def test_round_trip(self):
        self.start()
        root = ledger.folder(T)
        self.tick(120_000)
        self.assertTrue((self.state / str(T) / "receipt.json").exists())
        self.assertFalse((root / "close.json.gz").exists())
        self.patch(runner, "events", lambda: self.fail("receipt already cached"))
        self.assertEqual(self.tick(36*M)["state"], "SCORED")
        self.assertEqual(len(self.requests), 10)
        self.tick(48*M)
        self.assertEqual(len(self.requests), 10)
        self.assertEqual(runner.git("rev-list", "--count", "HEAD"), "3")
        model = ledger.read(Path(__file__).with_name("model.json"))
        raw = ledger.read(root / "input.json.gz")
        prediction = audit.estimate(T, raw, model)
        with (self.root / "ledger.csv").open() as f:
            row = next(csv.DictReader(f))
        audit.verify_prediction(prediction, ledger.read(root/"forecast.json"), row)
        self.assertEqual((row["entry"], row["exit"]), ("100", "101"))
        for name, body in ledger.files(T+36*M).items():
            self.assertEqual((self.root / name).read_bytes(), body.encode())

    def test_no_early_no_forecast(self):
        self.tick(-70_000)
        self.tick(20_000)
        self.assertEqual(self.tick(36*M)["state"], "MISSING")
        self.assertFalse((ledger.folder(T)/"forecast.json").exists())
        self.assertEqual(len(self.requests), 4)

    def test_late_event_is_never_scored(self):
        self.start()
        table = self.events()
        next(iter(table.values()))["timestamp"] = ledger.stamp(T+5*M)
        self.patch(runner, "events", lambda: table)
        self.assertEqual(self.tick(36*M)["state"], "LATE")
        self.assertEqual(len(self.requests), 9)

    def test_price_recovery(self):
        self.start()
        self.patch(runner, "request", lambda url: self.request(url) | {"status":503})
        self.assertEqual(self.tick(36*M)["state"], "NO_PRICE")
        self.patch(runner, "request", self.request)
        self.assertEqual(self.tick(48*M)["state"], "SCORED")
        self.assertEqual(len(ledger.read(ledger.folder(T) / "close.json.gz")), 2)

    def test_cannot_recreate_trades_after_interrupt(self):
        self.assertEqual(self.tick(36*M)["state"], "MISSING")
        self.assertFalse(self.requests)
        self.assertFalse(ledger.folder(T).exists())

    def test_github_outage_and_recovery(self):
        self.start()
        def outage():
            raise OSError("temporary activity outage")
        self.patch(runner, "events", outage)
        self.assertEqual(self.tick(36*M)["state"], "UNVERIFIED")
        self.assertEqual(len(self.requests), 9)
        sha = runner.git("rev-parse", "HEAD^")
        base = runner.git("rev-parse", "HEAD^^")
        self.patch(runner, "events", lambda: {sha:dict(id=7, before=base, after=sha,
            ref=ledger.REF, activity_type="push", timestamp=ledger.stamp(T+21_000))})
        self.assertEqual(self.tick(48*M)["state"], "SCORED")
        self.assertEqual(len(self.requests), 10)

    def test_expired_price_does_not_trigger_fetch(self):
        self.start()
        self.tick(120_000)
        r = self.tick(ledger.GRACE+1000)
        self.assertEqual(r["state"], "NO_PRICE")
        self.assertEqual(len(self.requests), 9)
        self.assertEqual(ledger.read(ledger.folder(T)/"close.json.gz"), [])

    def test_grace_before_final(self):
        self.start()
        self.assertFalse(runner.json.loads(ledger.files(ledger.END)["asof.json"])["final"])
        self.assertTrue(runner.json.loads(ledger.files(ledger.STOP)["asof.json"])["final"])

    def test_scheduling(self):
        self.assertEqual(runner.next_tick(T-240_000), T-235_000)
        self.assertEqual(runner.next_tick(T-220_000), T-70_000)
        self.assertEqual(runner.next_tick(T-60_000), T+20_000)
        self.assertEqual(runner.next_tick(T+48*M), T+ledger.H-235_000)
        self.assertEqual(runner.next_tick(ledger.END-1), ledger.END+20_000)
        self.assertEqual(runner.next_tick(ledger.STOP-1), ledger.STOP+20_000)
        with self.assertRaises(ValueError):
            ledger.folder(ledger.END)

    def test_denial_and_divergence_stop(self):
        for status in (401, 403, 451):
            with self.assertRaises(PermissionError):
                runner.check_access({"status":status})
        self.patch(runner, "remote", lambda: "0"*40)
        with self.assertRaises(RuntimeError):
            self.tick(-235_000)
        self.assertFalse(self.requests)
