"""Motion-vocabulary pieces on synthetic data (no data files needed)."""

from __future__ import annotations

import numpy as np

from booster_mjlab.gesture import descriptors as D
from booster_mjlab.gesture.evaluate import frechet
from booster_mjlab.gesture.textgrid import read_words, words_between

TEXTGRID = '''File type = "ooTextFile"
Object class = "TextGrid"

xmin = 0.0
xmax = 3
tiers? <exists>
size = 2
item []:
\titem [1]:
\t\tclass = "IntervalTier"
\t\tname = "words"
\t\txmin = 0.0
\t\txmax = 3
\t\tintervals: size = 3
\t\t\tintervals [1]:
\t\t\t\txmin = 0.0
\t\t\t\txmax = 0.5
\t\t\t\ttext = ""
\t\t\tintervals [2]:
\t\t\t\txmin = 0.5
\t\t\t\txmax = 0.9
\t\t\t\ttext = "hello"
\t\t\tintervals [3]:
\t\t\t\txmin = 0.9
\t\t\t\txmax = 3
\t\t\t\ttext = "robot"
\titem [2]:
\t\tclass = "IntervalTier"
\t\tname = "phones"
\t\txmin = 0.0
\t\txmax = 3
\t\tintervals: size = 1
\t\t\tintervals [1]:
\t\t\t\txmin = 0.5
\t\t\t\txmax = 0.6
\t\t\t\ttext = "HH"
'''


def test_textgrid(tmp_path):
    p = tmp_path / "t.TextGrid"
    p.write_text(TEXTGRID)
    assert read_words(p) == [("hello", 0.5, 0.9), ("robot", 0.9, 3.0)]
    assert read_words(p, "phones") == [("HH", 0.5, 0.6)]
    assert words_between(read_words(p), 0.8, 2.0) == [("robot", 0.9 - 0.8, 3.0 - 0.8)]


def _unit(n=60, move_left=True, move_right=True, mirror=True):
    t = np.linspace(0, 1, n)
    m = np.zeros((n, 9))
    m[:, 3:6] = [0.1, 0.15, 0.0]
    m[:, 6:9] = [0.1, -0.15, 0.0]
    if move_left:
        m[:, 5] += 0.2 * np.sin(np.pi * t)
    if move_right:
        m[:, 8] += 0.2 * np.sin(np.pi * t) * (1 if mirror else -1)
    for h, c in ((0, slice(3, 6)), (1, slice(6, 9))):
        v = np.linalg.norm(np.diff(m[:, c], axis=0), axis=1) * 50
        m[:, h] = np.concatenate([v[:1], v])
    m[:, 2] = m[:, 0] + m[:, 1]
    return m, np.zeros((n, 22))


def test_unit_descriptors():
    shape, readable, arms = D.unit_descriptors(*_unit(), fps=50)
    r = dict(zip(D.READABLE, readable))
    assert shape.shape == (D.SHAPE_DIM,)
    assert arms == 3 and r["symmetry"] > 0.99 and abs(r["left_share"] - 0.5) < 1e-6
    assert abs(r["duration_s"] - 1.2) < 1e-9 and abs(r["height_m"] - 0.2) < 1e-3
    _, r2, arms2 = D.unit_descriptors(*_unit(mirror=False), fps=50)
    assert arms2 == 3 and dict(zip(D.READABLE, r2))["symmetry"] < -0.99
    assert D.unit_descriptors(*_unit(move_right=False), fps=50)[2] == 1
    assert D.unit_descriptors(*_unit(move_left=False, move_right=False), fps=50)[2] == 0


def test_normalizer_group_weights():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(4000, D.SHAPE_DIM)) * rng.uniform(0.1, 5, D.SHAPE_DIM)
    norm = D.Normalizer.fit(X)
    Z = norm(X)
    k = 0
    for g, n in D.GROUPS:  # each group contributes its weight^2 to the mean squared distance from the centre
        assert abs((Z[:, k:k + n] ** 2).sum(1).mean() - D.GROUP_WEIGHTS[g] ** 2) < 1e-6
        k += n
    back = D.Normalizer.from_dict(norm.to_dict())
    assert np.allclose(back(X), Z)


def test_frechet():
    rng = np.random.default_rng(0)
    a = rng.normal(size=(2000, 4))
    assert frechet(a, a) < 1e-6
    assert abs(frechet(a, a + 2.0) - 16.0) < 0.1  # mean shift of 2 in 4 dims, same covariance


def test_repeat_share():
    from booster_mjlab.gesture.evaluate import _repeat_share

    assert _repeat_share([1, 2, 1, 3], [0, 10, 50, 70]) == 0.25  # 1 again after 50 s
    assert _repeat_share([1, 2, 1], [0, 10, 70]) == 0.0  # after 70 s: allowed


def test_pieces():
    from types import SimpleNamespace

    from booster_mjlab.gesture.evaluate import _pieces

    words = [(f"w{i}", 0.4 * i, 0.4 * i + 0.3) for i in range(25)]  # 10 s of speech, 0.1 s gaps
    q = SimpleNamespace(reply=SimpleNamespace(feats=np.zeros((500, 5)), words=words))
    p = _pieces(q)
    assert p[0][0] == 0 and p[-1][1] == 500 and all(b == c for (_, b), (c, _) in zip(p, p[1:]))
    assert all(40 <= b - a <= 330 for a, b in p)  # 0.8 s to max_s (6 s) + one word


def test_wordvec_mean(tmp_path):
    from booster_mjlab.gesture.wordvec import WordVectors

    path = tmp_path / "wv.npz"
    np.savez(path, words=np.array(["robot", "the", "wave"]), vectors=np.eye(3, dtype=np.float16),
             stop_words=np.array(["the"]))
    wv = WordVectors(path)
    v, n = wv.mean("The robot, the WAVE! unknownword")
    assert n == 4 and np.allclose(v, [0.25, 0.5, 0.25])
    v, n = wv.mean("The robot, the WAVE!", content_only=True)
    assert n == 2 and np.allclose(v, [0.5, 0, 0.5])
