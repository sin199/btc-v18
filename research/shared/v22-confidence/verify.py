"""Read-only evidence and scoring check for a fixed V22 Git snapshot."""
import argparse
from collections import Counter
import csv
from dataclasses import dataclass
from datetime import datetime
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

from activity import verify as verify_activity
from metrics import summarize

HOUR = 3_600_000
DAY = 24 * HOUR
EXIT = 2_100_000
ENTRY = 300_000
ORIGIN = "https://github.com/sin199/btc-v18.git"
EVENT_FIELDS = ("id", "ref", "timestamp", "activity_type", "before", "after")


@dataclass(frozen=True)
class Study:
    folder: str
    begin: str
    days: int
    plan: str
    lock: str
    lock_digest: str
    plan_id: int

    @property
    def ref(self):
        return f"refs/heads/research/v22-{self.folder}-25c8726"

    @property
    def first(self):
        return milliseconds(self.begin)

    @property
    def grid(self):
        return range(self.first, self.first + self.days * DAY, HOUR)


STUDIES = {
    "09": Study("live", "2026-12-19T17:00:00Z", 28,
                "afdee4f2efc9d9a9953123481efb322633abac24",
                "6c92fe294765521a66aa6a57abe8c0ee0d73493d",
                "dda10e80f5c9ec072ed3919a07b0a910487d36884d09ae5982b4cdeb4988c1c9",
                55514363110),
    "10": Study("depth", "2026-12-21T05:00:00Z", 56,
                "4f21966b3aba5108ac80ea398a98c271a0845bc7",
                "ab18da96daa1ed50dc61a2ca798b4fd23dcfd327",
                "866a25a33107ebe5e2ae23d1c7765eb930146ffb8481f7ad3ee054f473859bcf",
                55705283818),
}


def milliseconds(iso):
    date = datetime.fromisoformat(iso)
    if date.utcoffset() is None:
        raise ValueError("timestamp lacks time zone")
    return int(date.timestamp() * 1000)


def git(root, *args):
    return subprocess.check_output(["git", "--no-optional-locks", *args], cwd=root,
                                   text=True, timeout=45).strip()


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    contents = path.read_bytes()
    return json.loads(gzip.decompress(contents) if path.suffix == ".gz" else contents)


def frozen_snapshot(root, study, expected_head):
    check(git(root, "rev-parse", "--is-shallow-repository") == "false", "full Git history required")
    check(git(root, "status", "--porcelain", "--untracked-files=all") == "", "dirty study checkout")
    check(git(root, "remote", "get-url", "--all", "origin") == ORIGIN, "unexpected origin")
    head = git(root, "rev-parse", "HEAD")
    if expected_head:
        check(head == expected_head, "snapshot differs from requested commit")
    git(root, "merge-base", "--is-ancestor", study.plan, study.lock)
    git(root, "merge-base", "--is-ancestor", study.lock, head)
    digest = sha256((root / "LOCK.sha256").read_bytes()).hexdigest()
    check(digest == study.lock_digest, "unexpected lock digest")
    files = [line.split(maxsplit=1)[1] for line in (root/"LOCK.sha256").read_text().splitlines()]
    check({"PLAN.md", "audit.py"} <= set(files) and all(Path(f).name == f for f in files),
          "unexpected filenames in lock")
    changed = git(root, "log", "-1", "--format=%H", study.lock+".."+head, "--", "LOCK.sha256", *files)
    check(not changed, "frozen inputs changed in study history")
    for name, commit in (("PLAN.md", study.plan), ("LOCK.sha256", study.lock)):
        check(git(root, "log", "-1", "--diff-filter=A", "--format=%H", "--", name) == commit,
              f"unexpected original {name} commit")
    subprocess.run(["sha256sum", "--quiet", "-c", "LOCK.sha256"], cwd=root, check=True)
    return head


@dataclass(frozen=True)
class Addition:
    commit: str
    parent: str
    rank: int


