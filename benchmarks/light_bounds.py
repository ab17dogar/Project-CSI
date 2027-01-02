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

What faces up reflects light but does not emit any: clipped tables are no lamps
(lamps), and an unseen part of the floor sends at most 95% of the light that
reaches it, which is linear in x again (transport.floor). Sunlight that falls on
it directly would break this.

Paint and light trade off: walls ten times darker under ten times the light
look the same. One surface of known albedo settles that, and a sheet of white
paper is enough (with_paper).

This module holds the pieces; light_aware.py runs the experiments and
light_report.py applies them to a capture of your own.
"""
import json
import subprocess
from dataclasses import dataclass, replace

import highspy
import numpy as np

import common
from capture_rooms import write_ply
from capture_views import BINARY, photograph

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
    rho: np.ndarray = None  # (tiles, 2): albedo range; None: any paint

    def __post_init__(self):
        if self.rho is None:
            self.rho = np.tile([RHO_MIN, RHO_MAX], (len(self.segment), 1))
        self.known = self.rho[:, 1] < 1.5 * self.rho[:, 0]

    def only(self, k):
        """Some of them."""
        return tiles(self.receivers.reshape(-1, self.per_tile, 6)[k].reshape(-1, 6), self.per_tile,
                     *(v[k] for v in (self.radiance, self.segment, self.suspect, self.center, self.normal, self.rho)))


def half_sheet(facing, width=0.21, half=0.1485):
    """A sheet of A4, folded in the middle, stands like a roof of 45 degrees. Four points on the half that faces this (horizontal)
    way, relative to the middle of the sheet on the ground, and its normal."""
    up, out = np.array([0.0, 1.0, 0.0]), np.asarray(facing, float)
    along, s, t = np.cross(up, out), np.array([0.25, 0.75, 0.25, 0.75])[:, None] * half, np.array([-0.25, -0.25, 0.25, 0.25])[:, None] * width
    return (s * out + (half - s) * up) * 0.5 ** 0.5 + t * along, (out + up) * 0.5 ** 0.5


def with_paper(T, radiance, center, facing=None, size=(0.21, 0.297), albedo=0.85, tolerance=0.05):
    """T and one more tile: a sheet of white paper lying at `center`, whose
    radiance one extra photo shows. Or, with the directions `facing`, as many
    halves of a sheet that is folded across its longer side (half_sheet), and
    the radiance of each."""
    up, n = np.array([0.0, 1.0, 0.0]), T.per_tile
    if facing is None:
        u, v = np.meshgrid((np.arange(2) - 0.5) * 0.5, (np.arange(n // 2) + 0.5) / (n // 2) - 0.5)
        faces, radiance = [(np.stack([u.ravel() * size[0], np.zeros(u.size), v.ravel() * size[1]], 1), up)], [radiance]
    else:
        faces = [half_sheet(f, size[0], size[1] / 2) for f in facing]
    r = np.concatenate([np.concatenate([center + p + 0.012 * normal, np.tile(normal, (len(p), 1))], 1) for p, normal in faces]).astype(np.float32)
    add, k = lambda a, b: np.concatenate([a, np.asarray(b)]), len(faces)
    return tiles(np.concatenate([T.receivers, r]), n, add(T.radiance, radiance), add(T.segment, np.full(k, T.segment.max() + 1)), add(T.suspect, np.zeros(k, bool)),
                 add(T.center, [center + p.mean(0) for p, _ in faces]), add(T.normal, [normal for _, normal in faces]),
                 add(T.rho, np.tile((albedo * (1 - tolerance), albedo * (1 + tolerance)), (k, 1))))


def paint_segments(p, n, c, spacing, step=0.10, smooth=4, sigma=0.15, smallest=30):
    """Connected surfaces of one paint: neighbouring Gaussians that lie in one
    plane and whose radiance is alike. Light changes gradually along a wall,
    paint does not; where a shadow has a sharp edge a segment is cut without
    need, which costs information but no correctness. Noise is smoothed
    first, across nothing that looks like an edge. Paints that differ by less
    than about a third can still merge, above all where light changes quickly
    as well; what that costs shows up in tile_accuracy. -1: too small."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    i, j = cKDTree(p).query_pairs(1.6 * spacing, output_type="ndarray").T
    flat = ((n[i] * n[j]).sum(1) > 0.97) & (np.abs(((p[j] - p[i]) * n[i]).sum(1)) < 0.35 * spacing)
    i, j = i[flat], j[flat]
    v = np.log(c + 0.02 * np.median(c @ LUM) + 1e-9)
    size = len(p)
    for _ in range(smooth):
        w = np.exp(-0.5 * (np.abs(v[i] - v[j]).max(1) / sigma) ** 2)
        total = 1 + np.bincount(i, w, size) + np.bincount(j, w, size)
        v = np.stack([(v[:, k] + np.bincount(i, w * v[j, k], size) + np.bincount(j, w * v[i, k], size)) / total for k in range(3)], 1)
    alike = np.abs(v[i] - v[j]).max(1) < step
    label = connected_components(coo_matrix((np.ones(alike.sum()), (i[alike], j[alike])), shape=(size, size)), directed=False)[1]
    count = np.bincount(label)
    new = np.where(count >= smallest, np.cumsum(count >= smallest) - 1, -1)
    return new[label]


