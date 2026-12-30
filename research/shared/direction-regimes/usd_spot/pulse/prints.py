"""Re-open the first fast entry day of each month from official Binance daily trades."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from margin_clock.common import check, save
from margin_clock.raw_days import download, parse
from ..forecast import HERE, ROOT, verify

P = HERE/"pulse"


def run(cache, binary, dest):
    verify("PULSE_LOCK", "PRINT_CODE")
    cache.mkdir(parents=True, exist_ok=True)
    issues = pd.read_csv(P/"lock/signals.csv")
    sample = issues.groupby("month").d.min()
    pins = pd.read_csv(ROOT/"index_gap/rank-days.csv").set_index("date")
    links = pd.read_csv(ROOT/"index_gap/rank-lock/days.csv").set_index("date")
    plan = {}
    for month, d in sample.items():
        day = pd.Timestamp(d+120000, unit="ms", tz="UTC").strftime("%Y-%m-%d")
        plan.setdefault(day, []).append((month, int(d)))
    check(len(sample) == 36, "every month")
    with TemporaryDirectory() as directory:
        folder = Path(directory)

        def reread(day):
            origin = pd.Timestamp(day, tz="UTC").value//10**6
            record = links.loc[day]
            expected = pins.loc[day]
            check(record.sha256 == expected.sha256, "versions")
            path = download(dict(date=day, url=record.url, sha256=record.sha256), cache)
            check(path.stat().st_size == expected["bytes"], "zip size")
            df = parse(path, origin, folder, binary)
            start = np.where(df["count"] > 0, origin+df.minute*60000+df.delay, 0)
            data = np.column_stack((start, df.price, df["count"])).astype("<i8")
            check(sha256(data.tobytes()).hexdigest() == expected.verified and
                  df["count"].sum() == expected.records, ("raw first prints", day))
            rows = []
            for month, d in plan[day]:
                i = (d+120000-origin)//60000
                rows.append(dict(month=month, d=d, day=day, bytes=path.stat().st_size,
                                 archive=record.sha256, minutes=expected.verified, records=expected.records,
                                 first_id=int(df.trade_id.iat[i]), first_ms=int(start[i]), cents=int(df.price.iat[i])))
            print(day, "verified", int(expected.records), flush=True)
            return rows

        with ThreadPoolExecutor(2) as threads:
            results = list(threads.map(reread, sorted(plan)))
    a = pd.DataFrame([row for section in results for row in section])
    save(a, dest)
    uniq = a.drop_duplicates("day")
    print("checked", len(uniq), int(uniq.bytes.sum()), int(uniq.records.sum()))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
