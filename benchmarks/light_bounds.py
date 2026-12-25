#!/usr/bin/env python3
"""How bright or dark could an inserted object look, given what a capture shows?

A capture leaves light unknown: lamps that clipped, surfaces no photo covers,
space no photo looked into. But unknown light also falls on surfaces the
capture does show. For a diffuse visible tile k of a uniformly painted
surface w,

    s_w L_k = E_k + F_k x,      s_w = 1 / albedo in [1 / rho_max, 1 / rho_min],  x >= 0,

with L_k the captured radiance, E_k the light it receives from everything
known (irradiance / pi) and F_k its response to the unknown light x. In 1 /
albedo this is linear. An inserted object's appearance O + G x is linear too, so
the darkest and the brightest it can look are two linear programs. E, F, O
and G come from one simulation (tools/light_transport.cpp).

This module holds the pieces; light_aware.py runs the experiments and
light_report.py applies them to a capture of your own.
"""
import json
import subprocess
from dataclasses import dataclass, field

import highspy
import numpy as np

import common

LUM = np.array([0.2126, 0.7152, 0.0722])
RHO_MIN, RHO_MAX = 0.03, 0.95


# --------------------------------------------------------------------------
# The capture as probes: segments of uniform paint, tiles, unseen space
# --------------------------------------------------------------------------

@dataclass
class tiles:
    receivers: np.ndarray  # (tiles * per_tile, 6): positions and normals
    per_tile: int
    radiance: np.ndarray   # (tiles, 3)
    segment: np.ndarray    # (tiles,)
    suspect: np.ndarray    # may emit: only an inequality holds
    center: np.ndarray
    normal: np.ndarray


def axis_segments(p, n, spacing):
    """Connected patches of equal facing and offset, for rooms whose surfaces
    are axis-aligned. -1: neither flat nor large enough."""
    from scipy import ndimage
    axis = np.argmax(np.abs(n), 1)
    facing = axis * 2 + (n[np.arange(len(n)), axis] > 0)
    flat = np.abs(n[np.arange(len(n)), axis]) > 0.98
    label = np.full(len(p), -1)
    count = 0
    for f in range(6):
        idx = np.nonzero(flat & (facing == f))[0]
        if not len(idx):
            continue
        a = f // 2
        off = p[idx, a]
        order = np.argsort(off)
        group = np.empty(len(idx), int)
        group[order] = np.concatenate([[0], np.cumsum(np.diff(off[order]) > 0.75 * spacing)])
        b, c = [k for k in range(3) if k != a]
        for g in range(group.max() + 1):
            sel = idx[group == g]
            if len(sel) < 30:
                continue
            u = np.floor(p[sel][:, [b, c]] / (1.5 * spacing)).astype(int)
            u -= u.min(0) - 1
            grid = np.zeros(u.max(0) + 2, bool)
            grid[u[:, 0], u[:, 1]] = True
            comp, k = ndimage.label(grid, np.ones((3, 3)))
            lab = comp[u[:, 0], u[:, 1]]
            for j in range(1, k + 1):
                part = sel[lab == j]
                if len(part) >= 30:
                    label[part] = count
                    count += 1
    return label


def make_tiles(g, share, spacing, size=0.3, per_tile=4, seed=0, suspect_factor=3.0, segments=None):
    """Tiles of roughly size x size on every segment. share: per Gaussian, the
    part of its pixels that clipped."""
    rng = np.random.default_rng(seed)
    p, n, c = g["p"], g["n"], g["c"]
    seg = axis_segments(p, n, spacing) if segments is None else segments
    lum = c @ LUM
    limit = suspect_factor * np.median(lum)
    out = {k: [] for k in ("r", "L", "s", "sus", "c", "n")}
    ok = seg >= 0
    key = np.concatenate([seg[ok, None], np.floor(p[ok] / size + 1e-3).astype(int)], 1)
    uniq, inv, cnt = np.unique(key, axis=0, return_inverse=True, return_counts=True)
    inv = inv.ravel()
    members = np.split(np.nonzero(ok)[0][np.argsort(inv, kind="stable")], np.cumsum(cnt)[:-1])
    need = max(4, 0.25 * (size / spacing) ** 2)
    for t, m in enumerate(members):
        if len(m) < need:
            continue
        pick = rng.choice(m, per_tile, replace=len(m) < per_tile)
        normal = n[m].mean(0)
        normal /= np.linalg.norm(normal)
        out["r"].append(np.concatenate([p[pick] + 0.012 * normal, np.tile(normal, (per_tile, 1))], 1))
        out["L"].append(c[m].mean(0))
        out["s"].append(uniq[t, 0])
        out["sus"].append(share[m].mean() > 0 or lum[m].mean() > limit)
        out["c"].append(p[m].mean(0))
        out["n"].append(normal)
    return tiles(np.concatenate(out["r"]).astype(np.float32), per_tile, np.array(out["L"]), np.array(out["s"]),
                 np.array(out["sus"]), np.array(out["c"]), np.array(out["n"]))