class no_surfaces(ValueError):
    """The capture shows no flat surface that could serve as a probe."""


def make_tiles(g, share, spacing, size=0.3, per_tile=4, seed=0, suspect_factor=3.0, most=900):
    """Tiles of roughly size x size on every segment, a random `most` of them.
    share: per Gaussian, the part of its pixels that clipped."""
    rng = np.random.default_rng(seed)
    p, n, c = g["p"], g["n"], g["c"]
    seg = paint_segments(p, n, c, spacing)
    lum = c @ LUM
    limit = suspect_factor * np.median(lum)
    out = {k: [] for k in ("r", "L", "s", "sus", "c", "n")}
    ok = seg >= 0
    key = np.concatenate([seg[ok, None], np.floor(p[ok] / size + 1e-3).astype(int)], 1)
    uniq, inv, cnt = np.unique(key, axis=0, return_inverse=True, return_counts=True)
    inv = inv.ravel()
    members = np.split(np.nonzero(ok)[0][np.argsort(inv, kind="stable")], np.cumsum(cnt)[:-1])
    need = max(4, 0.25 * (size / spacing) ** 2)
    large = np.array([t for t, m in enumerate(members) if len(m) >= need])
    if len(large) > most:
        large = np.sort(rng.permutation(large)[:most])
    for t in large:
        m = members[t]
        normal = n[m].mean(0)
        if np.linalg.norm(normal) < 0.98:  # curved
            continue
        pick = rng.choice(m, per_tile, replace=len(m) < per_tile)
        normal /= np.linalg.norm(normal)
        out["r"].append(np.concatenate([p[pick] + 0.012 * normal, np.tile(normal, (per_tile, 1))], 1))
        out["L"].append(c[m].mean(0))
        out["s"].append(uniq[t, 0])
        out["sus"].append(share[m].mean() > 0 or lum[m].mean() > limit)
        out["c"].append(p[m].mean(0))
        out["n"].append(normal)
    if not out["r"]:
        raise no_surfaces("the capture has no flat surface to use as a light probe")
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


def lamps(g, reach, eyes=None):
    """The clusters that may be lamps: per Gaussian, which one, and the part of its pixels that clipped. Those that
    mostly face up, such as tables and floors, are left out: they reflect light but emit none. g["probe"], if it is
    there, says which Gaussians have a normal. Only these can tell, and of a rough table they are few. A cluster
    without any, such as a bright spot on a table, faces where the surface does on which it lies (lies_on_top)."""
    label = clusters(g["p"], g["share"], reach)
    on = label >= 0
    if on.any():
        tells, n = on & g.get("probe", True), label.max() + 1
        votes = np.bincount(label[tells], minlength=n)
        up = np.bincount(label[tells], g["n"][tells, 1] > 0.9, n) > 0.5 * votes
        if (votes == 0).any():
            up[votes == 0] = lies_on_top(g, label, np.nonzero(votes == 0)[0], eyes)
        label[on] = np.where(up, -1, np.cumsum(~up) - 1)[label[on]]
    return label, np.where(label >= 0, g["share"], 0)


def lies_on_top(g, label, which, eyes=None, near=0.15, patch=0.10):
    """Which of these clusters, without normals of their own, lie on something that faces up? The normals around them tell, or,
    if these do not face up or are missing, too, the plane through everything captured there, if it is level and the photos
    look down on it."""
    from scipy.spatial import cKDTree
    probe, out = np.nonzero(g["probe"])[0], np.zeros(len(which), bool)
    trees = [(cKDTree(g["p"][k]), k, r) for k, r in ((probe, near), (np.arange(len(g["p"])), patch)) if len(k)]
    for j, c in enumerate(which):
        p = g["p"][label == c]
        for tree, k, r in trees:
            around = k[np.unique(np.concatenate(tree.query_ball_point(p, r)).astype(int))]
            if k is probe:
                out[j] |= len(around) > 0 and (g["n"][around, 1] > 0.9).mean() > 0.5
            elif len(around) >= 8 and eyes is not None:
                q = g["p"][around]
                w, V = np.linalg.eigh(np.cov(q.T))
                out[j] |= w[0] < 0.15 * w[1] and abs(V[1, 0]) > 0.9 and (np.asarray(eyes)[:, 1] > q[:, 1].mean()).mean() > 0.5
    return out


