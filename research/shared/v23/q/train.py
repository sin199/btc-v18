"""Fit on the original archive only. No interface to read the new test interval."""
import argparse
import os
for env_key in ("MKL_NUM_THREADS", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ[env_key] = "1"

import numpy as np
from scipy.optimize import minimize_scalar
from scipy.special import log_softmax
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.neural_network import MLPClassifier
from sklearn.preprocessing import StandardScaler

import baselines
import v23q as q

FAMILIES = ("logit", "boost", "mlp")


def fit_head(name, x, y):
    if not np.array_equal(np.unique(y), np.arange(len(q.CLASSES))):
        raise ValueError("five outcome classes required")
    if name == "boost":
        fit = HistGradientBoostingClassifier(max_iter=84, max_leaf_nodes=15, min_samples_leaf=120,
                                              learning_rate=.07, l2_regularization=4,
                                              early_stopping=False, random_state=406).fit(x, y)
        fields = ["feature_idx", "num_threshold", "left", "right", "is_leaf", "value"]
        head = dict(family=name, bias=fit._baseline_prediction[0].tolist(),
                    trees=[[[[float(node[f]) for f in fields] for node in tree.nodes]
                            for tree in group] for group in fit._predictors])
        ref = fit.decision_function(x[::317])
    else:
        scaler = StandardScaler().fit(x)
        z = scaler.transform(x)
        if name == "logit":
            fit = LogisticRegression(C=.05, max_iter=300).fit(z, y)
            coef, bias = [fit.coef_.T.tolist()], [fit.intercept_.tolist()]
            ref = fit.decision_function(z[::317])
        else:
            fit = MLPClassifier(hidden_layer_sizes=(24,), activation="tanh", alpha=.01,
                                batch_size=512, max_iter=65, early_stopping=False,
                                random_state=406, tol=.0001, n_iter_no_change=10).fit(z, y)
            coef, bias = [a.tolist() for a in fit.coefs_], [a.tolist() for a in fit.intercepts_]
            ref = np.log(fit.predict_proba(z[::317]))
        head = dict(family=name, mean=scaler.mean_.tolist(), scale=scaler.scale_.tolist(),
                    coef=coef, bias=bias)
    np.testing.assert_allclose(log_softmax(q.logits(head, x[::317]), axis=1),
                               log_softmax(ref, axis=1), atol=1e-10, rtol=1e-10)
    return head


def loss(raw, y, temperature=1.):
    return float(-log_softmax(raw / temperature, axis=1)[np.arange(len(y)), y].mean())


def gate(values, rate):
    return float(np.quantile(values, 1 - rate, method="higher"))


def train(folder):
    folder.mkdir(parents=True, exist_ok=False)
    archive = baselines.core
    calendar = [archive.START + n * q.DAY for n in (215, 245, 275)]
    details = []
    for venue in q.VENUES:
        b = archive.archive(venue, archive.CAL)
        f, _ = q.features(b)
        x = f.to_numpy()
        t = b.t.to_numpy()
        train_mask, temp_mask, select_mask = q.utc_splits(t, *calendar)
        train_mask &= np.arange(len(t)) >= 288
        valid = np.flatnonzero(select_mask)
        _, _, l1, g2 = baselines.predictions(venue, b.iloc[:valid[-1]+1].copy(), valid)
        bundles = {}
        for j, minutes in enumerate(q.HORIZONS):
            sigma = f.ewvol.to_numpy() * np.sqrt(minutes // 5)
            ret = (np.log(b.close.shift(-(minutes//5))) - np.log(b.close)).to_numpy() * 1e4
            normalized = ret / sigma
            multipliers = np.quantile(np.abs(normalized[train_mask]), [.35, .80])
            y = q.labels(ret, *q.edges(sigma, multipliers))
            support = np.stack([np.quantile(normalized[train_mask & (y == k)],
                                           (np.arange(31)+.5)/31) for k in range(5)])
            heads = {}
            for name in FAMILIES:
                head = fit_head(name, x[train_mask], y[train_mask])
                raw = q.logits(head, x[temp_mask])
                opt = minimize_scalar(lambda log_t: loss(raw, y[temp_mask], np.exp(log_t)),
                                      bounds=(-2, 2), method="bounded")
                if not opt.success:
                    raise ValueError("temperature fit failed")
                temp = float(np.exp(opt.x))
                head["temperature"] = temp
                head["select_loss"] = loss(q.logits(head, x[select_mask]), y[select_mask], temp)
                heads[name] = head
            selected = min(FAMILIES, key=lambda name: heads[name]["select_loss"])
            bundle = dict(multipliers=multipliers.tolist(), support=support.tolist(), heads=heads, selected=selected)
            expected = q.distribution(bundle, heads[selected], x[select_mask], sigma[select_mask])[1]
            rate = float(np.mean(g2[:, j] != 0))
            if not 0 < rate < 1:
                raise ValueError("G2 coverage is not interior")
            bundle.update(fixed_cut=gate(expected*l1[:, j]-q.COST, rate),
                          free_cut=gate(np.abs(expected)-q.COST, rate), g2_coverage=rate)
            bundles[str(minutes)] = bundle
            row = dict(venue=venue, minutes=minutes, selected=selected, g2_coverage=rate,
                       class_counts=np.bincount(y[train_mask], minlength=5).tolist(),
                       losses={name: h["select_loss"] for name,h in heads.items()},
                       fixed_cut=bundle["fixed_cut"], free_cut=bundle["free_cut"])
            details.append(row)
            print(row, flush=True)
        q.save(folder/(venue+".json"), dict(version="V23-Q1", venue=venue, classes=q.CLASSES,
                                            calendar=calendar, features=list(f), bundles=bundles))
    q.save(folder/"selection.json", details)
    names = {"bn":"binance.bin", "okx":"okx.bin"}
    q.save(folder/"lock.json", {**{v:q.digest(folder/(v+".json")) for v in q.VENUES},
        "selection":q.digest(folder/"selection.json"),
        "archive":{v:q.digest(archive.BASE/name) for v,name in names.items()}})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=q.Path)
    train(parser.parse_args().folder)