def clusters(p, share, reach):
    """Connected clipped surfaces: one unknown each."""
    from scipy.spatial import cKDTree
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    label = np.full(len(p), -1, np.int32)
    idx = np.nonzero(share > 0)[0]
    if len(idx):
        pairs = cKDTree(p[idx]).query_pairs(reach, output_type="ndarray")
        m = coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(len(idx), len(idx)))
        label[idx] = connected_components(m, directed=False)[1]
    return label


class carver:
    """Which parts of space has some photo looked through?"""

    def __init__(self, lo, hi, fine=0.125):
        self.lo, self.fine = np.asarray(lo) - 2 * fine, fine
        self.shape = tuple(np.ceil((np.asarray(hi) + 2 * fine - self.lo) / fine).astype(int))

    def photo(self, eye, points):
        """Cells crossed by the rays from eye to the points it saw."""
        seen = np.zeros(self.shape, bool)
        d = points - eye
        length = np.linalg.norm(d, axis=1)
        for t in np.arange(0.5 * self.fine, length.max(), 0.5 * self.fine):
            on = t < length
            i = np.floor((eye + d[on] * (t / length[on])[:, None] - self.lo) / self.fine).astype(int)
            i = i[((i >= 0) & (i < self.shape)).all(1)]
            seen[i[:, 0], i[:, 1], i[:, 2]] = True
        return seen

    def unseen(self, seen, lo, hi, n):
        """Per cell of an n-grid over [lo, hi] (x fastest): is it unseen?"""
        i = [np.clip(np.floor((lo[a] + (np.arange(n[a]) + 0.5) * (hi[a] - lo[a]) / n[a] - self.lo[a]) / self.fine).astype(int),
                     0, self.shape[a] - 1) for a in range(3)]
        return ~seen[np.ix_(*i)].transpose(2, 1, 0).reshape(-1)


# --------------------------------------------------------------------------
# Simulation
# --------------------------------------------------------------------------

@dataclass
class transport:
    known: np.ndarray            # (rows, 3)
    response: np.ndarray         # (rows, unknowns) for tiles, (rows, 3, unknowns) for objects
    patches: int
    voxels: int
    clusters: int
    grid: tuple


def run_transport(field_xml, work, hull, cell, tiles_=None, scene_xml=None, rows=None, cluster=None, share=None,
                  unseen=None, refine=1, rays=1024, light_samples=64, spp=128, threads=4, seed=1, binary=None):
    """light_transport for tiles, for object pixels, or both."""
    binary = binary or str(common.ROOT / "build" / "light_transport")
    cmd = [binary, "--field", field_xml, "--hull", *hull[0], *hull[1], "--cell", cell, "--out", work / "lt", "--rays", rays,
           "--light-samples", light_samples, "--spp", spp, "--threads", threads, "--seed", seed]
    if tiles_ is not None:
        tiles_.receivers.astype("<f4").tofile(work / "recv_in.f32")
        cmd += ["--receivers", work / "recv_in.f32"]
    if rows is not None:
        rows.astype("<i4").tofile(work / "rows.i32")
        cmd += ["--scene", scene_xml, "--rows", work / "rows.i32"]
    if cluster is not None and cluster.max(initial=-1) >= 0:
        cluster.astype("<i4").tofile(work / "cluster.i32")
        share.astype("<f4").tofile(work / "share.f32")
        cmd += ["--clusters", work / "cluster.i32", "--shares", work / "share.f32"]
    if unseen is not None:
        unseen.astype("u1").tofile(work / "unseen.u8")
        cmd += ["--unseen", work / "unseen.u8", "--refine", refine]
    info = json.loads(subprocess.run([str(x) for x in cmd], check=True, capture_output=True, text=True).stdout)
    size = info["patches"] + info["voxels"] + info["clusters"]
    shape = (info["patches"], info["voxels"], info["clusters"], tuple(info["grid"]))
    a = b = None
    if tiles_ is not None:
        d = np.fromfile(work / "lt_recv.f32", "<f4").reshape(-1, 4 + size).astype(float)
        d = d.reshape(-1, tiles_.per_tile, 4 + size).mean(1)
        a = transport(d[:, :3], d[:, 4:], *shape)
    if rows is not None:
        d = np.fromfile(work / "lt_rows.f32", "<f4").reshape(-1, 5 + 3 * size).astype(float)
        b = transport(d[:, :3], d[:, 5:].reshape(len(d), size, 3).transpose(0, 2, 1), *shape)
    return a, b