def unseen_cells(views, lo, hi, n):
    """Per cell of an n-grid over [lo, hi] (x fastest): could something hide
    there? Not where a camera ray passed, nor where it ended: the cell of a
    captured surface counts as seen up to that surface."""
    lo, size = np.asarray(lo, float), (np.asarray(hi, float) - lo) / n
    seen = np.zeros(n, bool)
    step = 0.4 * size.min()
    for v in views:
        points = v["p"][v["valid"]]
        d = points - v["eye"]
        length = np.linalg.norm(d, axis=1)
        order = np.argsort(-length)  # rays that end drop out from the back
        d, length, points = d[order] / length[order, None], length[order], points[order]
        for t in np.append(np.arange(0.0, length[0], step), np.inf):
            k = np.searchsorted(-length, -t) if np.isfinite(t) else len(length)
            x = v["eye"] + t * d[:k] if np.isfinite(t) else points
            c = np.floor((x - lo) / size).astype(int)
            c = c[((c >= 0) & (c < n)).all(1)]
            seen[c[:, 0], c[:, 1], c[:, 2]] = True
    return ~seen.transpose(2, 1, 0).reshape(-1)


# --------------------------------------------------------------------------
# Lamps
# --------------------------------------------------------------------------

def same_light(g, views, cameras, work, threads, spacing, white=1.0):
    """Cells make small lamps larger. So photograph what was rebuilt from the views, and scale each light source to send the
    light into the photos that it sent before. white: what the brightest pixel of a photo stands for."""
    from scipy.spatial import cKDTree
    lum = g["c"] @ LUM
    source = clusters(g["p"], (lum > 3 * np.median(lum)).astype(float), 3.5 * spacing)
    if source.max(initial=-1) < 0:
        return g
    write_ply(work / "state.ply", g, spacing)
    tree, sent, mixed = cKDTree(g["p"]), [], any(v.get("short") for v in views)
    for group, key in ((views, "rgb"), (photograph(work, work / "state.ply", "linear", cameras, threads, views[0]["valid"].shape[::-1]), "solid")):
        flux = np.zeros(source.max() + 1)
        for v, own in zip(group, views):
            ok = v["valid"] & own["valid"] if mixed else v["valid"]
            k, rgb = source[tree.query(v["p"][ok])[1]], v[key][ok]
            if mixed and not own.get("short"):
                rgb = np.minimum(rgb, white)  # as this photo saw it
            flux += np.bincount(k[k >= 0], (rgb @ LUM)[k >= 0], len(flux))
        sent.append(flux)
    scale = np.clip(sent[0] / np.maximum(sent[1], 1e-9), 0.2, 2.0)
    g["c"] = g["c"] * np.where(source >= 0, scale[source], 1.0)[:, None]
    return g


# --------------------------------------------------------------------------
# Simulation
# --------------------------------------------------------------------------

# Rays from every receiver; a tile has four. The worst cases look for light that reaches the object and no probe, and noise in the
# responses would hide some of it and invent more. The object and a sheet of paper count more than any tile of the walls. They get
# so many times as many rays.
RAYS, FINER = 2048, 16


@dataclass
class transport:
    known: np.ndarray            # (rows, 3)
    response: np.ndarray         # (rows, unknowns) for tiles, (rows, 3, unknowns) for objects
    patches: int
    voxels: int
    clusters: int
    grid: tuple
    floor: tuple = None          # unseen parts of the floor: which patches, what light reaches them, known (n, 3), and the response (n, unknowns)


def hull_receivers(hull, grid):
    """White receivers on the patches of the hull, facing in, in the order of the unknowns: the light that reaches unseen surfaces."""
    lo, hi = (np.asarray(v, float) for v in hull)
    n, r = np.array(grid), []
    size = (hi - lo) / n
    for f in range(6):
        ax = f // 2
        b, d = (ax + 1) % 3, (ax + 2) % 3
        v, u, i, j = (q.ravel() for q in np.meshgrid(np.arange(n[d]), np.arange(n[b]), (0.25, 0.75), (0.25, 0.75), indexing="ij"))
        q = np.zeros((len(v), 6))
        q[:, 3 + ax] = -1 if f % 2 else 1
        q[:, ax] = (hi if f % 2 else lo)[ax] + 0.01 * q[:, 3 + ax]
        q[:, b], q[:, d] = lo[b] + (u + i) * size[b], lo[d] + (v + j) * size[d]
        r.append(q)
    r = np.concatenate(r).astype(np.float32)
    m = len(r) // 4
    return tiles(r, 4, np.ones((m, 3)), np.arange(m), np.zeros(m, bool), np.zeros((m, 3)), np.zeros((m, 3)))