def original_records(root, study, rows):
    output = git(root, "log", "--relative", "--no-renames", "--name-status",
                 "--format=@%H %P", study.lock+"..HEAD", "--", "records")
    tracked = {}
    for line in output.splitlines():
        if line.startswith("@"):
            commit, parent = line[1:].split()
            rank = len(tracked)
            addition = Addition(commit, parent, rank)
        elif line:
            change, path = line.split("\t")
            check(change == "A" and path not in tracked, f"modified original record: {path}")
            tracked[path] = addition
    local = {p.relative_to(root).as_posix() for p in (root/"records").rglob("*") if p.is_file()}
    check(local == tracked.keys(), "original records do not match committed additions")
    prefixes = {f"records/{row['utc'][:10]}/{row['utc'][11:13]}" for row in rows}
    kinds = ({"forecast.json", "proof.json", "input.json.gz"} |
             ({"close.json", "no_price.json"} if study.folder == "live" else {"close.json.gz"}))
    for p in tracked:
        prefix, kind = p.rsplit("/", 1)
        check(prefix in prefixes and kind in kinds, f"record is outside frozen schema: {p}")
    return tracked


def publication_evidence(root, study, rows, tracked, cutoff, page_size, online):
    checks = {}
    archived = {}
    for kind, commit in (("plan", study.plan), ("lock", study.lock)):
        creation = kind == "plan"
        checks[commit] = {"ref": study.ref, "after": commit,
                          "activity_type": "branch_creation" if creation else "push",
                          "before": "0"*40 if creation else git(root, "rev-parse", commit+"^")}
        if creation:
            checks[commit]["id"] = study.plan_id

    forecast_count = 0
    leads = []
    no_price_without_archive = 0
    for t, row in zip(study.grid, rows, strict=True):
        prefix = f"records/{row['utc'][:10]}/{row['utc'][11:13]}"
        pred, inp, proof = (f"{prefix}/{name}" for name in
                            ("forecast.json", "input.json.gz", "proof.json"))
        depth = study.folder == "depth"
        close = f"{prefix}/" + ("close.json.gz" if depth else "close.json")
        if pred not in tracked:
            check(proof not in tracked and close not in tracked, f"orphan settlement: {prefix}")
            continue
        forecast_count += 1
        batch = tracked[pred]
        check(tracked[inp] == batch, f"inputs and prediction split: {prefix}")
        check(batch.commit not in checks, "two forecasts share a publication commit")
        if proof in tracked:
            record = read(root/proof)
            event = record["event"]
            required = {"ref": study.ref, "activity_type": "push", "before": batch.parent, "after": batch.commit}
            check(record["commit"] == batch.commit and all(event[k] == v for k, v in required.items())
                  and tracked[proof].rank < batch.rank, f"wrong push ancestry: {prefix}")
            check(set(EVENT_FIELDS) <= set(event), f"incomplete receipt: {prefix}")
            check(row["pushed"] == event["timestamp"] and row["sha"] == batch.commit,
                  f"receipt and ledger disagree: {prefix}")
            pushed = milliseconds(event["timestamp"])
            timely = t <= pushed < t + ENTRY
            check(timely == (row["state"] != "LATE") and pushed <= cutoff+1000,
                  f"wrong receipt time status: {prefix}")
            raw = read(root/inp)
            requests = (req for group in raw.values() for req in group) if depth else iter(raw)
            check(all(req["end_ns"] < (pushed+1000)*1_000_000 for req in requests),
                  f"input arrived after publication: {prefix}")
            checks[batch.commit] = {key: event[key] for key in EVENT_FIELDS}
            archived[batch.commit] = timely
            if timely:
                leads.append((t+ENTRY-pushed)/1000)
        else:
            check(row["state"] == "UNVERIFIED", f"no receipt in state {row['state']}")
        if close in tracked:
            check(proof in tracked and tracked[close].rank <= tracked[proof].rank,
                  f"settlement precedes push receipt: {prefix}")
            raw = read(root/close)
            requests = raw if depth else [*raw["prior"], raw["request"]]
            check(all(req["end_ns"] < (cutoff+1)*1_000_000 for req in requests),
                  f"settlement arrived after snapshot cutoff: {prefix}")
        if row["state"] == "NO_PRICE" and cutoff >= t+EXIT+DAY:
            archived_attempts = close if depth else f"{prefix}/no_price.json"
            no_price_without_archive += archived_attempts not in tracked

    result = {"forecast_records": forecast_count, "archived_receipts": len(archived),
              "verified_timely": sum(archived.values()),
              "unarchived_forecasts": forecast_count-len(archived),
              "entry_lead_seconds": [min(leads), max(leads)] if leads else None,
              "expired_no_price_without_attempt_archive": no_price_without_archive}
    if online:
        activity = verify_activity(study.ref, checks, page_size=page_size)
        items = activity["items"]
        plan_at = milliseconds(items[study.plan]["timestamp"])
        lock_at = milliseconds(items[study.lock]["timestamp"])
        check(plan_at <= lock_at < study.first-(240_000 if study.folder == "depth" else 0),
              "server dates do not prove prepublication")
        result.update(github_pages=activity["pages"], github_events=activity["checked"],
                      plan_pushed=items[study.plan]["timestamp"], lock_pushed=items[study.lock]["timestamp"])
    return result


