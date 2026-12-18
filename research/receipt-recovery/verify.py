"""Check published RR-01 evidence against the frozen, independent outcome table."""
import argparse
import csv
from pathlib import Path


def read(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def verify(output):
    # Complete, parseable receipts before/after retry, then unreadable official files.
    counts = {
        "original": {
            "clean": (2, 2, 0),
            "after_first": (1, 1, 0),
            "partial_second": (1, 1, 1),
            "deadline": (1, 1, 0),
            "expired": (1, 1, 0),
            "future_snapshot": (1, 1, 0),
        },
        "prototype": {
            "clean": (2, 2, 0),
            "after_first": (1, 2, 0),
            "partial_second": (1, 2, 0),
            "deadline": (1, 2, 0),
            "expired": (1, 1, 0),
            "future_snapshot": (1, 1, 0),
        },
    }
    scenarios = read(output / "matrix.csv")
    keys = {(r["version"], r["first_venue"], r["case"]) for r in scenarios}
    assert len(scenarios) == len(keys) == 24
    assert keys == {(v, venue, name) for v, cases in counts.items()
                    for venue in ("bn", "okx") for name in cases}
    for r in scenarios:
        before, after, unreadable = counts[r["version"]][r["case"]]
        assert r["unchanged"] == "True" and r["first_sha_before"] == r["first_sha_after"], r
        expected_errors = {
            "clean": "OK",
            "partial_second": "OSError: injected write interruption",
        }
        assert r["first"] == expected_errors.get(r["case"], "OSError: injected lost acknowledgment"), r
        if after == 2:
            expected_ms = {"clean": 1_000, "deadline": 60_000}.get(r["case"], 2_000)
            assert int(r["second_recorded_ms"]) == expected_ms, r
        else:
            assert r["second_recorded_ms"] == "", r
        assert [int(r[k]) for k in ("valid_before", "valid_after", "bad_before", "bad_after")] == [
            before, after, unreadable, unreadable], r
        assert r["seal_ok"] == str(not unreadable), r
        assert r["final_count"] == (str(after) if not unreadable else ""), r
        if r["case"] == "expired":
            expected_retry = "ValueError: outside current seal window"
        elif r["case"] == "future_snapshot":
            expected_retry = "ValueError: future receipt"
        elif r["version"] == "original":
            expected_retry = "ValueError: prediction already sealed"
        else:
            expected_retry = "OK"
        assert r["retry"] == expected_retry, r
    checks = read(output / "checks.csv")
    assert len(checks) == 6 and {r["check"] for r in checks} == {
        "competing_processes", "killed_before_publish", "publish_past_deadline",
        "clock_rollback", "wait_past_slot", "sealed_evaluation_and_cooldown",
    }
    assert all(r["result"] == "PASS" for r in checks)
    print("SIMULATION PASS: 24 comparisons and 6 supplemental checks match RR-01")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    verify(parser.parse_args().output)