def floor_receivers(hull, grid, height=0.12):
    """Those on the lower side, and which patches these are. They are this high above the floor, which is at 0, clear of
    its bumps and of what was captured of it."""
    nx, ny, nz = grid
    patches, r = np.arange(2 * ny * nz, 2 * ny * nz + nz * nx), hull_receivers(hull, grid)
    r = r.only(patches)
    r.receivers[:, 1] = np.maximum(r.receivers[:, 1], height)
    return patches, r


def run_transport(field_xml, work, hull, cell, tiles_=None, scene_xml=None, rows=None, cluster=None, share=None,
                  unseen=None, refine=1, rays=RAYS, light_samples=64, spp=128, threads=4, seed=1, through=False, floor=False, clear=None):
    """light_transport for tiles, for object pixels, or both. through: for pixels of objects that captured surfaces hide, too.
    floor: for tiles, also the light that reaches the unseen floor. Tiles of known albedo are measurements, and simulated FINER.
    clear: these, or the objects, stand on a captured surface, among its bumps, and light from above meets nothing that is captured below
    this height (for all tiles, if none or all are of known albedo)."""
    cmd = [BINARY, "--field", field_xml, "--hull", *hull[0], *hull[1], "--cell", cell, "--out", work / "lt", "--rays", rays,
           "--light-samples", light_samples, "--spp", spp, "--threads", threads, "--seed", seed]
    if tiles_ is not None:
        tiles_.receivers.astype("<f4").tofile(work / "recv_in.f32")
        cmd += ["--receivers", work / "recv_in.f32"]
    if rows is not None:
        rows.astype("<i4").tofile(work / "rows.i32")
        cmd += ["--scene", scene_xml, "--rows", work / "rows.i32"] + ["--through"] * through
    if clear is not None and (tiles_ is None or tiles_.known.all() == tiles_.known.any()):
        cmd += ["--clear", clear]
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
    if tiles_ is not None and tiles_.known.any() and not tiles_.known.all():
        fine, _ = run_transport(field_xml, work, hull, cell, tiles_.only(tiles_.known), None, None, cluster, share, unseen, refine, FINER * rays,
                                FINER * light_samples, threads=threads, seed=seed + 1, clear=clear)
        a.known[tiles_.known], a.response[tiles_.known] = fine.known, fine.response
    if tiles_ is not None and floor:
        patches, r = floor_receivers(hull, a.grid)
        below, _ = run_transport(field_xml, work, hull, cell, r, None, None, cluster, share, unseen, refine, rays, light_samples, threads=threads, seed=seed + 2)
        a.floor = patches, below.known, below.response
    return a, b


# --------------------------------------------------------------------------
# The light consistent with the capture, and what it can do to an object
# --------------------------------------------------------------------------

# The estimate is the simplest light that predicts other tiles as well as the best one does, within so many standard errors. 1 is the
# usual rule in cross-validation (Breiman et al. 1984). 0 takes the best one itself, as all results before 31 December 2026 do.
SIMPLER = 1.0
# A sheet of paper is a measurement: the estimate has to show it as its photo does, to within this error, with the albedo that it should have.
SHEET = 0.01


@dataclass
class tolerance:
    """How far the tiles may be off, relative to the light they receive."""
    mean: float = 0.05        # on average
    knee: float = np.inf      # errors above this are large, and
    tail: float = np.inf      # what they exceed it by may average this
    measured: float = np.inf  # for a tile of known albedo
    fit: float = np.inf       # mean error at which the simplest light predicts other tiles best
    simple: float = None      # the largest one at which it predicts them as well (SIMPLER); it may be above `mean`
    nominal: bool = False     # a tile of known albedo has the one in the middle of its range