# --------------------------------------------------------------------------
# The light consistent with the capture, and what it can do to an object
# --------------------------------------------------------------------------

class consistent_light:
    """The light (s, x) that explains the tiles, for one color channel.

    A tile's misfit is r_k = log(s_w L_k) - log(E_k + F_k x). Real tiles never
    fit exactly, and a few not at all (contact shadows, edges, a leak), so
    light counts as consistent if the *mean absolute* misfit is at most
    `accuracy` and no tile's exceeds `cap`; tiles that the simplest light
    misses by more are outliers and keep that misfit as their own cap. Both
    numbers come from the capture itself (tile_accuracy). For tiles that may
    emit, only r_k < 0 counts. There are more unknowns than tiles, so the
    light that fits best fits noise; two other questions have answers:

    simplest()    the light of least total variation that is consistent:
                  unseen walls continue the seen ones, lamps are few. The
                  estimate.
    extremes(g)   the least and the greatest g . x over all consistent light.
                  The certificate: no prior on what is hidden.

    Both are linear programs with r_k linearized around the current
    solution, and repeated a few times. rho: albedo range, one pair or one
    per tile (the tightest pair of a segment's tiles counts). limit: the
    largest unknown radiance considered at all; it matters only for light
    that no captured surface faces.
    """

    def __init__(self, T, a, channel, limit, accuracy=0.05, cap=np.inf, uniform_paint=True,
                 rho=(RHO_MIN, RHO_MAX), use=None, dark=1e-4):
        L, E, F = T.radiance[:, channel], a.known[:, channel], a.response
        k = (L > dark) if use is None else (use & (L > dark))
        self.index = np.nonzero(k)[0]
        self.L, self.E, self.F, self.suspect = L[k], E[k], F[k], T.suspect[k]
        seg = T.segment[k] if uniform_paint else np.arange(k.sum())
        _, self.seg = np.unique(seg, return_inverse=True)
        self.S, self.X, self.n = self.seg.max() + 1, F.shape[1], len(self.L)
        self.limit = np.broadcast_to(np.asarray(limit, float), (self.X,)).copy()
        r = np.broadcast_to(np.asarray(rho, float), (len(L), 2))[k]
        lo, hi = np.full(self.S, RHO_MIN), np.full(self.S, RHO_MAX)
        np.maximum.at(lo, self.seg, r[:, 0])
        np.minimum.at(hi, self.seg, r[:, 1])
        self.s_lo, self.s_hi = 1 / np.maximum(hi, lo), 1 / lo
        self.floor = 1e-3 * np.median(self.E) + 1e-9
        self.accuracy = accuracy
        self.cap = np.full(self.n, float(cap))
        # Start: the best fit, first with plain differences, then logarithms.
        total, s = np.maximum(self.E, 0.05 * np.median(self.E) + 1e-9), None
        for _ in range(3):
            h = self._build(total, s)
            z = self._run(h, self._cost(v=1.0), -1)
            s, total = z[:self.S], self._total(z)
        self.start = (s, total)
        self.best_misfit = self.misfit(z)
        # Noise can leave less room than expected, never less than the best fit.
        self.budget = max(accuracy, 1.02 * self.best_misfit)

    def residuals(self, T, a, channel, use):
        """|r_k| of the simplest light for other tiles of the same segments."""
        seg_of = dict(zip(T.segment[self.index], self.seg))
        k = np.array([i for i in np.nonzero(use)[0] if T.segment[i] in seg_of and T.radiance[i, channel] > 1e-4])
        s = self.s[[seg_of[T.segment[i]] for i in k]]
        r = np.log(s * T.radiance[k, channel] / np.maximum(a.known[k, channel] + a.response[k] @ self.x, self.floor))
        return np.where(T.suspect[k], np.maximum(-r, 0), np.abs(r))

    def _total(self, z):
        return np.maximum(self.E + self.F @ z[self.S:self.S + self.X], self.floor)

    def misfit(self, z):
        r = np.log(z[:self.S][self.seg] * self.L / self._total(z))
        return float(np.where(self.suspect, np.maximum(-r, 0), np.abs(r)).mean())

    def _cost(self, x=None, v=0.0):
        return np.concatenate([np.zeros(self.S), np.zeros(self.X) if x is None else np.asarray(x, float), np.full(self.n, v)])

    def _build(self, total, s0, budget=None, edges=None):
        """Variables s, x, |r| and, with edges (i, j, w) or (i, value, w),
        one bound per edge on w |x_i - x_j| or w |x_i - value|."""
        from scipy.sparse import coo_matrix, csr_matrix, eye, hstack, vstack
        n, m = self.n, 0 if edges is None else len(edges[1])
        d = 1 / total
        e = self.E * d
        slope = self.L * d
        if s0 is not None:  # log(s L / total) = log(s0 L / total) + s / s0 - 1, and likewise the total
            slope = 1 / s0[self.seg]
            e = e - np.log(s0[self.seg] * self.L * d)
        s = coo_matrix((slope, (np.arange(n), self.seg)), shape=(n, self.S)).tocsr()
        F = csr_matrix(self.F * d[:, None])
        I = eye(n, format="csr")
        eq = np.nonzero(~self.suspect)[0]
        zero = lambda r, c: csr_matrix((r, c))
        inf = highspy.kHighsInf
        A = [hstack([s, -F, I, zero(n, m)]), hstack([s[eq], -F[eq], -I[eq], zero(len(eq), m)]),
             hstack([zero(1, self.S + self.X), csr_matrix(np.ones((1, n))), zero(1, m)])]
        lower = [e, np.full(len(eq) + 1, -inf)]
        upper = [np.full(n, inf), e[eq], [inf if budget is None else budget * n]]
        if m:
            D, value, _ = edges
            J = eye(m, format="csr")
            A += [hstack([zero(m, self.S), D, zero(m, n), J]), hstack([zero(m, self.S), D, zero(m, n), -J])]
            lower += [value, np.full(m, -inf)]
            upper += [np.full(m, inf), value]
        A = vstack(A).tocsr()
        lp = highspy.HighsLp()
        lp.num_col_, lp.num_row_ = self.S + self.X + n + m, A.shape[0]
        lp.col_cost_ = np.zeros(lp.num_col_)
        lp.col_lower_ = np.concatenate([self.s_lo, np.zeros(self.X + n + m)])
        lp.col_upper_ = np.concatenate([self.s_hi, self.limit, np.full(n, inf) if budget is None else self.cap, np.full(m, inf)])
        lp.row_lower_, lp.row_upper_ = np.concatenate(lower), np.concatenate(upper)
        lp.a_matrix_.format_ = highspy.MatrixFormat.kRowwise
        lp.a_matrix_.start_, lp.a_matrix_.index_, lp.a_matrix_.value_ = A.indptr, A.indices, A.data
        h = highspy.Highs()
        h.setOptionValue("output_flag", False)
        h.setOptionValue("threads", 1)
        h.passModel(lp)
        return h

    def _run(self, h, cost, sign):
        h.changeObjectiveSense(highspy.ObjSense.kMinimize if sign < 0 else highspy.ObjSense.kMaximize)
        h.changeColsCost(len(cost), np.arange(len(cost), dtype=np.int32), cost)
        h.run()
        if h.getModelStatus() != highspy.HighsModelStatus.kOptimal:  # from scratch, if a warm start got stuck
            h.clearSolver()
            h.run()
        if h.getModelStatus() != highspy.HighsModelStatus.kOptimal:
            raise RuntimeError(f"linear program: {h.getModelStatus()}")
        return np.array(h.getSolution().col_value)

    def simplest(self, variation, passes=3, budget=None):
        """variation: (D, value, weight), rows of D x - value whose weighted
        absolute sum is minimized."""
        D, value, weight = variation
        s, total = self.start
        cap, self.cap = self.cap, np.full(self.n, np.inf)
        for _ in range(passes):
            h = self._build(total, s, budget or self.budget, (D, value, weight))
            z = self._run(h, np.concatenate([self._cost(), weight]), -1)
            s, total = z[:self.S], self._total(z)
        self.start = (s, total)
        self.s, self.x, self.simplest_misfit = s, z[self.S:self.S + self.X], self.misfit(z)
        r = np.log(s[self.seg] * self.L / total)
        self.cap = np.maximum(cap, 1.05 * np.where(self.suspect, np.maximum(-r, 0), np.abs(r)))
        return self.x

    def extremes(self, g, passes=2):
        out, self.extreme_s = [], []
        for sign in (-1, +1):
            s, total = self.start
            for _ in range(passes):
                h = self._build(total, s, self.budget)
                z = self._run(h, self._cost(x=g), sign)
                s, total = z[:self.S], self._total(z)
            out.append(z[self.S:self.S + self.X])
            self.extreme_s.append(s)
        return float(np.dot(g, out[0])), float(np.dot(g, out[1])), out[0], out[1]


