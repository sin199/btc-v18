"""AT01: read-only, first-parent archive trust and staged Git provenance."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile

import gate

PREFIX = "research/shared/v23/workflow"
CASES = PREFIX + "/cases"
REGISTRY = PREFIX + "/archive-anchors"
STAGING = PREFIX + "/staging"
BOOTSTRAP = "227bda6cb18155348c1ea3af873aadf1336df6ea"
BOOTSTRAP_CASES = {"LC03": "817ea5cd55ad6939f03475fda7ff6684f603bbec"}
EMPTY_BLOB = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
STAGES = ("plan", "predictions", "outcomes", "review")
PAYLOADS = ("plan.json", "locked.csv", "observed.csv", "expected.json")
STAGE_FILES = ("plan.json", "locked.csv", "observed.csv", "expected.json")
SHA = re.compile(r"[0-9a-f]{40}\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")


class Rejected(ValueError):
    """A complete snapshot contradicts the archive protocol."""


class NotVerified(RuntimeError):
    """Cannot read necessary local Git evidence; never infer acceptance."""


def require(ok, code, detail):
    if not ok:
        raise Rejected(f"{code}: {detail}")


def valid_id(name):
    return isinstance(name, str) and ID.fullmatch(name) and not re.fullmatch(
        r"(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])", name)


def sha(value, label):
    require(isinstance(value, str) and SHA.fullmatch(value), "SOURCE", label)
    return value


def digest(data):
    return hashlib.sha256(data).hexdigest()


def decode_json(data, label):
    try:
        value = json.loads(data.decode("utf-8"), object_pairs_hook=gate.unique)
    except (ValueError, UnicodeError) as exc:
        raise Rejected(f"SCHEMA: {label}: {exc}") from exc
    require(isinstance(value, dict), "SCHEMA", label)
    return value


def safe_path(path):
    # Git literal pathspec, not a shell expression or arbitrary filesystem path.
    return isinstance(path, str) and bool(path) and not any(
        ch in path for ch in ("\\", "\x00", "\r", "\n")
    ) and not path.startswith(("/", "-", ":")) and all(
        p not in ("", ".", "..") for p in path.split("/")
    ) and str(PurePosixPath(path)) == path


class Git:
    def __init__(self, cwd):
        self.cwd = Path(cwd)
        self.env = dict(os.environ, GIT_NO_LAZY_FETCH="1",
                        GIT_ALLOW_PROTOCOL="", GIT_NO_REPLACE_OBJECTS="1")
        self.root = Path(self.call("rev-parse", "--show-toplevel").decode().strip())

    def process(self, *args):
        try:
            return subprocess.run(["git", *args], cwd=getattr(self, "root", self.cwd),
                                  env=self.env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise NotVerified(f"NOT_VERIFIED Git: {exc}") from exc

    def call(self, *args):
        result = self.process(*args)
        if result.returncode:
            raise NotVerified(
                f"NOT_VERIFIED Git {args[0]}: "
                f"{result.stderr.decode('utf-8', 'replace').strip()}")
        return result.stdout

    def commit(self, ref):
        sha(ref, "commit")
        result = self.process("cat-file", "-t", ref)
        if result.returncode:
            raise NotVerified(f"NOT_VERIFIED commit: {ref}")
        require(result.stdout.strip() == b"commit", "SOURCE", f"not a commit {ref}")
        return ref

    def reachable(self, ref):
        # A full DAG traversal must succeed before rejecting an unreachable
        # claimed SHA. Otherwise missing historical side-parent objects could
        # cause a valid earlier registration to be skipped/reanchored.
        return set(self.call("rev-list", ref).decode().splitlines())

    def source_commit(self, ref, reachable):
        sha(ref, "source commit")
        if ref not in reachable:
            result = self.process("cat-file", "-t", ref)
            if result.returncode:
                raise Rejected(f"NOT_VERIFIED SOURCE: commit {ref} outside complete ancestry")
            require(result.stdout.strip() == b"commit", "SOURCE", f"not a commit {ref}")
            raise Rejected(f"SOURCE_ORDER: commit {ref} outside registration ancestry")
        return self.commit(ref)

    def ancestor(self, old, new, *, strict=False):
        if strict and old == new:
            return False
        result = self.process("merge-base", "--is-ancestor", old, new)
        if result.returncode not in (0, 1):
            raise NotVerified(f"NOT_VERIFIED ancestry: {old} -> {new}")
        return result.returncode == 0

    def first_parent(self, head):
        require(self.call("rev-parse", "--is-shallow-repository").strip() == b"false",
                "NOT_VERIFIED", "full commit/tree history required")
        return self.call("rev-list", "--first-parent", head).decode().splitlines()

    def changes(self, anchor, head):
        # Explicit first parent means a PR merge candidate is evaluated on the
        # target's history, not whichever side branch wrote an earlier marker.
        return self.call("log", "--first-parent", "--full-history", "--reverse",
                         "--format=%H", anchor + ".." + head, "--",
                         CASES, REGISTRY).decode().splitlines()

    def entries(self, ref, path):
        require(safe_path(path), "SOURCE", "unsafe Git path")
        raw = self.call("ls-tree", "-z", ref, "--", ":(literal)" + path)
        entries = {}
        for item in raw.split(b"\0"):
            if item:
                meta, name = item.split(b"\t", 1)
                mode, kind, oid = meta.decode("ascii").split(" ")
                entries[name.decode("utf-8")] = (mode, kind, oid)
        return entries

    def directory(self, ref, path):
        entry = self.entries(ref, path).get(path)
        if entry is None:
            return None
        require(entry[:2] == ("040000", "tree"), "TREE", path)
        raw = self.call("ls-tree", "-z", entry[2])
        entries = {}
        for item in raw.split(b"\0"):
            if item:
                meta, name = item.split(b"\t", 1)
                entries[name.decode("utf-8")] = tuple(meta.decode("ascii").split(" "))
        return entries

    def blob(self, entry, label):
        require(entry is not None and entry[:2] in (("100644", "blob"),
                                                    ("100755", "blob")),
                "SOURCE", f"not a regular file: {label}")
        return self.call("cat-file", "blob", entry[2])


def case_trees(repo, ref):
    items = repo.directory(ref, CASES) or {}
    result = {}
    for name, entry in items.items():
        require(valid_id(name) and entry[:2] == ("040000", "tree"),
                "CASE", name)
        require(name.casefold() not in {x.casefold() for x in result}, "CASE", name)
        result[name] = entry[2]
    return result


def markers(repo, ref):
    items = repo.directory(ref, REGISTRY)
    if items is None:
        return None
    result = {}
    for name, entry in items.items():
        parts = name.split(".")
        require(len(parts) == 3 and parts[2] == "anchor" and valid_id(parts[0])
                and SHA.fullmatch(parts[1]) and entry == ("100644", "blob", EMPTY_BLOB),
                "REGISTRY", name)
        key, tree, _ = parts
        require(key.casefold() not in {x.casefold() for x in result},
                "REGISTRY", f"duplicate ID {key}")
        result[key] = tree
    return result


def same_anchors(current, accepted):
    for name, tree in accepted.items():
        require(current.get(name) == tree, "FROZEN", f"{name}: restore {tree}; use new ID")


def archive_files(repo, ref, name):
    files = repo.directory(ref, CASES + "/" + name)
    require(files is not None and set(files) == {*PAYLOADS, "review.json"},
            "ARCHIVE", f"unexpected/missing files in {name}")
    return files


def load_case(repo, ref, name):
    entries = archive_files(repo, ref, name)
    data = {file: repo.blob(entry, f"{name}/{file}") for file, entry in entries.items()}
    with tempfile.TemporaryDirectory() as tmp:
        case = Path(tmp) / name
        case.mkdir()
        for file, content in data.items():
            (case / file).write_bytes(content)
        try:
            gate.validate_archive(case)
            times = sorted(int(r["t"]) for r in gate.rows(case / "locked.csv", gate.LOCK))
        except (ValueError, TypeError, KeyError, OverflowError, csv.Error) as exc:
            raise Rejected(f"EVIDENCE: {name}: {exc}") from exc
    cohort = digest("".join(f"{t}\n" for t in times).encode("ascii"))
    return entries, data, cohort


def verify_sources(repo, ref, name, entries, data, previous):
    review = decode_json(data["review.json"], name + "/review.json")
    provenance = review.get("provenance")
    require(isinstance(provenance, dict) and set(provenance) == {
        "schema", "source_sha256", "review_report_sha256"
    } and type(provenance["schema"]) is int and provenance["schema"] == 1,
        "SOURCE", f"{name}: provenance schema required")
    for k in ("source_sha256", "review_report_sha256"):
        require(isinstance(provenance[k], str) and DIGEST.fullmatch(provenance[k]),
                "SOURCE", k)

    reachable = repo.reachable(ref)
    refs = [repo.source_commit(review[k], reachable) for k in STAGES]
    for first, second in zip(refs, refs[1:] + [ref]):
        require(repo.ancestor(first, second, strict=True), "SOURCE_ORDER", f"{first} -> {second}")

    stage_path = STAGING + "/" + name
    snapshots = [repo.directory(r, stage_path) or {} for r in refs]
    required = {"source.json"}
    for i, (file, snap) in enumerate(zip(STAGE_FILES, snapshots)):
        required.add(file)
        if i == 3:
            required.add("review-report.json")
        require(set(snap) == required, "STAGE", f"{name}/{STAGES[i]}: expected {sorted(required)}")
        for older in snapshots[:i]:
            for old_name, old_entry in older.items():
                require(snap.get(old_name) == old_entry, "STAGE", f"rewritten {old_name}")
        # The corresponding archived payload is exactly the Git blob at its named stage.
        require(snap[file] == entries[file], "SOURCE_DIGEST", f"{name}/{file}")

    # Keep immutable staged evidence in the checkout so a sparse/partial clone
    # can read the exact historical blobs without lazy fetching. No source bytes
    # outside the explicit public workflow staging paths are opened.
    current_stage = repo.directory(ref, stage_path)
    require(current_stage == snapshots[-1], "STAGING", name)
    source_raw = repo.blob(snapshots[0]["source.json"], name + "/source.json")
    report_raw = repo.blob(snapshots[-1]["review-report.json"], name + "/review-report.json")
    require(digest(source_raw) == provenance["source_sha256"], "SOURCE_DIGEST", "source.json")
    require(digest(report_raw) == provenance["review_report_sha256"], "SOURCE_DIGEST", "review-report.json")
    source = decode_json(source_raw, name + "/source.json")
    require(set(source) == {"case_id", "evidence", "sources", "reuse"}
            and source["case_id"] == name and source["evidence"] == "historical_replay",
            "SOURCE", "source manifest")
    origins = source["sources"]
    require(isinstance(origins, list) and origins, "SOURCE", "at least one declared public origin")
    seen = set()
    for origin in origins:
        require(isinstance(origin, dict) and set(origin) == {"commit", "path", "blob"},
                "SOURCE", "origin fields")
        c = repo.source_commit(origin["commit"], reachable)
        path, blob = origin["path"], sha(origin["blob"], "origin blob")
        require(safe_path(path) and (c, path) not in seen, "SOURCE", "origin path/duplicate")
        seen.add((c, path))
        require(repo.ancestor(c, refs[0], strict=True), "SOURCE_ORDER", f"origin {c}")
        e = repo.entries(c, path).get(path)
        require(e is not None and e[:2] in (("100644", "blob"), ("100755", "blob"))
                and e[2] == blob, "SOURCE_DIGEST", f"origin {path}")
    report = decode_json(report_raw, name + "/review-report.json")
    require(set(report) == {"case_id", "sha256", "source_sha256", "notes"}
            and report["case_id"] == name and report["sha256"] == review["sha256"]
            and report["source_sha256"] == provenance["source_sha256"]
            and isinstance(report["notes"], str) and report["notes"].strip(),
            "REVIEW", name)
    reuse = source["reuse"]
    require(isinstance(reuse, dict) and set(reuse) == {"kind", "cases"}
            and reuse["kind"] in ("new", "replay", "supersedes")
            and isinstance(reuse["cases"], list) and all(valid_id(x) for x in reuse["cases"]),
            "REUSE", name)
    ids = reuse["cases"]
    require(len(set(ids)) == len(ids) and set(ids) <= set(previous), "REUSE", "unknown/repeated references")
    require((reuse["kind"] == "new") == (not ids), "REUSE", "label/references inconsistent")
    return reuse


def verify_history(repo, head, *, base=None, anchor=BOOTSTRAP, bootstrap=BOOTSTRAP_CASES):
    repo.commit(head)
    repo.commit(anchor)
    chain = repo.first_parent(head)
    require(anchor in chain, "NOT_VERIFIED", "fixed anchor is not on first-parent history")
    if base is not None:
        repo.commit(base)
        require(base in chain, "BASE", "event base must be a first-parent ancestor")
    require(case_trees(repo, anchor) == bootstrap, "ANCHOR", "pinned bootstrap tree mismatch")

    accepted = dict(bootstrap)
    cohorts = {name: load_case(repo, anchor, name)[2] for name in bootstrap}
    rejected = []
    stage_anchors = {}

    def snapshot(ref, *, final=False):
        trees = case_trees(repo, ref)
        ledger = markers(repo, ref)
        if ledger is None and not final:
            require(trees == bootstrap and accepted == bootstrap, "REGISTRY", "missing ledger")
            return
        require(ledger is not None, "REGISTRY", "no anchor registry")
        same_anchors(trees, accepted)
        same_anchors(ledger, accepted)
        require(ledger == trees, "REGISTRY", "case trees and anchor markers differ")
        # Require retained staging objects for previously accepted new cases:
        # their review-stage snapshot is immutable in Git, even if base moves.
        for name, witness in stage_anchors.items():
            require(repo.directory(ref, STAGING + "/" + name) == witness,
                    "STAGING", f"retained source changed: {name}")
        pending = {}
        new_cohorts = dict(cohorts)
        for name in sorted(trees.keys() - accepted.keys()):
            entries, data, cohort = load_case(repo, ref, name)
            reuse = verify_sources(repo, ref, name, entries, data, new_cohorts)
            matches = {k for k, value in new_cohorts.items() if value == cohort}
            require(matches <= set(reuse["cases"]), "REUSE",
                    f"{name}: identical cohort to {sorted(matches)}")
            review = decode_json(data["review.json"], name)
            pending[name] = repo.directory(review["review"], STAGING + "/" + name)
            new_cohorts[name] = cohort
        # Atomic: a partially invalid batch never becomes a trusted snapshot.
        accepted.update(trees)
        cohorts.update(new_cohorts)
        stage_anchors.update(pending)

    # Invalid historical snapshots remain evidence, never establish new anchors.
    # Missing required Git objects abort the scan (NotVerified), rather than
    # silently substituting a later registry. A restored valid current state can pass.
    for ref in repo.changes(anchor, head):
        try:
            snapshot(ref)
        except Rejected as exc:
            rejected.append((ref, str(exc)))
    snapshot(head, final=True)
    for ref, message in rejected:
        print(f"Previously rejected archive snapshot {ref}: {message}", flush=True)
    print(f"AT01 VERIFIED {head}: {len(accepted)} anchored cases; "
          f"{len(rejected)} rejected historical snapshots", flush=True)
    return accepted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base")
    parser.add_argument("--head", required=True)
    args = parser.parse_args()
    verify_history(Git(Path(__file__).parent), args.head, base=args.base)


if __name__ == "__main__":
    main()
