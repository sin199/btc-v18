"""Second clock and model implementation using inclusive rolling ranks and independently fitted penalized likelihood."""
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

HOME = Path(__file__).resolve().parent
MINUTE = 60000
DT = pd.Timestamp("2021-12-01", tz="UTC")
ORIGIN = DT.value//10**6
TEST = pd.Timestamp("2023-12-01", tz="UTC").value//10**6
LAST = pd.Timestamp("2026-06-01", tz="UTC").value//10**6
END = pd.Timestamp("2026-12-01", tz="UTC").value//10**6
BLOCKS = pd.date_range("2023-12-01", "2026-12-01", tz="UTC", freq="6MS").as_unit("ms").asi8


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def independent_prices(a):
    cols = "o h l c v b n".split()
    p = pd.DataFrame(a, columns=cols)
    # Feature frame indexed by the last closed minute; label array separate, indexed by decision.
    x = {}
    for n in [1, 5, 15, 60]:
        x[f"r{n}"] = p.c.pct_change(n, fill_method=None)*10000.
    for n in [5, 15]:
        x[f"buy{n}"] = 2*p.b.rolling(n).sum()/p.v.rolling(n).sum()-1
    for n in [11, 60]:
        high = p.h.rolling(n).max()
        low = p.l.rolling(n).min()
        x[f"loc{n}"] = ((p.c-low)/(high-low)).fillna(.5)
        if n == 11:
            quiet = ((high-low)*500 <= low) & (p.v.rolling(61).min() > 0)
    x["range60"] = (high/low-1)*10000.
    return pd.DataFrame(x).to_numpy(), quiet.to_numpy()


def independently_rank(good, amount):
    # Include the current bar, then subtract its own rank contribution; tie rule is max.
    values = pd.Series(np.where(good, np.abs(amount), np.nan))
    rolling = values.rolling(120*288+1, min_periods=1)
    h = np.where(good, rolling.count()-1, -1).astype(np.int64)
    r = np.where(good, rolling.rank(method="max", ascending=False)-1, -1).astype(np.int64)
    return h, r


def growth(v):
    return np.sign(v) * np.log(1.0+np.abs(v)/1e8)


def factors(a, x, ids, age):
    end = ids-age
    change = a[end] - a[end-15]
    net = a[:, 0]-a[:, 1]
    d15 = growth(net[end]-net[end-15])
    return np.column_stack((x[ids-1], growth(change), growth(net[end]-net[end-5]),
                            growth(net[end]-net[end-60]), d15, np.abs(d15)*x[ids-1, 2]))


