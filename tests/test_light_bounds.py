#!/usr/bin/env python3
"""Tests of benchmarks/light_bounds.py. Needs numpy, scipy and highspy.

    python3 tests/test_light_bounds.py
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "benchmarks"))
from light_bounds import (RHO_MAX, RHO_MIN, SHEET, consistent_light, floor_receivers, hull_receivers, lamps, misfit, paint_segments,  # noqa: E402
                          standard_error, tile_accuracy, tiles, tolerance, transport, unseen_cells, variation, with_paper)
from light_report import rebuild, settle, white_cube  # noqa: E402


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
    for j, known, response in zip(*(a.floor or ((), (), ()))):  # the floor sends no more than it gets
        at_most(RHO_MAX * known[1], x=np.eye(X)[j] - RHO_MAX * response)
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
        if seed % 2:  # two of the unknowns are unseen parts of the floor
            floor, gets = np.array([1, 3]), r.uniform(0, 0.1, (2, X))
            known = np.maximum(r.uniform(1.0, 1.5, 2) * x[floor] / RHO_MAX - gets @ x, 0.01)
            a.floor = floor, np.tile(known[:, None], (1, 3)), gets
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


def test_the_unseen_floor_does_not_shine():
    """The wall of a room looks at the floor, which no photo shows, and the sheet of paper at the ceiling, which none shows either. The floor cannot be
    brighter than white paint in the light from the ceiling, and that the sheet knows. Also which patches are the floor."""
    T = tiles(np.zeros((8, 6), np.float32), 4, np.array([[1e-9] * 3, [0.85] * 3]), np.arange(2), np.zeros(2, bool), np.zeros((2, 3)), np.zeros((2, 3)), np.array([[RHO_MIN, RHO_MAX], [0.81, 0.89]]))
    F = np.array([[0.0, 0.0], [0.0, 0.5]])  # the unknowns: floor, ceiling. The sheet gets half of the ceiling's light
    for floor, most in ((None, 200), ((np.array([0]), np.zeros((1, 3)), np.array([[0.0, 0.5]])), 1.1 * 1.05 * RHO_MAX)):
        m = consistent_light(T, transport(np.full((2, 3), 1e-6), F, 2, 0, 0, (1, 1, 1), floor), 1, np.full(2, 200.0), tolerance(1.0, measured=0.1), use=T.known)
        m.simplest(variation_of(2))
        assert 0.9 * most < m.extremes([1.0, 0.0])[1] < 1.02 * most, (floor, m.extremes([1.0, 0.0])[:2])
    hull, grid = (np.array([0, -0.02, 0]), np.array([3.0, 2.5, 1.8])), (5, 4, 3)
    patches, r = floor_receivers(hull, grid)
    every = hull_receivers(hull, grid)
    below = np.nonzero((every.receivers.reshape(-1, 4, 6)[:, :, 1] < 0).all(1))[0]
    assert (patches == below).all() and len(patches) == 15, "the patches of the lower side"
    r, e = r.receivers.reshape(-1, 4, 6), every.receivers.reshape(-1, 4, 6)[patches]
    assert np.allclose(r[..., 3:], (0, 1, 0)) and np.allclose(r[..., 1], 0.12) and np.allclose(r[..., [0, 2]], e[..., [0, 2]]), "face up, a little above"


def variation_of(n):
    from scipy.sparse import csr_matrix
    return csr_matrix(np.eye(n)), np.zeros(n), np.ones(n)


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


def test_the_true_light_is_judged_like_any_other():
    """misfit() counts the errors of a given light as the programs do: with the best albedo for every paint, and those of tiles
    that may emit only where they are too dark."""
    for seed in range(10):
        r = np.random.default_rng(seed)
        T, a, x = random_room(r)
        t = a.known[:, 1] + a.response @ x
        e, L, ordinary = misfit(T, t), T.radiance[:, 1], ~T.known
        albedos, least = np.geomspace(RHO_MIN, RHO_MAX, 4000), 0.0
        for w in np.unique(T.segment[ordinary]):
            k = ordinary & (T.segment == w)
            off = L[k] / t[k] / albedos[:, None] - 1
            least += np.where(T.suspect[k], np.maximum(-off, 0), np.abs(off)).sum(1).min()
        assert len(e) == ordinary.sum() and abs(e.sum() - least) < 2e-3 * ordinary.sum() and e.sum() < least + 1e-9, (seed, e.sum(), least)


def test_neighbours_share_their_errors():
    """A wall with posters: what hangs there makes whole blocks of it darker or brighter, and there is a hidden lamp for every
    block that could explain it. Single tiles are predicted well by their neighbours, whole blocks are not."""
    r = np.random.default_rng(3)
    block = np.repeat(np.arange(24), 9)
    at = np.stack([block % 6 + r.uniform(0.02, 0.98, len(block)), block // 6 + r.uniform(0.02, 0.98, len(block)), np.zeros(len(block))], 1)
    L = 0.5 * np.exp(r.normal(0, 0.2, 24))[block] * np.exp(r.normal(0, 0.01, len(block)))
    n = len(block)
    T = tiles(np.zeros((4 * n, 6), np.float32), 4, np.tile(L[:, None], (1, 3)), np.zeros(n, int), np.zeros(n, bool), at, np.tile([0.0, 0, 1], (n, 1)))
    a = transport(np.full((n, 3), 0.5), np.concatenate([np.zeros((n, 6)), np.eye(24)[block]], 1), 6, 24, 0, (1, 1, 1))  # the patches light nothing
    hull, nothing_near = (np.zeros(3), np.ones(3)), {"p": np.full((1, 3), 0.5), "c": np.ones((1, 3))}
    single, whole = (tile_accuracy(T, a, hull, nothing_near, np.full(30, 50.0), block=b).mean for b in (0, 1.0))
    assert single < 0.03 and whole > 0.1, (single, whole)


def test_errors_are_counted_per_wall():
    """The tiles of a wall err together: ten copies of a value on a wall say no more than one."""
    v = np.random.default_rng(3).normal(0.2, 1.0, 40)
    alone = np.std(v, ddof=1) / np.sqrt(40)
    assert np.isclose(standard_error(v, np.arange(40)), alone)
    assert np.isclose(standard_error(np.repeat(v, 10), np.repeat(np.arange(40), 10)), alone)


def box(r, light, uneven):
    """20 walls of 20 tiles in a box whose six sides, dark next to what was not seen, may send light. uneven: how much the
    paint of a wall changes along it, which light can explain as well."""
    walls, along = np.repeat(np.arange(20), 20), np.tile(np.linspace(0, 1, 20), 20)
    of_wall = lambda low, high, *more: r.uniform(low, high, (20, *more))[walls]
    F = 0.3 * (of_wall(0, 1, 6) * (1 - along[:, None]) + of_wall(0, 1, 6) * along[:, None])
    E = of_wall(0.2, 0.6) * (1 - along) + of_wall(0.2, 0.6) * along
    L = of_wall(0.3, 0.8) * (E + F @ np.array(light, float)) * (1 + r.normal(0, uneven, 20)[walls] * (along - 0.5)) * (1 + r.normal(0, 0.03, 400))
    T = tiles(np.zeros((1600, 6), np.float32), 4, np.tile(L[:, None], (1, 3)), walls, np.zeros(400, bool), np.zeros((400, 3)), np.zeros((400, 3)))
    sides = np.concatenate([np.insert(r.uniform(0.2, 0.8, (8, 2)), k // 2, k % 2, 1) for k in range(6)])
    return T, transport(np.tile(E[:, None], (1, 3)), F, 6, 0, 0, (1, 1, 1)), (np.zeros(3), np.ones(3)), {"p": sides, "c": np.zeros((48, 3))}, np.full(6, 50.0)


def test_simple_light_where_the_walls_cannot_tell():
    """Uneven paint can look like light. If light that explains it predicts other tiles better by chance only, the estimate
    does without it. Where the walls do tell of light it stays, and the range is the same in any case."""
    found = {}
    for name, light, uneven in (("light", [0, 0, 2.0, 0, 0, 0], 0.0), ("none", [0] * 6, 0.5)):
        found[name] = []
        for seed in range(5):
            T, a, hull, g, limit = box(np.random.default_rng(seed), light, uneven)
            out = []
            for simpler in (0.0, 1.0):
                m = consistent_light(T, a, 1, limit, tile_accuracy(T, a, hull, g, limit, simpler=simpler))
                x = m.estimate(variation(a, hull, g, 1))
                out.append((x.sum(), m.extremes(np.ones(6))[:2]))
            (best, range0), (simple, range1) = out
            assert np.allclose(range0, range1, rtol=1e-6) and simple <= best + 1e-6, (name, seed, out)
            found[name].append((best, simple))
    light, none = np.array(found["light"]), np.array(found["none"])
    assert np.allclose(light[:, 0], light[:, 1]) and (light > 1.5).all(), light
    assert none[:, 0].max() > 1 and none[:, 1].max() < 0.01, none


def test_the_estimate_shows_the_sheet_as_it_is():
    """The sheet of paper is a measurement: under the estimate it has its color, with the albedo that it should have. Where the light
    that is known is already too much for it, the estimate comes as close as 2%, 4%, 8%, ... allow."""
    from dataclasses import replace
    from scipy.sparse import csr_matrix
    for seed in range(12):
        r = np.random.default_rng(seed)
        T, a, x = random_room(r)
        k, tol, limit = int(np.nonzero(T.known)[0][0]), tolerance(0.06, 0.12, 0.02, 0.12, 0.03, 0.05), np.full(len(x), 50.0)
        edges = csr_matrix(np.eye(len(x))), np.zeros(len(x)), np.ones(len(x))
        shows = lambda m, a: 0.85 * (a.known[k, 1] + a.response[k] @ m.estimate(edges)) / T.radiance[k, 1]
        m = consistent_light(T, a, 1, limit, tol)
        assert abs(shows(m, a) - 1) < SHEET + 1e-6, seed
        lo, hi = m.extremes(a.response[k])[:2]
        assert lo - 1e-9 <= a.response[k] @ m.x <= hi + 1e-9, "the light that predicts best stays within the range"
        known = a.known + (a.response @ x)[:, None]  # no light is hidden
        known[k] = T.radiance[k] / 0.85 * 1.03
        everything = replace(a, known=known)
        m = consistent_light(T, everything, 1, limit, tol)
        assert 1.03 - 1e-6 < shows(m, everything) < 1 + 4 * SHEET + 1e-6 and m.slack == 1, seed


def wall(color_of, spacing=0.04):
    u, v = np.meshgrid(np.arange(0, 3, spacing), np.arange(0, 2, spacing))
    p = np.stack([u.ravel(), v.ravel(), np.zeros(u.size)], 1)
    return p, np.tile([0.0, 0.0, 1.0], (len(p), 1)), color_of(p)


def test_lamps_have_one_color():
    """The walls of each channel have noise of their own. Alone, each finds other lamps; linked, all find the same ones in one color."""
    from dataclasses import replace
    import light_bounds
    n_edges, before = lambda a: a.response.shape[1], light_bounds.variation
    from scipy.sparse import eye
    light_bounds.variation = lambda a, hull, g, c: (eye(n_edges(a), format="csr"), np.zeros(n_edges(a)), np.ones(n_edges(a)))
    color, stray, alone = np.array([1.4, 1.0, 0.6]), [], []
    try:
        for seed in range(12):
            r = np.random.default_rng(seed)
            T, a, x = random_room(r)
            paint = T.radiance[:, 1] / (a.known[:, 1] + a.response @ x)
            seen = paint[:, None] * (a.known + np.outer(a.response @ x, color)) * (1 + r.normal(0, 0.03, a.known.shape))
            tol, limit, T = tolerance(0.06, 0.12, 0.02, 0.12), np.full(n_edges(a), 100.0), replace(T, radiance=seen)
            X, _ = light_bounds.in_color(T, a, None, None, limit, tol)
            green = consistent_light(T, a, 1, limit, tol).estimate(light_bounds.variation(a, None, None, 1))
            assert np.allclose(X[1], green), "linking the others changed the green channel"
            for c in (0, 2):
                single = consistent_light(T, a, c, limit, tol).estimate(light_bounds.variation(a, None, None, c))
                for y, out in ((X[c], stray), (single, alone)):
                    if X[1].sum() > 0 and y.sum() > 0:
                        out.append(np.abs(y / y.sum() - X[1] / X[1].sum()).sum() / 2)  # the part of the light that shines elsewhere than in green
    finally:
        light_bounds.variation = before
    assert np.mean(stray) < 0.5 * np.mean(alone), f"{np.mean(stray):.3f} of the light has another place than in green, {np.mean(alone):.3f} without the link"
    print(f"light in other places than in green: {100 * np.mean(stray):.0f}% with the link, {100 * np.mean(alone):.0f}% without")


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
    """What clipped: a table with a crumb at its edge, a window, and a round lamp, whose top faces up as well. The table is rough:
    only a fifth of it is flat enough to have a normal."""
    x, y = (v.ravel() for v in np.meshgrid(np.arange(0, 0.4, 0.04), np.arange(0, 0.4, 0.04)))
    table, window = np.stack([x, 0 * x + 0.75, y], 1), np.stack([0 * x + 3, x + 1, y], 1)
    p = np.concatenate([table, [[0.45, 0.78, 0.2]], window, [[1.5, 2.0, 1.5], [1.5, 2.05, 1.5], [1.5, 1.95, 1.5]]])
    n = np.concatenate([np.tile([0, 1.0, 0], (100, 1)), [[1.0, 0, 0]], np.tile([-1.0, 0, 0], (100, 1)), np.tile([0, 1.0, 0], (3, 1))])
    flat = np.concatenate([np.arange(100) % 5 == 0, [False], np.ones(100, bool), np.zeros(3, bool)])
    label, share = lamps({"p": p, "n": n, "probe": flat, "share": np.ones(len(p))}, 0.14)
    assert (label[:101] == -1).all() and (share[:101] == 0).all(), "the table and its crumb are no lamp"
    assert sorted({*label[101:201]} | {*label[201:]}) == [0, 1] and (share[101:] == 1).all(), "the window and the lamp are"


def test_bright_spots_face_where_they_lie():
    """Spots that clipped and have no normal of their own: a cup on a table, the top of a desk of which nothing is flat enough to have
    one, a bulb below the ceiling, and a round lamp in the open."""
    u, v = (q.ravel() for q in np.meshgrid(np.arange(0, 0.8, 0.04), np.arange(0, 0.8, 0.04)))
    level = lambda x, height: np.stack([u + x, 0 * u + height, v], 1)
    ball = lambda x, y, z: np.array([(x, y, z), (x, y + 0.04, z), (x + 0.04, y, z), (x, y, z + 0.04)])
    parts = [(level(0, 0.75), 1, True, 0), (ball(0.4, 0.8, 0.4), 1, False, 1), (level(2, 0.9), 1, False, 1),
             (level(4, 2.6), -1, True, 0), (ball(4.4, 2.5, 0.4), 1, False, 1), (ball(6, 1.5, 0.4), 1, False, 1)]
    g = {"p": np.concatenate([q for q, *_ in parts]), "n": np.concatenate([np.tile([0.0, up, 0.0], (len(q), 1)) for q, up, *_ in parts])}
    g["probe"], g["share"] = (np.concatenate([np.full(len(q), kind[k]) for q, *kind in parts]) for k in (1, 2))
    of = np.repeat(np.arange(len(parts)), [len(q) for q, *_ in parts])
    label = lamps(g, 0.14, eyes=[(3, 1.5, 3), (1, 1.6, 2)])[0]
    found = [sorted({*label[of == k].tolist()}) for k in range(6)]
    assert found == [[-1], [-1], [-1], [-1], [0], [1]], f"the bulb and the round lamp, neither the cup nor the desk: {found}"
    label = lamps(g, 0.14, eyes=[(3, 0.5, 3), (1, 0.4, 2)])[0]
    assert (label[of == 2] >= 0).all(), "seen from below, the desk is a light in the ceiling"


def test_a_folded_sheet_tells_where_light_comes_from():
    """Hidden light from above and from four sides, and a cube without its lower face. A flat sheet of paper hardly notices light from
    the sides. The halves of a folded one, photographed twice, tell how much there is from each."""
    from scipy.sparse import csr_matrix
    around = np.array([(1.0, 0, 0), (0, 0, 1), (-1, 0, 0), (0, 0, -1)])
    to_light = np.concatenate([[(0, 1.0, 0)], (around + (0, 0.15, 0)) / np.linalg.norm((1, 0.15))])
    light, arrives = np.array([1.0, 2.0, 0.2, 0.1, 0.4]), lambda normal: 0.3 * np.maximum(np.asarray(normal) @ to_light.T, 0)
    cube = white_cube(np.zeros(3), 0.1, standing=True)
    assert len(cube.segment) == 5 and cube.normal[:, 1].min() > -0.5 and len(white_cube(np.zeros(3), 0.1).segment) == 6
    G, ranges = arrives(cube.normal).mean(0), []
    dark = tiles(np.zeros((4, 6), np.float32), 4, np.full((1, 3), 1e-9), np.zeros(1, int), np.zeros(1, bool), np.zeros((1, 3)), np.array([[0, -1.0, 0]]))
    for facing in (None, around):
        normal = np.array([[0, 1.0, 0]]) if facing is None else (around + (0, 1, 0)) * 0.5 ** 0.5
        color = np.repeat(0.85 * (arrives(normal) @ light)[:, None], 3, 1)
        T = with_paper(dark, color[0] if facing is None else color, (1.0, 0.75, 2.0), facing)
        assert np.allclose(T.normal[1:], normal) and T.known.tolist() == [False] + [True] * len(normal) and len(set(T.segment[1:])) == 1
        points = T.receivers.reshape(-1, 4, 6)[1:]
        assert np.allclose(((points[..., :3] - T.center[1:, None]) * normal[:, None]).sum(-1), 0.012, atol=1e-6), "the points lie on the paper"
        assert np.allclose(T.center[1:].mean(0), (1.0, 0.75 + (facing is not None) * 0.25 * 0.297 * 0.5 ** 0.5, 2.0)), "the paper where it should"
        a = transport(np.full((len(T.known), 3), 1e-6), arrives(T.normal), 5, 0, 0, (1, 1, 1))
        m = consistent_light(T, a, 1, np.full(5, 200.0), tolerance(1.0, measured=0.1), use=T.known)
        m.simplest((csr_matrix(np.eye(5)), np.zeros(5), np.ones(5)))
        lo, hi = m.extremes(G)[:2]
        assert lo < G @ light < hi
        ranges.append(hi / lo)
    assert ranges[1] < 3 and ranges[0] > 3 * ranges[1], ranges


if __name__ == "__main__":
    for name, test in [(k, v) for k, v in globals().items() if k.startswith("test_")]:
        test()
        print("OK", name)