def audit_models(root):
    proc = subprocess.run([sys.executable, "-B", "audit.py"], cwd=root, capture_output=True,
                          check=False, text=True, timeout=300)
    if proc.returncode:
        raise ValueError(f"frozen offline audit failed:\n{proc.stderr}")
    return json.loads(proc.stdout.strip())


def run(number, root, expected_head=None, page_size=100, online=True):
    study = STUDIES[number]
    check(root.name == f"v22-{study.folder}", "specify the study directory")
    head = frozen_snapshot(root, study, expected_head)
    cutoff = read(root/"asof.json")["ms"]
    with (root/"ledger.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    check(len(rows) == len(study.grid), "wrong number of planned slots")
    states = Counter(row["state"] for row in rows)
    previous = audit_models(root)
    check(previous["states"] == states, "offline audit and ledger states differ")
    tracked = original_records(root, study, rows)
    evidence = publication_evidence(root, study, rows, tracked, cutoff, page_size, online)
    due = [row for t, row in zip(study.grid, rows, strict=True) if cutoff >= t+EXIT]
    check(len(due) >= states["SCORED"], "scored slots after cutoff")
    final = (cutoff >= study.grid[-1]+EXIT+DAY or
             (cutoff >= study.grid.stop and not any(states[s] for s in ("UNVERIFIED", "PENDING", "NO_PRICE"))))
    if number == "10":
        check(final == read(root/"asof.json")["final"], "inconsistent final status")
    stats = summarize(number, due, final=final)
    check(stats["scored"] == states["SCORED"], "scored counts differ")
    score_counts = previous["counts"]
    for side, prefix in ([("A","hourly")] if number == "09" else [("A","a"), ("B","b")]):
        score = stats["hourly"][side]
        suffix = ("hit", "net_win") if number == "09" else ("hits", "positive")
        check((score["hits"], score["wins"]) ==
              tuple(score_counts.get(f"{prefix}_{key}", 0) for key in suffix),
              "frozen and independent scoring disagree")
    check(head == frozen_snapshot(root, study, expected_head), "study moved during verification")
    return dict(revision=head, cutoff_ms=cutoff, final=final, ledger_states=dict(states),
                publication=evidence, statistics=stats)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("study", choices=STUDIES)
    ap.add_argument("path", type=Path, help="study directory at a clean full-history Git snapshot")
    ap.add_argument("--expect", help="full SHA to pin the source snapshot")
    ap.add_argument("--offline", action="store_true", help="local verification without Github egress")
    ap.add_argument("--page-size", type=int, default=100, help="use a smaller page to test cursor traversal")
    args = ap.parse_args()
    print(json.dumps(run(args.study, args.path.resolve(), args.expect, args.page_size,
                         online=not args.offline), indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