class consistent_light:
    """The light (s, x) that explains the tiles, for one color channel.

    Under a hypothesis tile k receives t_k = E_k + F_k x and should reflect
    t_k / s_w; e_k = |s_w L_k - t_k| is its error. Real tiles never fit
    exactly, and a few not at all (contact shadows, edges, a leak). Light
    counts as consistent if

        sum_k e_k / m_k                 <=  mean * sum_k t_k / m_k
        sum_k (e_k - knee t_k)_+ / m_k  <=  tail * sum_k t_k / m_k,

    with m_k the light that tile k shows: its radiance over the estimated
    albedo of its segment. The first bounds the mean relative error. The
    second bounds what large errors add up to: a few are normal, more
    would mean light that is not there. (A hard limit per tile would be
    wrong: the true light misses a few tiles at corners, too.) Dividing by
    the light of the hypothesis itself matters: errors relative to a fixed
    level favor little light. The tolerance comes from the capture itself
    (tile_accuracy). A tile of known albedo is a measurement with a limit of
    its own. Tiles that may emit count only if they are darker than they
    should be. Unseen parts of the floor reflect light but emit none: each
    sends at most RHO_MAX times the light that reaches it, known or not. All
    of this is linear in (s, x), so both questions have exact answers:

    simplest()    the consistent light of least total variation: unseen walls
                  continue the seen ones, lamps are few. The estimate. (The
                  best fit would not do: there are more unknowns than tiles.)
    extremes(g)   the least and the greatest g . x over all consistent light.
                  The range: no prior on what is hidden.

    limit: the largest unknown radiance considered at all; it matters only
    for light that no captured surface faces.
    """

    def __init__(self, T, a, channel, limit, tol=tolerance(), uniform_paint=True, use=None, dark=1e-4):
        L, E, F = T.radiance[:, channel], a.known[:, channel], a.response
        k = (L > dark) if use is None else (use & (L > dark))
        self.index = np.nonzero(k)[0]
        self.L, self.E, self.F, self.suspect, self.measured = L[k], E[k], F[k], T.suspect[k], T.known[k]
        seg = T.segment[k] if uniform_paint else np.arange(k.sum())
        _, self.seg = np.unique(seg, return_inverse=True)
        self.S, self.X, self.n = self.seg.max() + 1, F.shape[1], len(self.L)
        self.limit = np.broadcast_to(np.asarray(limit, float), (self.X,)).copy()
        self.below = None
        if a.floor is not None:
            j = self.limit[a.floor[0]] > 0
            self.below = a.floor[0][j], a.floor[1][j, channel], a.floor[2][j]
        lo, hi = np.full(self.S, RHO_MIN), np.full(self.S, RHO_MAX)
        np.maximum.at(lo, self.seg, T.rho[k][:, 0])  # the tightest range of a segment's tiles counts
        np.minimum.at(hi, self.seg, T.rho[k][:, 1])
        self.s_lo, self.s_hi = 1 / np.maximum(hi, lo), 1 / lo
        self.tol = tol
        self.floor = 0.05 * np.median(self.E) + 1e-9
        self.level = np.maximum(2.0 * self.L, self.floor)  # albedo 0.5, until there is an estimate
        self.program = self.basis = None

    def _build(self, tol, edges=None):
        """Variables s, x, t / m, the error of each tile / m, above and below
        what it should show, the excess of large errors and, with edges
        (D, value, weight), D x - value, again above and below."""
        from scipy.sparse import coo_matrix, csr_matrix, diags, eye, hstack, vstack
        n, d, I, inf = self.n, 1 / self.level, eye(self.n, format="csr"), highspy.kHighsInf
        q = n if np.isfinite(tol.tail) else 0
        s = coo_matrix((self.L * d, (np.arange(n), self.seg)), shape=(n, self.S)).tocsr()
        counts = (~self.suspect).astype(float)  # a tile that may emit may be brighter
        pair = np.zeros(0, int)
        if edges is not None:
            D, value, weight = edges[0].tocsr(), edges[1], edges[2]
            # An unknown against darkness costs what it is. All other edges need two more variables.
            alone = (np.diff(D.indptr) == 1) & (np.asarray(D.sum(1)).ravel() > 0) & (value == 0)
            pair = np.nonzero(~alone)[0]
        m = len(pair)
        widths = (self.S, self.X, n, n, n, q, m, m)
        zero, row = lambda r, c: csr_matrix((r, c)), lambda v: csr_matrix(np.broadcast_to(np.asarray(v, float), (1, n)))
        A, lower, upper = [], [], []

        def add(blocks, lo, hi):
            rows = next(b.shape[0] for b in blocks if b is not None)
            A.append(hstack([zero(rows, c) if b is None else b for b, c in zip(blocks + [None] * (len(widths) - len(blocks)), widths)]))
            lower.append(np.broadcast_to(np.asarray(lo, float), (rows,)))
            upper.append(np.broadcast_to(np.asarray(hi, float), (rows,)))

        add([None, csr_matrix(-self.F * d[:, None]), I], self.E * d, self.E * d)  # t = E + F x
        add([s, None, -I, -I, I], 0, 0)                                           # s L - t = above - below
        add([None, None, row(-tol.mean), row(counts), row(1)], -inf, 0)
        if q:
            add([None, None, -tol.knee * I, diags(counts, format="csr"), I, -I], -inf, 0)
            add([None, None, row(-tol.tail), None, None, row(1)], -inf, 0)
        k = np.nonzero(self.measured)[0]
        if len(k) and np.isfinite(tol.measured):
            add([None, None, -tol.measured * I[k], I[k], I[k]], -inf, 0)
        if self.below is not None and len(self.below[0]):
            j, known, response = self.below
            sends = csr_matrix((np.ones(len(j)), (np.arange(len(j)), j)), shape=(len(j), self.X))
            add([None, sends - RHO_MAX * csr_matrix(response)], -inf, RHO_MAX * known)
        if m:
            J = eye(m, format="csr")
            add([None, D[pair], None, None, None, None, -J, J], value[pair], value[pair])
        A = vstack(A).tocsr()
        self.variation = None
        if edges is not None:
            first, self.variation = D.indptr[:-1][alone], np.zeros(A.shape[1])
            np.add.at(self.variation, self.S + D.indices[first], weight[alone] * D.data[first])
            self.variation[A.shape[1] - 2 * m:] = np.tile(weight[pair], 2)
        s_lo, s_hi = self.s_lo.copy(), self.s_hi.copy()
        if tol.nominal:
            w = np.unique(self.seg[k])
            s_lo[w] = s_hi[w] = 2 / (1 / s_lo[w] + 1 / s_hi[w])
        lp = highspy.HighsLp()
        lp.num_col_, lp.num_row_ = A.shape[1], A.shape[0]
        lp.col_cost_ = np.zeros(lp.num_col_)
        lp.col_lower_ = np.concatenate([s_lo, np.zeros(lp.num_col_ - self.S)])
        lp.col_upper_ = np.concatenate([s_hi, self.limit, np.full(3 * n + q + 2 * m, inf)])
        lp.row_lower_, lp.row_upper_ = np.concatenate(lower), np.concatenate(upper)
        lp.a_matrix_.format_ = highspy.MatrixFormat.kRowwise
        lp.a_matrix_.start_, lp.a_matrix_.index_, lp.a_matrix_.value_ = A.indptr, A.indices, A.data
        h = highspy.Highs()
        h.setOptionValue("output_flag", False)
        h.setOptionValue("threads", 1)
        h.passModel(lp)
        return h

    def _run(self, h, sign, x=None, must=True):
        """Minimizes (sign < 0) or maximizes x-costs, or, without any, the
        variation. Optimal variables, or None if nothing satisfies the
        constraints (or, unless one must exist, if the solver cannot tell)."""
        cost = self.variation
        if x is not None:
            cost = np.zeros(h.getNumCol())
            cost[self.S:self.S + self.X] = x
        h.changeObjectiveSense(highspy.ObjSense.kMinimize if sign < 0 else highspy.ObjSense.kMaximize)
        h.changeColsCost(len(cost), np.arange(len(cost), dtype=np.int32), cost)

        def attempt(seconds):  # the solver's clock runs on from one solve to the next
            h.setOptionValue("time_limit", h.getRunTime() + seconds)
            h.run()

        attempt(60)
        done = (highspy.HighsModelStatus.kOptimal, highspy.HighsModelStatus.kInfeasible)
        for solver, presolve in (("ipm", "choose"), ("simplex", "choose"), ("simplex", "off")):
            if h.getModelStatus() in done:
                break
            h.clearSolver()  # from scratch: the simplex method can get stuck, for hours if it may
            h.setOptionValue("solver", solver)
            h.setOptionValue("presolve", presolve)
            attempt(600)
        if h.getModelStatus() not in done:
            if must:
                raise RuntimeError(f"linear program: {h.getModelStatus()}")
            return None
        return None if h.getModelStatus() == done[1] else np.array(h.getSolution().col_value)

    def _possible(self, tol):
        """Does any light meet this tolerance? To find out that none does takes longer than all else, but less without a
        variation to minimize, and in large rooms less with the interior-point method."""
        h = self._build(tol)
        if h.getNumNz() > 300_000:
            h.setOptionValue("solver", "ipm")
            h.setOptionValue("run_crossover", "off")  # where the light is does not matter here
        return self._run(h, -1, x=np.zeros(self.X), must=False) is not None

    def estimate(self, edges):
        """The consistent light that predicts best (self.x, for the range and
        the planner), or, if the tolerance has one, the simplest light that
        predicts as well: where the walls cannot tell, they do not speak for
        more light. That one need not be consistent. Both show a sheet of
        paper, if there is one, as its photo does (SHEET), or as closely as
        consistent light can."""
        t, start, sheets = self.tol, self.level.copy(), [dict(measured=self.tol.measured)]
        if self.measured.any() and np.isfinite(t.measured):
            doublings = SHEET * 2.0 ** np.arange(20)
            sheets = [dict(measured=v, nominal=True) for v in doublings[doublings < t.measured]] + sheets
        for sheet in sheets:
            if sheet is not sheets[-1] and not self._possible(tolerance(t.mean, t.knee, t.tail, **sheet)):
                continue
            simple = None
            if t.simple is not None and not t.simple == t.fit < t.mean:
                budget = tolerance(t.simple) if t.simple >= t.mean else tolerance(t.simple, t.knee, t.tail)
                simple = self.simplest(edges, budget=replace(budget, **sheet))
                self.level, self.basis = start.copy(), None
            best = self._best(edges, sheet)
            if best is not None:
                break
            self.level, self.basis = start.copy(), None
        else:
            best = self.simplest(edges)
        return best if simple is None else simple

    def _best(self, edges, sheet):
        """The consistent light that predicts best: the simplest at the error
        that did so in cross-validation. The tolerance itself is looser, as it
        has to admit the true light, and the simplest light within it is too
        dark. None if no light is consistent and shows the sheet so closely."""
        t, mean = self.tol, min(self.tol.fit, self.tol.mean)
        while True:
            x = self.simplest(edges, budget=tolerance(mean, t.knee, t.tail, **sheet))
            if x is not None or mean >= t.mean:
                return x
            mean = min(1.15 * mean, t.mean)

    def simplest(self, edges, passes=3, budget=None):
        """edges: (D, value, weight), rows of D x - value whose weighted
        absolute sum is minimized. With a budget (a mean error or a tolerance)
        that is the only condition, and None means no light meets it; without
        one, the tolerance is relaxed until some light does."""
        slack = 1.0
        for turn in range(passes):
            while True:
                tol = self._relaxed(slack) if budget is None else budget if isinstance(budget, tolerance) else tolerance(budget)
                if turn == 0 and budget is not None and not self._possible(tol):
                    return None
                h = self._build(tol, edges)
                if self.basis is not None and len(self.basis.col_status) == h.getNumCol():
                    h.setBasis(self.basis)  # the last solution is close
                z = self._run(h, -1, must=False)
                if z is not None:
                    self.basis = h.getBasis()
                    break
                if budget is not None:
                    return None
                slack *= 1.15  # the capture is worse than it thinks
            self.s, self.x = z[:self.S], z[self.S:self.S + self.X]
            self.level = np.maximum(self.s[self.seg] * self.L, self.floor)
        self.slack, self.program = slack, None
        return self.x

    def _relaxed(self, slack):
        t = self.tol
        return tolerance(slack * t.mean, t.knee, slack * t.tail, slack * t.measured)

    def extremes(self, g, revealed=None):
        """revealed: unknowns assumed to be as estimated, as if a photo had
        shown them."""
        if self.program is None:
            self.program = self._build(self._relaxed(1.0001 * self.slack))
        h, out = self.program, []
        if revealed is not None and len(revealed):
            col = (self.S + np.asarray(revealed)).astype(np.int32)
            h.changeColsBounds(len(col), col, self.x[revealed], self.x[revealed])
        for sign in (-1, +1):
            z = self._run(h, sign, x=np.asarray(g, float))
            out.append(self.x if z is None else z[self.S:self.S + self.X])
        if revealed is not None and len(revealed):
            h.changeColsBounds(len(col), col, np.zeros(len(col)), self.limit[revealed])
        return float(np.dot(g, out[0])), float(np.dot(g, out[1])), out[0], out[1]

    def held_out(self, T, a, channel, use):
        """tile: e_k / t_k, at most 1, of the simplest light for other tiles
        of segments whose albedo at least two tiles tell."""
        seg_of = {T.segment[i]: j for i, j in zip(self.index, self.seg) if np.sum(self.seg == j) > 1}
        k = np.array([i for i in np.nonzero(use)[0] if T.segment[i] in seg_of and T.radiance[i, channel] > 1e-4], int)
        s = self.s[[seg_of[T.segment[i]] for i in k]]
        t = np.maximum(a.known[k, channel] + a.response[k] @ self.x, self.floor)
        r = s * T.radiance[k, channel] / t - 1
        return dict(zip(k.tolist(), np.minimum(np.where(T.suspect[k], np.maximum(-r, 0), np.abs(r)), 1)))