def expected_schedule(m, quiet, age, earlier, calendar):
    ids = np.arange(10200, len(quiet), 5)
    ts = ORIGIN+ids*MINUTE
    good = quiet[ids-1]
    valid_grid = pd.Series(m.min(axis=1)).rolling(61).min().to_numpy() >= 0
    ready = valid_grid[ids-age]
    net = m[:, 0]-m[:, 1]
    amount = np.where(ready, net[ids-age]-net[ids-age-15], 0)
    valid = ready & good
    h, r = independently_rank(valid, amount)
    within = ((ts >= TEST) & (ts <= LAST-2160000)) | ((ts >= LAST) & (ts <= END-2160000))
    pool = np.flatnonzero(valid & within & (amount != 0) & (h >= 4096) & (r < 180))
    keep = np.zeros(len(ids), bool)
    k = 0
    while k < len(pool):
        keep[pool[k]] = True
        k = np.searchsorted(pool, pool[k]+12)
    issued = ts[keep]
    old = earlier[["d", "O"]].assign(arm="P")
    both = pd.concat([old, pd.DataFrame(dict(d=issued, arm="J", O=0))]).sort_values(
        ["d", "arm"], ignore_index=True)
    ix = ((both.d.to_numpy()-ORIGIN)//MINUTE)-age
    both["b"] = ORIGIN+MINUTE*ix
    both["margin"] = valid_grid[ix].astype(int)
    both["net15"] = np.where(valid_grid[ix], net[ix]-net[ix-15], 0)
    both["age"] = age
    both["window"] = np.where(both.d < LAST, "primary", "recent")
    both["month"] = pd.to_datetime(both.d, unit="ms").dt.strftime("%Y-%m")
    screen = pd.read_csv(calendar/f"screen-{age}.csv.gz")
    which = ts >= TEST
    real = pd.DataFrame(dict(d=ts[which], n=h[which], ge=r[which], net15=amount[which]))
    pd.testing.assert_frame_equal(real, screen[real.columns], check_exact=True)
    require(np.array_equal(screen.d[screen.reason == 9], issued), "posted")
    require(np.array_equal(screen.d[screen.reason >= 8], ts[pool]), "before cooldown")
    require(np.array_equal(screen.d[screen.reason >= 3], ts[which & good]), "quiet candidates")
    require(np.array_equal(screen.d[screen.reason == 3], ts[which & good & ~ready]), "position gaps")
    require(np.array_equal(screen.d[screen.reason == 4], ts[which & valid & ~within]), "tail")
    require(np.array_equal(screen.d[screen.reason == 5], ts[valid & within & (h < 4096)]), "history")
    require(np.array_equal(screen.d[screen.reason == 6], ts[valid & within & (h >= 4096) & (amount == 0)]),
            "zero pressure")
    return ids[valid], both, int(len(real))


def cutoffs(p, m, old, age, table, screen):
    # Re-run production rules on truncated market prefixes. No later rows or end-of-month labels.
    from .clock import screen as reproduce
    cuts = pd.date_range("2024-01-01", "2026-12-01", tz="UTC", freq="3MS").as_unit("ms").asi8
    for stop in cuts:
        end = (stop-ORIGIN)//MINUTE
        # Excluding future inputs also excludes the last few not-yet-visible margin minutes.
        _, sliced, calls = reproduce(p[:end], m[:end-age], age, old[old.d < stop], stop)
        expected = table.loc[table.d < stop].reset_index(drop=True)
        pd.testing.assert_frame_equal(expected, calls[expected.columns], check_exact=True)
        pd.testing.assert_frame_equal(screen[screen.d < stop].reset_index(drop=True),
                                      sliced[sliced.d >= TEST].reset_index(drop=True),
                                      check_dtype=False, check_exact=True)
    return len(cuts)


def refit(z, target, future, detail):
    mu, sd = z.mean(0), z.std(0)
    sd = np.where(sd > 0, sd, 1)
    require(np.max(abs(mu-detail["mean"])) < 1e-8 and
            np.max(abs(sd-detail["scale"])) < 1e-8, "normalization")
    x = np.clip((z-mu)/sd, -4., 4.)
    valid = np.clip((future-mu)/sd, -4., 4.)
    prob = []
    diff = []
    for j, name in enumerate(("up", "down")):
        f = LogisticRegression(C=.02, max_iter=200, solver="newton-cholesky", tol=1e-12)
        f.fit(x, target[:, j])
        w = np.r_[f.intercept_, f.coef_[0]]
        error = abs(w-detail[name]).max()
        require(error < 1e-7, ("fit did not reproduce", name, float(error)))
        diff.append(float(error))
        prob.append(f.predict_proba(valid)[:, 1])
    signed = np.rint(1e8*(prob[0]-prob[1])).astype(np.int64)
    return signed, diff


def audit(inputs, source, roster, frozen, output):
    bars = np.load(inputs/"perp.npy", allow_pickle=False, mmap_mode="r")
    m = np.load(source/"positions.npy", allow_pickle=False, mmap_mode="r")
    x, quiet = independent_prices(bars)
    old = pd.read_csv(HOME.parent/"index_gap/chronology-lock/decisions.csv")
    old = old.loc[(old.arm == "P") & (old.kept == 1)].copy()
    old["d"] = old.t + MINUTE
    old = old.rename(columns={"side": "O"})
    clock = pd.read_csv(roster/"calendar.csv")
    calls = pd.read_csv(frozen/"calls.csv")
    pd.testing.assert_frame_equal(clock, calls[clock.columns], check_exact=True)
    cfg = json.loads((frozen/"models.json").read_text())
    fits = {(f["age"], f["block"]): f for f in cfg["fits"]}
    require(len(fits) == 18, "fits")
    trained = pd.read_csv(frozen/"training.csv")
    ticks = prefixes = scores = differing = 0
    worst = 0.
    min_gap = 10**9
    nfit = 0
    close = pd.Series(bars[:, 0])
    labels = np.column_stack([
        np.sign(close.shift(-32)-close.shift(-2)), np.sign(close.shift(-35)-close.shift(-5))])
    good_exit = pd.Series(bars[:, 4]).rolling(34).min().shift(-35).to_numpy() > 0
    for age in (5, 15, 10085):
        eligible, exp, n = expected_schedule(m, quiet, age, old, roster)
        part = clock[clock.age == age].reset_index(drop=True)
        pd.testing.assert_frame_equal(exp[part.columns], part, check_exact=True)
        ledger = pd.read_csv(roster/f"screen-{age}.csv.gz")
        eligible_btc = pd.Series(bars[:, 4]).rolling(61).min().to_numpy() > 0
        require(np.array_equal(ledger.reason == 1,
                     ~eligible_btc[((ledger.d.to_numpy()-ORIGIN)//MINUTE)-1]), "zero volume")
        prefixes += cutoffs(bars, m, old[["d", "O"]], age, part, ledger)
        ticks += n
        stamps = ORIGIN+MINUTE*eligible
        for k, end in zip(BLOCKS[:-1], BLOCKS[1:], strict=True):
            ref = fits.pop((age, k))
            train = eligible[(stamps >= k-541*86400000) &
                             (stamps+36*MINUTE <= k-86400000) & good_exit[eligible]]
            t = np.column_stack(((labels[train] == 1).all(1), (labels[train] == -1).all(1)))
            payload = np.column_stack((ORIGIN+train*MINUTE, t)).astype("<i8")
            gap = (k-int(payload[-1, 0]))//MINUTE-36
            min_gap = min(min_gap, int(gap))
            expected = dict(first=payload[0, 0], last=payload[-1, 0], n=len(train),
                            gap_minutes=gap, cases=sha256(payload.tobytes()).hexdigest(),
                            up=t[:, 0].sum(), down=t[:, 1].sum())
            detail_row = trained[(trained.age == age) & (trained.block == k)]
            require(len(detail_row) == 1 and gap >= 1440, "purge")
            for key, value in expected.items():
                require(ref[key] == value == detail_row.iloc[0][key], ("targets", key))
            rows = calls[(calls.age == age) & (calls.d >= k) & (calls.d < end)]
            require((rows.block == k).all(), "test block")
            ix = (rows.d.to_numpy()-ORIGIN)//MINUTE
            current = x[ix-1]
            pressure = np.sign(rows.net15.to_numpy())
            move = np.sign(current[:, 3])
            for name, val in dict(fade=-move, trend=move, buy=np.ones(len(ix)),
                                  sell=-np.ones(len(ix)), net=pressure, opposite=-pressure).items():
                require(np.array_equal(val, rows[name]), name)
            for model in ("B", "X"):
                use = np.ones(len(ix), bool) if model == "B" else rows.margin.to_numpy() == 1
                z = x[train-1] if model == "B" else factors(m, x, train, age)
                future = current if model == "B" else factors(m, x, ix[use], age)
                value, delta = refit(z, t, future, ref[model])
                out = np.zeros(len(ix), np.int64)
                out[use] = value
                discrepancy = abs(out-rows["score_"+model].to_numpy())
                require((discrepancy <= 1).all(), "more than one integer score unit")
                require(np.array_equal(np.sign(out), rows[model]), "direction disagreement")
                differing += int((discrepancy > 0).sum())
                scores += len(ix)
                worst = max(worst, max(delta))
                nfit += 2
    require(not fits and len(calls)*2 == scores, "all cases")
    facts = dict(refits=nfit, coefficient_limit=1e-7, scores=scores, one_unit=differing,
                 decisions=len(calls), cutoffs=int(prefixes), screen_rows=ticks,
                 minimum_gap_minutes=min_gap, direction_differences=0, errors=0)
    print(facts, "max coefficient deviation", worst)
    with output.open("x") as f:
        json.dump(facts, f, sort_keys=True, indent=2)
        f.write("\n")


if __name__ == "__main__":
    audit(*map(Path, sys.argv[1:]))
