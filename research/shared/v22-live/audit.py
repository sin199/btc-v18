"""Independent recomputation. No production imports. Scalar estimator checks from V22-08."""
from collections import Counter
import csv
from datetime import datetime, timezone
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from math import cos, exp, isclose, isfinite, log, pi, sin, sqrt
from pathlib import Path
import subprocess
import sys
from urllib.parse import parse_qs, urlsplit, urlencode
import numpy as np

D = Path(__file__).resolve().parent
M, F, H, DAY = 60_000, 300_000, 3_600_000, 86_400_000
REF = "refs/heads/research/v22-live-25c8726"
BASE = int(datetime.fromisoformat("2026-12-19T00:00:00+00:00").timestamp())*1000
FIRST, STOP = BASE+17*H, BASE+17*H+28*DAY
WEIGHTS = "c19c007c55dbdb6ed5cfbf5074ca7fd411aaa1c665678e97a2fcc71aff340d9f"


def timestamp(s):
    return int(datetime.fromisoformat(s).timestamp()*1000)


def utc(t):
    return datetime.fromtimestamp(t//1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def decode(req):
    if req["status"] != 200 or req["exit"]:
        return {}
    body = req["body"].encode()
    assert sha256(body).hexdigest() == req["sha256"]
    parsed = urlsplit(req["url"])
    assert parsed.scheme == "https" and parsed.hostname == "www.okx.com"
    assert parsed.path in ("/api/v5/market/history-candles", "/api/v5/market/candles")
    q = parse_qs(parsed.query)
    assert q["instId"] == ["BTC-USDT-SWAP"] and q["bar"] == ["5m"]
    stop = int(q["after"][0])
    lo = stop-F*int(q["limit"][0])
    data, seen = {}, set()
    try:
        raw = json.loads(body)
        if raw["code"] != "0":
            return {}
        for r in raw["data"]:
            t = int(r[0])
            if not lo <= t < stop or t % F or t in seen:
                return {}
            seen.add(t)
            if len(r) != 9 or r[8] != "1":
                continue
            try:
                o, h, l, c, n, v, a = values = tuple(map(float, r[1:8]))
            except (ValueError, TypeError):
                continue
            if (all(map(isfinite, values)) and min(n,v,a,l)>0
                    and l<=o<=h and l<=c<=h):
                data[t] = r
    except (TypeError, KeyError, IndexError, ValueError):
        return {}
    return data


def numeric(rows):
    return {t: tuple(map(float, r[1:8])) for t, r in rows.items()}


def model():
    assert sha256((D/"model.json").read_bytes()).hexdigest() == WEIGHTS
    m = json.loads((D/"model.json").read_bytes())
    assert sha256((D/"train.jsonl.gz").read_bytes()).hexdigest() == m["archive"]
    assert (m["train_start"],m["cal_start"],m["start"]) == (BASE-112*DAY, BASE-28*DAY, BASE)
    bars = {}
    with gzip.open(D/"train.jsonl.gz") as f:
        for line in f:
            req = json.loads(line)
            assert req["end_ns"] < FIRST*10**6
            if "bar=5m&" in req["url"]:
                page = numeric(decode(req))
                assert bars.keys().isdisjoint(page)
                bars.update(page)
    assert sorted(bars) == list(range(BASE-113*DAY, BASE, F))
    states = {t:features(t,bars) for t in range(BASE-112*DAY,BASE,H)}
    return (*check_fit(m,bars,states), states)


def features(t,bars):
    x = [bars.get(t-j*F) for j in range(1,289)]
    day = [z for z in x if z]
    if not all(x[:12]) or len(day)<274:
        return None
    def rms(seq):
        return sqrt(sum((log(a[3]/a[0])*10000)**2 for a in seq)/len(seq))
    r1,r2 = rms(x[:12]),rms(day)
    scale = max(1,sqrt(3*r1*r1+3*r2*r2))
    c = x[0][3]
    f = [log(c/x[n-1][0])*10000/scale for n in (1,3,6,12)]
    for n in (1,3,6,12):
        top = max(a[1] for a in x[:n])
        bottom = min(a[2] for a in x[:n])
        f.append(2*(c-bottom)/(top-bottom)-1 if top>bottom else 0)
    volume = sum(a[5] for a in day)/len(day)
    length = sum(abs(a[3]-a[0]) for a in x[:12])
    angle = ((t%DAY)/DAY)*2*pi
    f.extend((log(scale),log(max(r1,1)/max(r2,1)),log(x[0][5]/volume),
              log(sum(a[5] for a in x[:12])/12/volume),
              (c-x[11][0])/length if length else 0,sin(angle),cos(angle)))
    return [scale,*f]


def realized(prices,t,side=1,lag=5):
    left = prices.get(t+lag*M)
    right = prices.get(t+(lag+25)*M)
    if not left or not right:
        return None
    p,q = left[0],right[3]
    gross = side*10000*(q-p)/p
    return p,q,gross,(side*(q-p)*10000-7*(p+q))/p,(side*(q-p)*10000-15*(p+q))/p


def check_fit(m,prices,states):
    train = []
    for t in range(m["train_start"],m["cal_start"],H):
        obs = realized(prices,t)
        if states[t] and obs:
            train.append((t,*states[t],obs[2]))
    assert len(train)==m["fit_n"] and len(train)>=.9*84*24
    assert train[-1][0]+35*M==m["last_label"] < m["cal_start"]
    mat = np.array(train)
    x,g,v = mat[:,2:-1],mat[:,-1],mat[:,1]
    mu,sd = x.mean(0),x.std(0)
    sd[sd==0] = 1
    np.testing.assert_allclose(mu,m["mu"],atol=1e-10)
    np.testing.assert_allclose(sd,m["sd"],atol=1e-10)
    z = np.column_stack((np.ones(len(x)),np.clip((x-mu)/sd,-5,5)))
    up = np.where(g>0,1,np.where(g<0,0,.5))
    a,b,c = np.asarray(m["coef"])
    residuals = [(1/(1+np.exp(-z@a))-up)/len(z),
                 up*(z@b-np.abs(g)/v)/up.sum(),
                 (1-up)*(z@c-np.abs(g)/v)/(1-up).sum()]
    gradients = []
    for beta,errors in zip([a,b,c],residuals):
        d = errors@z
        d[1:] += beta[1:]/10
        gradients.append(float(abs(d).max()))
    assert max(gradients)<1e-8
    def predict(t):
        if states[t] is None:
            return None
        scale,*row = states[t]
        design = [1]+[min(5,max(-5,(u-v)/w)) for u,v,w in zip(row,mu,sd)]
        logit,rise,fall = [sum(p*q for p,q in zip(vector,design)) for vector in (a,b,c)]
        p = 1/(1+exp(-logit))
        u,d = max(rise,0)*scale,max(fall,0)*scale
        sign = 1 if p>=.5 else -1
        sym = abs(p-.5)*(u+d)
        score = sym+sign*(u-d)/2
        return p,u,d,sign,abs(2*p-1),sym,score,14+.0007*sign*score
    score = [predict(t) for t in range(m["cal_start"],m["start"],H) if states[t]]
    assert len(score)==m["cal_n"] and len(score)>=.9*28*24
    cut = []
    for j in (4,5,6):
        ordered = sorted(r[j] for r in score)
        whole,rem = divmod((len(ordered)-1)*3,4)
        cut.append((ordered[whole]*(4-rem)+ordered[whole+1]*rem)/4)
    np.testing.assert_allclose(cut,m["cutoff"],atol=1e-9)
    return predict,cut,max(gradients)


def history():
    result = subprocess.run(["git", "log", "--no-renames", "--relative",
                             "--format=@%H %P", "--name-status", "--", "records"],
                            cwd=D, check=True, text=True, capture_output=True)
    files = {}
    rank = 0
    for line in result.stdout.splitlines():
        if line.startswith("@"):
            head, parent = line[1:].split()
            rank -= 1
        elif line:
            change, path = line.split("\t")
            assert change == "A" and path not in files, (change, path)
            files[path] = (head, parent, rank)
    subprocess.run(["git", "diff", "--exit-code", "HEAD", "--", "records"], cwd=D, check=True)
    return files


def check_server(events):
    groups = {}
    for e in events:
        key = timestamp(e["timestamp"])//(36*H)
        groups.setdefault(key, []).append(e)
    for key, values in groups.items():
        start = key*36*H
        query = dict(ref=REF, activity_type="push", per_page=100,
                     after=utc(start-1000), before=utc(start+36*H))
        url = "https://api.github.com/repos/sin199/btc-v18/activity?"+urlencode(query)
        items = json.loads(subprocess.check_output(["curl","-qfsS","--max-time","20",url]))
        indexed = {v["id"]:v for v in items}
        for e in values:
            assert all(indexed[e["id"]][k] == v for k,v in e.items()), e["id"]


def snapshot(req, t, close=False):
    cursor, count, lo, hi = ((t+35*M, 6, t+35*M, t+DAY+35*M) if close else
                             (t, 288, t, t+180_000))
    assert req["url"] == ("https://www.okx.com/api/v5/market/candles?"
                          f"instId=BTC-USDT-SWAP&bar=5m&after={cursor}&limit={count}")
    return decode(req) if lo*10**6 <= req["start_ns"] <= req["end_ns"] < hi*10**6 else {}


def check_line(t, row, files, previous, estimator, cutoff, asof, events):
    tag = utc(t)
    root = D/"records"/tag[:10]/tag[11:13]
    pred, page, proof, close = [root/name for name in
                               ("forecast.json","input.json.gz","proof.json","close.json")]
    assert row["utc"] == tag
    if not pred.exists():
        assert not close.exists() and not proof.exists()
        assert row["state"] == ("FUTURE" if t > asof else "MISSING" if t+F <= asof else "OPEN")
        assert not row["side"]
        if page.exists():
            assert all(features(t, numeric(snapshot(req,t))) is None
                       for req in json.loads(gzip.decompress(page.read_bytes())))
        return
    assert t <= asof
    commit, parent, rank = files[str(pred.relative_to(D))]
    assert files[str(page.relative_to(D))] == (commit, parent, rank)
    p = json.loads(pred.read_bytes())
    assert p["model"] == WEIGHTS and p["T"] == t
    assert p["entry"] == utc(t+F) and p["close"] == utc(t+35*M)
    requests = json.loads(gzip.decompress(page.read_bytes()))
    for index, req in enumerate(requests):
        x = features(t, numeric(snapshot(req,t)))
        if x is not None:
            assert index == len(requests)-1
            break
    else:
        raise AssertionError("issued with no qualifying snapshot")
    estimator[t] = x
    prob,u,d,s,_,_,j,cost = estimator["predict"](t)
    for k, val in zip(("p","U","D","side","J","cost"), (prob,u,d,s,j,cost)):
        assert isclose(p[k],val,abs_tol=1e-9,rel_tol=1e-9), (t,k,p[k],val)
    assert int(row["side"]) == s and float(row["p"]) == p["p"]
    b = t//(4*H)*(4*H)
    earlier = []
    for k in range(b,t,H):
        if k in previous and previous[k][1] < rank:
            earlier.append(previous[k][0])
        else:
            earlier.append(None)
    if b < FIRST or b+4*H > STOP:
        expected = "BOUNDARY"
    elif any(k in ("SIGNAL","ABSTAIN") for k in earlier):
        expected = "USED"
    elif any(k != "WAIT" for k in earlier):
        expected = "GAP"
    elif j>=cutoff or t-b==3*H:
        expected = "SIGNAL" if j>cost else "ABSTAIN"
    else:
        expected = "WAIT"
    assert p["gate"] == row["gate"] == expected, (t,expected)
    if not proof.exists():
        assert row["state"] == "UNVERIFIED" and not close.exists()
        return
    obj = json.loads(proof.read_bytes())
    e = obj["event"]
    assert (e["before"], e["after"], obj["commit"]) == (parent, commit, commit)
    assert e["id"] and e["ref"] == REF and e["activity_type"] == "push"
    assert row["sha"] == commit and row["pushed"] == e["timestamp"]
    events.append(e)
    pushed = timestamp(e["timestamp"])
    if not t <= pushed < t+F:
        assert row["state"] == "LATE" and not close.exists()
        return
    assert req["end_ns"] < (pushed+1000)*10**6
    proof_rank = files[str(proof.relative_to(D))][2]
    assert proof_rank > rank
    previous[t] = expected, proof_rank
    if not close.exists():
        assert row["state"] == ("NO_PRICE" if asof >= t+DAY+35*M else "PENDING")
        return
    assert row["state"] == "SCORED" and asof>=t+35*M
    assert files[str(close.relative_to(D))][2] >= proof_rank
    data = json.loads(close.read_bytes())
    assert data["T"] == t
    for old in data["prior"]:
        assert not {t+F,t+30*M}.issubset(snapshot(old,t,True))
    rows = snapshot(data["request"],t,True)
    a,b = Fraction(rows[t+F][1]), Fraction(rows[t+30*M][4])
    assert (a,b) == (Fraction(row["entry"]),Fraction(row["exit"]))
    ratio = b/a
    net = 10000*s*(ratio-1)-7*(1+ratio)
    for field, val in dict(up=b>a, down=b<a, flat=b==a, hit=s*(ratio-1)>0, win=net>0).items():
        assert int(row[field]) == val
    assert isclose(float(row["bp"]),float(net),abs_tol=1e-10)
    return s,expected,int(s*(ratio-1)>0),int(net>0)


def audit(online):
    if not __debug__:
        raise RuntimeError("do not disable assertions")
    # check_fit closes over its states. Add only the as-of vector for each issued forecast.
    predictor, cut, grad, states = model()
    states["predict"] = predictor
    files, events, previous = history(), [], {}
    asof = json.loads((D/"asof.json").read_bytes())["ms"]
    with (D/"ledger.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 672
    counts = Counter()
    for t, row in zip(range(FIRST, STOP, H),rows):
        result = check_line(t,row,files,previous,states,cut[2],asof,events)
        if result is not None:
            side, gate, hit, win = result
            for name in ["hourly", "up" if side == 1 else "down"] + (["Jplus"] if gate=="SIGNAL" else []):
                counts[name+"_n"] += 1
                counts[name+"_hit"] += hit
                counts[name+"_net_win"] += win
        else:
            assert not any(row[x] for x in ("entry","exit","hit","win","flat","bp","up","down"))
    assert len({e["id"] for e in events}) == len(events)
    if online:
        check_server(events)
    print(json.dumps(dict(rechecked_online=len(events) if online else None, timely=len(previous),
                          max_fit_gradient=grad, states=Counter(r["state"] for r in rows),
                          counts=counts),sort_keys=True))


if __name__ == "__main__":
    audit("--github" in sys.argv)