def standard_error(d, wall):
    """Of the mean of d, whose values are alike within a wall."""
    d, wall = np.asarray(d, float), np.unique(wall, return_inverse=True)[1]
    sums = np.bincount(wall, d - d.mean())
    return float(np.sqrt((sums ** 2).sum() * len(sums) / max(len(sums) - 1, 1)) / len(d))


def misfit(T, t, channel=1, dark=1e-4):
    """How far a light that is given, t on the tiles, is off: the errors that the programs would count, relative to t, if every
    paint had the albedo that suits it best. Without tiles of known albedo. The true light should pass its own test:
    these errors should be within the tolerance."""
    L = T.radiance[:, channel]
    k = np.nonzero((L > dark) & ~T.known)[0]
    L, t, wall, e = L[k], np.maximum(t[k], 1e-6), T.segment[k], np.zeros(len(k))
    for w in np.unique(wall):
        j = wall == w
        s = np.clip(t[j] / L[j], 1 / RHO_MAX, 1 / RHO_MIN)  # the sum is convex and has its corners here
        r = np.outer(s, L[j] / t[j]) - 1
        r = np.where(T.suspect[k][j], np.maximum(-r, 0), np.abs(r))
        e[j] = r[np.argmin(r.sum(1))]
    return e


def tile_accuracy(T, a, hull, g, limit, channel=1, folds=2, seed=0, knee=90, simpler=None, edges=None, block=0.0, **kw):
    """How well light explains tiles it was not fitted to: the simplest light
    is found from half of the tiles and tested on the other half, at several
    budgets. Returns the errors of the best prediction as a tolerance. The
    true light should do at least as well. simpler: how many standard errors
    worse than the best the light of the estimate may predict (SIMPLER).
    edges: another notion of simple light than variation(). block: hold out
    whole blocks of wall of this size, in metres, instead of single tiles.
    Errors that neighbours share, from posters, gloss or poses, then count:
    single tiles are predicted well in spite of them."""
    simpler = SIMPLER if simpler is None else simpler
    owner = np.arange(len(T.segment))
    if block:
        owner = np.unique(np.column_stack([T.segment, np.floor(T.center / block + 1e-3)]), axis=0, return_inverse=True)[1].ravel()
    fold = np.random.default_rng(seed).permutation(owner.max() + 1)[owner] % folds
    V = variation(a, hull, g, channel) if edges is None else edges
    held = {}
    for f in range(folds):
        m = consistent_light(T, a, channel, limit, use=(fold != f) & ~T.known, **kw)
        for k, budget in enumerate((0.6, 0.4, 0.27, 0.18, 0.12, 0.08, 0.05, 0.035, 0.024, 0.016, 0.01)):
            if m.simplest(V, passes=1 if k else 3, budget=budget) is None:
                break
            held.setdefault(budget, []).append(m.held_out(T, a, channel, (fold == f) & ~T.known))
    pooled = {k: {i: e for half in v for i, e in half.items()} for k, v in held.items() if len(v) == folds and sum(map(len, v))}
    if not pooled:  # nothing explains this capture, or no two tiles of one paint are left to test it on
        return tolerance(1.0, 1.0, 1.0, 2.0)
    best = min(pooled, key=lambda k: np.mean(list(pooled[k].values())))
    e = np.array(list(pooled[best].values()))
    large = float(np.percentile(e, knee))

    def as_good(budget):
        both = sorted(pooled[budget].keys() & pooled[best].keys())
        worse = np.array([pooled[budget][i] - pooled[best][i] for i in both])
        return worse.mean() <= simpler * standard_error(worse, T.segment[both])

    return tolerance(float(e.mean()), large, float(np.maximum(e - large, 0).mean()), 2 * float(e.mean()), best, max(filter(as_good, pooled)) if simpler else None)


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