def tile_accuracy(T, a, hull, g, limit, channel=1, folds=2, seed=0, **kw):
    """How well light explains tiles it was not fitted to: the simplest light
    is found from half of the tiles and tested on the other half, at several
    budgets. Returns the smallest mean misfit on the held-out tiles and the
    98th percentile there. The true light does at least as well as that, so
    these are safe values for `accuracy` and `cap`."""
    fold = np.random.default_rng(seed).permutation(len(T.segment)) % folds
    V = variation(a, hull, g, channel)
    held = {}
    for f in range(folds):
        m = consistent_light(T, a, channel, limit, accuracy=0.0, use=fold != f, **kw)
        start = m.start
        for factor in (1.15, 1.6, 2.5, 4.0):
            m.start = start
            m.simplest(V, passes=2, budget=max(factor * m.best_misfit, 0.004 * factor))
            held.setdefault(factor, []).append(m.residuals(T, a, channel, fold == f))
    pooled = {k: np.concatenate(v) for k, v in held.items()}
    best = min(pooled, key=lambda k: pooled[k].mean())
    return float(pooled[best].mean()), float(np.percentile(pooled[best], 98))


def variation(a, hull, g, channel):
    """Total variation of the unknown light: between neighbouring hull patches,
    between a patch and the captured surface in and next to it, and, for
    unseen space, against darkness (a lamp there has dark surroundings)."""
    from scipy.sparse import coo_matrix
    lo, hi = hull
    n = np.array(a.grid)
    size = (hi - lo) / n
    c = g["c"][:, channel] * 1.0
    rows, cols, vals, value, weight = [], [], [], [], []
    count = 0

    def edge(i, j, w, v=0.0):
        nonlocal count
        rows.append(count), cols.append(i), vals.append(1.0)
        if j is not None:
            rows.append(count), cols.append(j), vals.append(-1.0)
        value.append(v), weight.append(w)
        count += 1

    offset = 0
    used = a.response.sum(0) > 1e-9
    for f in range(6):
        ax = f // 2
        b, d = (ax + 1) % 3, (ax + 2) % 3
        near = np.abs(g["p"][:, ax] - (hi if f % 2 else lo)[ax]) < 0.25
        q = np.clip(((g["p"][near][:, [b, d]] - lo[[b, d]]) / size[[b, d]]).astype(int), 0, n[[b, d]] - 1)
        idx = q[:, 1] * n[b] + q[:, 0]
        cnt = np.bincount(idx, minlength=n[b] * n[d])
        mean = np.bincount(idx, c[near], minlength=n[b] * n[d]) / np.maximum(cnt, 1)
        known = cnt > 3
        for v in range(n[d]):
            for u in range(n[b]):
                i = v * n[b] + u
                if not used[offset + i]:
                    continue
                if known[i]:
                    edge(offset + i, None, 1.0, mean[i])
                for du, dv in ((1, 0), (0, 1), (-1, 0), (0, -1)):
                    uu, vv = u + du, v + dv
                    if not (0 <= uu < n[b] and 0 <= vv < n[d]):
                        continue
                    k = vv * n[b] + uu
                    if used[offset + k]:
                        if du + dv > 0:
                            edge(offset + i, offset + k, 1.0)
                    elif known[k]:
                        edge(offset + i, None, 1.0, mean[k])
        offset += n[b] * n[d]
    for v in range(a.voxels):
        if used[offset + v]:
            edge(offset + v, None, 4.0 * size.mean())
    offset += a.voxels
    for k in range(a.clusters):  # excess radiance of clipped surfaces: nothing to compare with, almost free
        edge(offset + k, None, 0.05)
    D = coo_matrix((vals, (rows, cols)), shape=(count, a.response.shape[1])).tocsr()
    return D, np.array(value), np.array(weight)
