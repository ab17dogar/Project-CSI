#!/usr/bin/env python3
"""Tests of benchmarks/light_bounds.py. Needs numpy, scipy and highspy.

    python3 tests/test_light_bounds.py
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "benchmarks"))
from light_bounds import (RHO_MAX, RHO_MIN, consistent_light, lamps, paint_segments, tile_accuracy, tiles, tolerance,  # noqa: E402
                          transport, unseen_cells)
from light_report import rebuild, settle  # noqa: E402


def random_room(r):
    """A random linear world: tiles with paint, noise, a few outliers and a
    few emitters, and one tile of known albedo."""
    n, S, X = int(r.integers(30, 80)), int(r.integers(2, 6)), int(r.integers(4, 14))
    seg, rho = r.integers(0, S, n), r.uniform(0.15, 0.8, S)
    F, E = r.uniform(0, 1, (n, X)) ** 3 * 0.2, r.uniform(0.05, 0.4, n)
    x = r.exponential(1.0, X) * (r.random(X) < 0.6)
    t = E + F @ x
    error = r.normal(0, 0.03, n)
    error[r.random(n) < 0.05] *= 6
    L = rho[seg] * t * (1 + error)
    suspect = r.random(n) < 0.1
    L[suspect] *= r.uniform(1, 3, suspect.sum())
    known = int(np.nonzero(~suspect)[0][0])
    seg[known], L[known] = S, 0.85 * t[known] * (1 + r.normal(0, 0.02))
    limits = np.tile([RHO_MIN, RHO_MAX], (n, 1)).astype(float)
    limits[known] = 0.85 * 0.95, 0.85 * 1.05
    T = tiles(np.zeros((4 * n, 6), np.float32), 4, np.tile(L[:, None], (1, 3)), seg, suspect, np.zeros((n, 3)), np.zeros((n, 3)), limits)
    return T, transport(np.tile(E[:, None], (1, 3)), F, X, 0, 0, (1, 1, 1)), x


def written_out(T, a, m, tol, g, limit):
    """The range again, by another library and straight from the equations:
    unscaled, one inequality at a time."""
    from scipy.optimize import linprog
    L, E, F, seg = T.radiance[:, 1], a.known[:, 1], a.response, T.segment
    n, X = F.shape
    paints = np.unique(seg)
    S = len(paints)
    w, slack = 1 / m.level, 1.0001 * m.slack
    A, b = [], []

    def at_most(value, s=(), x=0.0, e=None, u=None):
        v = np.zeros(S + X + 2 * n)
        for k, c in s:
            v[k] += c
        v[S:S + X] += x
        if e is not None:
            v[S + X:S + X + n] += e
        if u is not None:
            v[S + X + n:] += u
        A.append(v)
        b.append(value)

    one = np.eye(n)
    for k in range(n):
        p = int(np.searchsorted(paints, seg[k]))
        at_most(-E[k], s=[(p, -L[k])], x=F[k], e=-one[k])  # t - s L <= e
        if not T.suspect[k]:
            at_most(E[k], s=[(p, L[k])], x=-F[k], e=-one[k])  # s L - t <= e
        at_most(tol.knee * E[k], x=-tol.knee * F[k], e=one[k], u=-one[k])  # e - knee t <= u
        if T.known[k]:
            at_most(tol.measured * slack * E[k], x=-tol.measured * slack * F[k], e=one[k])
    at_most(tol.mean * slack * (w @ E), x=-tol.mean * slack * (w @ F), e=w)
    at_most(tol.tail * slack * (w @ E), x=-tol.tail * slack * (w @ F), u=w)
    bounds = [(1 / T.rho[seg == p, 1].min(), 1 / T.rho[seg == p, 0].max()) for p in paints] + [(0, limit)] * X + [(0, None)] * (2 * n)
    c = np.zeros(S + X + 2 * n)
    c[S:S + X] = g
    solve = lambda sign: sign * linprog(sign * c, np.array(A), np.array(b), bounds=bounds, method="highs").fun
    return solve(1), solve(-1)


def test_range_matches_the_equations():
    from scipy.sparse import csr_matrix
    for seed in range(25):
        r = np.random.default_rng(seed)
        T, a, x = random_room(r)
        X, tol = len(x), tolerance(0.05, 0.08, 0.012, 0.1)
        m = consistent_light(T, a, 1, np.full(X, 50.0), tol)
        estimate = m.simplest((csr_matrix(np.eye(X)), np.zeros(X), np.ones(X)))
        g = r.uniform(0, 1, X)
        lo, hi = m.extremes(g)[:2]
        lo2, hi2 = written_out(T, a, m, tol, g, 50.0)
        assert abs(lo - lo2) < 1e-6 * hi and abs(hi - hi2) < 1e-6 * hi, (seed, lo, lo2, hi, hi2)
        assert lo - 1e-9 <= g @ x <= hi + 1e-9, "the true light meets this tolerance, so the range must hold it"
        assert lo - 1e-6 * hi <= g @ estimate <= hi * (1 + 1e-6), "the estimate is consistent light"
        # Knowing some of the unknowns can only narrow the range, and leaves no trace.
        lo3, hi3 = m.extremes(g, [0, 2])[:2]
        assert lo3 >= lo - 1e-6 * hi and hi3 <= hi * (1 + 1e-6)
        assert np.allclose(m.extremes(g)[:2], (lo, hi), rtol=1e-6)


def test_no_light_fits_a_contradiction():
    """Two tiles of one paint, equal light, unequal radiance."""
    from scipy.sparse import csr_matrix
    n = 2
    T = tiles(np.zeros((8, 6), np.float32), 4, np.array([[0.1] * 3, [0.3] * 3]), np.zeros(n, int), np.zeros(n, bool), np.zeros((n, 3)), np.zeros((n, 3)))
    a = transport(np.full((n, 3), 0.4), np.zeros((n, 1)), 1, 0, 0, (1, 1, 1))
    m = consistent_light(T, a, 1, np.full(1, 50.0))
    edges = csr_matrix(np.eye(1)), np.zeros(1), np.ones(1)
    assert m.simplest(edges, budget=0.05) is None
    assert m.simplest(edges, budget=0.6) is not None


def test_a_capture_without_walls_knows_nothing():
    """Every tile has a paint of its own, so no tile can test what the others say."""
    n, at = 6, np.zeros((6, 3))
    T = tiles(np.zeros((4 * n, 6), np.float32), 4, np.full((n, 3), 0.2), np.arange(n), np.zeros(n, bool), at, at)
    a = transport(np.full((n, 3), 0.4), np.full((n, 6), 0.1), 6, 0, 0, (1, 1, 1))  # one patch per side of a box, no surface next to them
    tol = tile_accuracy(T, a, (np.zeros(3), np.ones(3)), {"p": np.full((1, 3), 0.5), "c": np.ones((1, 3))}, np.full(6, 50.0))
    assert tol.mean == 1, "an error of 100% on its own walls"


def wall(color_of, spacing=0.04):
    u, v = np.meshgrid(np.arange(0, 3, spacing), np.arange(0, 2, spacing))
    p = np.stack([u.ravel(), v.ravel(), np.zeros(u.size)], 1)
    return p, np.tile([0.0, 0.0, 1.0], (len(p), 1)), color_of(p)


def test_paint_not_light_cuts_segments():
    noise = np.random.default_rng(1).normal(1, 0.03, (3750, 3))
    gradient = lambda p: np.tile((0.1 + 0.2 * p[:, :1]), (1, 3)) * noise  # one paint, light grows sevenfold
    label = paint_segments(*wall(gradient), 0.04)
    assert np.bincount(label[label >= 0]).max() > 0.97 * len(label), "a gradient is one paint"
    stripes = lambda p: gradient(p) * np.where(p[:, :1] % 1.0 < 0.5, 1.0, 0.5)
    p, n, c = wall(stripes)
    label = paint_segments(p, n, c, 0.04)
    dark = p[:, 0] % 1.0 >= 0.5
    for k in np.unique(label[label >= 0]):
        share = dark[label == k].mean()
        assert min(share, 1 - share) < 0.02, "no segment spans two paints"


def test_unseen_cells():
    """A camera at the left looks at a wall in the middle of a box."""
    y, z = np.meshgrid(np.linspace(0.05, 0.95, 60), np.linspace(0.05, 0.95, 60))
    p = np.stack([np.full(y.size, 1.0), y.ravel(), z.ravel()], 1)
    view = {"p": p, "valid": np.ones(len(p), bool), "eye": np.array([0.05, 0.5, 0.5])}
    n = np.array([20, 10, 10])
    hidden = unseen_cells([view], (0, 0, 0), (2, 1, 1), n).reshape(n[::-1]).transpose(2, 1, 0)
    assert not hidden[5, 5, 5] and not hidden[9, 2:8, 2:8].any(), "up to the wall"
    assert hidden[12:].all(), "behind it"
    assert hidden[1, 0, 0], "beside the field of view"


def test_a_short_exposure_settles_what_clipped():
    """Two photos of a wall with a lamp in the middle, five times as bright as white. One clips there and shows it
    five centimetres in front of where the other sees it, which was taken with a short exposure."""
    y, x = np.meshgrid(np.arange(0, 1, 0.02), np.arange(0, 1, 0.02), indexing="ij")
    lamp = (np.abs(x - 0.5) < 0.2) & (np.abs(y - 0.5) < 0.2)
    view = {"n": np.broadcast_to([0.0, 0.0, 1.0], (*x.shape, 3)), "valid": np.ones(x.shape, bool), "flat": np.ones(x.shape, bool)}
    normal, short = ({**view, "p": np.stack([x, y, front * lamp], -1), "rgb": np.repeat(np.where(lamp, v, 0.5)[..., None], 3, -1), "short": v > 1} for v, front in ((1.0, 0.05), (5.0, 0.0)))
    middle = lambda g: (np.abs(g["p"][:, :2] - 0.5) < 0.15).all(1)
    alone, both = rebuild(settle([normal]), True), rebuild(settle([normal, short]), True)
    assert (alone["share"][middle(alone)] == 1).all() and np.allclose(alone["c"][middle(alone)], 1), "unknown how bright"
    assert (both["share"] == 0).all() and np.allclose(both["c"][middle(both)], 5), "the short exposure alone counts"
    assert np.allclose(both["c"][~(np.abs(both["p"][:, :2] - 0.5) < 0.25).all(1)], 0.5), "the wall is the same in both"
    assert (rebuild([normal, short], False)["share"] == 0).all(), "with full range nothing clips"


def test_tables_do_not_shine():
    """What clipped: a table with a crumb at its edge, a window, and a round lamp, whose top faces up as well."""
    x, y = (v.ravel() for v in np.meshgrid(np.arange(0, 0.4, 0.04), np.arange(0, 0.4, 0.04)))
    table, window = np.stack([x, 0 * x + 0.75, y], 1), np.stack([0 * x + 3, x + 1, y], 1)
    p = np.concatenate([table, [[0.45, 0.78, 0.2]], window, [[1.5, 2.0, 1.5], [1.5, 2.05, 1.5], [1.5, 1.95, 1.5]]])
    n = np.concatenate([np.tile([0, 1.0, 0], (100, 1)), [[1.0, 0, 0]], np.tile([-1.0, 0, 0], (100, 1)), np.tile([0, 1.0, 0], (3, 1))])
    flat = np.concatenate([np.ones(100, bool), [False], np.ones(100, bool), np.zeros(3, bool)])
    label, share = lamps({"p": p, "n": n, "probe": flat, "share": np.ones(len(p))}, 0.14)
    assert (label[:101] == -1).all() and (share[:101] == 0).all(), "the table and its crumb are no lamp"
    assert sorted({*label[101:201]} | {*label[201:]}) == [0, 1] and (share[101:] == 1).all(), "the window and the lamp are"


if __name__ == "__main__":
    for name, test in [(k, v) for k, v in globals().items() if k.startswith("test_")]:
        test()
        print("OK", name)