def one_light(T, a, channel=1):
    """What a sheet of paper can do without the walls: every unseen surface sends the same light, as much as the sheet asks for."""
    k, x = np.nonzero(T.known)[0][0], np.zeros(a.response.shape[1])
    lacks, gets = T.radiance[k, channel] / T.rho[k].mean() - a.known[k, channel], a.response[k, :a.patches].sum()
    x[:a.patches] = max(lacks, 0) / gets if gets > 1e-9 else 0
    return x


def sheet_alone(T, a, hull, g, limit, tol, channel=1):
    """The same for a folded sheet: the simplest light that shows its halves as the photos do."""
    return consistent_light(T, a, channel, limit, tolerance(1.0, measured=tol.measured, fit=1.0), use=T.known).estimate(variation(a, hull, g, channel))


def in_color(T, a, hull, g, limit, tol):
    """The estimate in red, green and blue, and the three programs. Every channel has walls of its own to explain and alone
    would find lamps of its own, in odd colors. So green goes first, and the others get its light in one color: only what
    the green light, times one free factor, does not have counts as variation in them. Green is what it is without them.
    The factor is one more unknown in the programs of red and blue, the last one."""
    from scipy.sparse import csr_matrix, hstack
    edges, models, X = variation(a, hull, g, 1), [None, consistent_light(T, a, 1, limit, tol), None], np.zeros((3, len(limit)))
    X[1] = models[1].estimate(edges)
    lamps_only = csr_matrix((edges[0] @ X[1] - edges[1])[:, None])
    none = lambda n: np.zeros((n, 1))  # the factor lights nothing by itself
    wider = replace(a, response=np.hstack([a.response, none(len(a.known))]), floor=a.floor and (*a.floor[:2], np.hstack([a.floor[2], none(len(a.floor[0]))])))
    for c in (0, 2):
        D, value, weight = variation(a, hull, g, c)
        models[c] = consistent_light(T, wider, c, np.append(limit, 100.0), tol)
        X[c] = models[c].estimate((hstack([D, -lamps_only]).tocsr(), value, weight))[:-1]
    return X, models
