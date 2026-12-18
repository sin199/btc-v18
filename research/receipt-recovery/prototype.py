"""RR-01 isolated experiment. Local Linux storage and cooperating writers only."""
import fcntl
import os
from pathlib import Path
import sys
import tempfile

LAB = Path(__file__).resolve().parents[1] / "lab"
sys.path.insert(0, str(LAB))

from core import ARCHIVE_END, F, canonical, need, read
from data import load
from registry import failure, open_registration
from runner import GRACE, Feed, Model, row


def check_time(t, at, minimum):
    need(minimum <= at <= t + F + GRACE, "outside current seal window")


def publish(dest, receipt, before_link):
    """Flush the complete payload, then publish only if the name is still unused."""
    with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=".rr-01-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(canonical(receipt))
            stream.flush()
            os.fsync(stream.fileno())
            before_link()
            os.link(temporary, dest)
        finally:
            temporary.unlink()
    directory = os.open(dest.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def record(root, dataset, clock):
    root = Path(root)
    registration = open_registration(root)
    spec = registration["spec"]
    need(spec["mode"] == "prospective", "only prospective registration")
    requested = clock()
    t = requested // F * F - F
    need(spec["start"] <= t < spec["end"], "outside registered cohort")
    check_time(t, requested, t + F)

    sealed = root / "sealed"
    with (root / ".rr-01.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        at = clock()
        check_time(t, at, requested)
        sealed.mkdir(exist_ok=True)
        pending = []
        for venue in spec["venues"]:
            dest = sealed / f"{venue}-{t}.json"
            if not dest.exists():
                pending.append((venue, dest))
                continue
            receipt = read(dest)
            need(receipt["registration_id"] == registration["registration_id"] and
                 receipt["venue"] == venue and receipt["t"] == t and
                 t + F <= receipt["asof_ms"] <= receipt["recorded_ms"] <= at,
                 "inconsistent existing receipt")
        if not pending:
            return 0

        manifest, rows, _ = load(dataset)
        need("fixture" not in manifest["kinds"], "fixture forbidden")
        need(all(x["available_ms"] <= at for x in rows if x["kind"] == "observed"), "future receipt")
        need(all(x["kind"] == "observed" or x["t"] < ARCHIVE_END for x in rows),
             "archive cannot masquerade as OOS")
        feed = Feed(rows)
        model = Model(root, registration)
        try:
            for venue, dest in pending:
                previous = [read(p) for p in sealed.glob(f"{venue}-*.json")]
                last = max((x["t"] for x in previous if x["side"] and x["t"] < t), default=None)
                decision = row(model, feed, registration, venue, t, last, at)
                recorded = clock()
                check_time(t, recorded, at)
                decision.update(recorded_ms=recorded, dataset_id=manifest["dataset_id"],
                                dataset_manifest=manifest)
                publish(dest, decision, lambda: check_time(t, clock(), recorded))
        except Exception as exc:
            failure(root, "rr-01-record", exc)
            raise
        finally:
            model.close()
    return len(pending)
