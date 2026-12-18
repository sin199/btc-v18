"""Fixed model configurations. Every fit receives an explicit past-only index."""
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


def binary(x, y, train, predict, linear=False):
    labels = y[train]
    if len(np.unique(labels)) < 2:
        return np.full(len(predict), labels.mean())
    if linear:
        estimator = make_pipeline(StandardScaler(), LogisticRegression(C=0.001, max_iter=500))
    else:
        estimator = HistGradientBoostingClassifier(
            max_iter=75, max_leaf_nodes=7, learning_rate=0.06,
            min_samples_leaf=180, l2_regularization=10, early_stopping=False, random_state=1831,
        )
    estimator.fit(x[train], labels)
    return estimator.predict_proba(x[predict])[:, 1]


def direction(x, gross, train, predict, linear=False):
    use = train[gross[train] != 0]
    p = binary(x, gross > 0, use, predict, linear)
    return np.column_stack([p, 1 - p])


def events(x, target, train, predict):
    return np.column_stack([binary(x, side, train, predict) for side in target.T])


def specialists(x, gross, trend, volatility, train, predict, split):
    """Predict cost-sized continuation and reversal separately within each regime."""
    anchor = np.where(trend >= 0, 1, -1)
    target = anchor * gross
    x = np.column_stack([x, anchor])
    table = np.zeros((len(predict), 2))
    for high_vol in (False, True):
        fit = train[(volatility[train] >= split) == high_vol]
        selected = (volatility[predict] >= split) == high_vol
        ix = predict[selected]
        if len(ix) == 0:
            continue
        follow = binary(x, target > 14, fit, ix)
        fade = binary(x, target < -14, fit, ix)
        table[selected, 0] = np.where(anchor[ix] > 0, follow, fade)
        table[selected, 1] = np.where(anchor[ix] > 0, fade, follow)
    return table


def choose(scores, cut):
    up, down = scores.T
    return np.where(scores.max(1) >= cut, np.sign(up - down), 0).astype("int8")
