"""Post-result accounting. Align minute-vs-second fields and count timing-insensitive mistakes."""
from collections import Counter
import csv
import gzip
import json
from pathlib import Path
import statistics
import sys
from .schedule import HERE, ROOT, read, check, verify, save


def zipped(path):
    with gzip.open(path, "rt") as f:
        yield from csv.DictReader(f)


def compare():
    old = {(r["d"], r["wait"], r["arm"]): r for r in zipped(ROOT/"margin_clock/observations/ledger.csv.gz")
           if r["age"] == "5"}
    scores = {}
    mismatch = []
    count, mode = Counter(), Counter()
    for r in zipped(HERE/"results/endpoints.csv.gz"):
        other = old[r["d"], r["minutes"], r["arm"]]
        raw, aligned, signed = map(int, (other["early"], r["early"], r["actual"]))
        side = int(r["X"])
        prev = raw if signed == raw else 0
        success = bool(int(other["actual"]) == side == raw)
        check(int(r["hit_sec"])//60 == int(other["at"]) and int(r["pre_sec"])//60 == int(other["pre"]), "crossing minute")
        if r["first_side"] != other["first_side"]:
            mismatch.append(dict(d=int(r["d"]), minutes=int(r["minutes"]), first_second=int(r["hit_sec"]),
                                 first_minute=int(other["at"]), second_side=int(r["first_side"]),
                                 minute_side=int(other["first_side"]), actual=signed, old_hit=success,
                                 new_hit=bool(aligned == side)))
        if raw != aligned:
            mode[str(raw)+"_to_"+str(aligned)] += 1
        count["n"] += 1
        count["raw_field_diff"] += int(raw != aligned)
        count["after_matching_the_end_requirement"] += int(prev != aligned)
        count["different_strict_X_hits"] += int(success != (side == aligned))
        scores[r["d"], r["minutes"]] = success
    matched_tables = 0
    for r in read(ROOT/"margin_swap/results/summary.csv"):
        if r["rule"] not in ("Wait", "Swap"):
            continue
        flag = {"all": None, "long": "1", "short": "-1"}[r["side"]]
        used = [item for item in read(HERE/"lock/calls.csv") if item["window"] == r["window"] and
                item[r["rule"]] == "1" and (flag is None or item["X"] == flag)]
        check(sum(scores[x["d"], r["wait"]] for x in used) == int(r["early_hit"]), "previous hit table")
        matched_tables += 1
    check(count["raw_field_diff"] == json.loads((HERE/"verify/results.json").read_text())["strict_change_vs_minute"],
          "audit comparison field")
    return dict(summary=dict(count), raw_transitions=dict(mode), previous_groups=matched_tables, side_differences=mismatch)


def options():
    rows = list(read(HERE/"sweep/paths.csv"))
    out = []
    for row in read(HERE/"sweep/stability.csv"):
        side = {"all": None, "long": "1", "short": "-1"}[row["side"]]
        cells = [x for x in rows if x["window"] == row["window"] and x[row["calendar"]] == "1"
                 and (side is None or side == x["X"])]
        no = [x for x in cells if int(x["right_ms"]) == 0]
        # Zero correct time is not automatically a reversal: also rule out flats and missing prices.
        wrong = [x for x in no if int(x["flat_ms"])+int(x["unpriced_ms"]) == 0]
        unresolved = [x for x in wrong if x["X"] == x["B"]]
        both = [x for x in cells if x["first_correct"] == x["last_correct"] == "1"]
        mid = [x for x in both if int(x["right_ms"]) < 180001]
        duration = [180001-int(x["right_ms"]) for x in mid]
        switches = sum(int(x["right_ms"])+int(x["flat_ms"])+int(x["unpriced_ms"]) < 180001 for x in mid)
        check(len(no) == int(row["never"]) and len(mid) == int(row["caught_late"]) and
              len(wrong)+int(row["always"]) == int(row["same_direction"]), "classification")
        check(all(x["same_direction"] == "1" for x in wrong), "opposite all the way")
        n = len(cells)
        out.append(dict(window=row["window"], calendar=row["calendar"], side=row["side"], n=n,
                        no_success=len(no), always_opposite=len(wrong), agree_wrong=len(unresolved),
                        p_agree_wrong=sum(x["arm"] == "P" for x in unresolved),
                        j_agree_wrong=sum(x["arm"] == "J" for x in unresolved),
                        best_if_individual_times=n-len(no), rate_upper=(n-len(no))/n,
                        required_70=(7*n+9)//10, still_short=max(0, (7*n+9)//10-n+len(no)),
                        lost_mid=len(mid), opposite_mid=switches, flat_or_missing_only_mid=len(mid)-switches,
                        median_bad_duration_ms=statistics.median(duration) if duration else "",
                        total_bad_duration_ms=sum(duration)))
    return out


def run(dest):
    verify("METHOD", "OUTPUT", "CHECKS")
    answer = compare()
    rows = options()
    dest.mkdir()
    (dest/"aligned.json").write_text(json.dumps(answer, sort_keys=True, indent=2)+"\n")
    save(dest/"individual.csv", rows)
    print(answer["summary"])


if __name__ == "__main__":
    run(Path(sys.argv[1]))
