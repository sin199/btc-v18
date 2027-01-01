"""Protocol-only availability check. No forecasts, candles, fitting or outcomes."""
import json
import time
from runner import request, check_access, now, stamp, FIRST
from parsing import url, snapshot


def main():
    if now() >= FIRST - 240_000:
        raise RuntimeError("pilot window closed")
    # This artificial, non-scheduled T exists only to exercise the parsing clock.
    t = now() + 220_000
    rows = []
    summary = dict(utc=stamp(now()), pilot_only=True, checks={})
    for k in ("book", "flow", "oi", "index"):
        resp = request(url(t, k))
        check_access(resp)
        if resp["status"] == 429 or resp["retry"]:
            raise RuntimeError("rate limited, stop check")
        rows.append(resp)
        summary["checks"][k] = dict(status=resp["status"], sha256=resp["sha256"],
                                    start_ns=resp["start_ns"], end_ns=resp["end_ns"])
        time.sleep(.25)
    result = snapshot(t, "early", rows)
    for k in summary["checks"]:
        summary["checks"][k]["valid"] = result is not None and result.get(
            "depth" if k == "book" else k) is not None
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
