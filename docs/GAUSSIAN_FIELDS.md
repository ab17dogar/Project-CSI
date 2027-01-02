# Gaussian fields: 3DGS captures inside the path tracer

Stage 1 of [RESEARCH_DIRECTION.md](RESEARCH_DIRECTION.md). The renderer
loads a 3D Gaussian Splatting (3DGS) capture and path traces it together with
ordinary geometry: the capture is seen directly, lights the objects through
BSDF rays, and blocks light, including on shadow rays.

## Using it

```xml
<Objects>
  <GaussianField file="capture.ply">     <!-- relative to the scene file -->
    <Position x="0" y="0" z="0"/>
    <Scale value="1"/>                    <!-- uniform -->
    <Rotation x="0" y="0" z="0"/>         <!-- degrees, applied as Rx Ry Rz -->
  </GaussianField>
  <Sphere> ... </Sphere>                  <!-- inserted geometry as usual -->
</Objects>
```

The file is the standard binary `.ply` written by 3DGS trainers (the
reference implementation, gsplat, nerfstudio's splatfacto): `x y z`,
`f_dc_*`, `f_rest_*` (spherical harmonics of degree 0 to 3), `opacity`
(logit), `scale_*` (log), `rot_*` (quaternion w, x, y, z). At most one field
per scene; the transform places it in the scene, and view-dependent colour is
evaluated in the field's own frame, so rotating a capture needs no rotation
of its SH coefficients.

## Radiance model

The 3DGRT particle model (Moenne-Loccoz et al. 2024). Gaussian i meets a ray
at its point of maximum response t_i with opacity
alpha_i = o_i exp(-d_i^2 / 2) (d_i the Mahalanobis distance of the ray to the
mean there) and radiance c_i(direction) = SH + 0.5, clamped at 0. Along a
segment the field adds

    L = sum_i T_i alpha_i c_i,   T_i = prod over t_j < t_i of (1 - alpha_j)

and lets through T = prod_i (1 - alpha_i) of whatever lies behind it. As in
the reference rasterizer, opacities are clamped to 0.99 and responses below
1/255 ignored (each Gaussian's bounding box is sized to exactly that
cut-off); unlike it, there is no early ray termination, so the sum is exact
for this model. The field emits and absorbs; it does not scatter.

In the integrator, every ray segment (camera, bounce) collects the field's
emission up to the next surface and is attenuated by its transmittance;
shadow rays are attenuated too.

## Light sampling (stage 2)

The field's radiance at a shading point x is a sum of per-Gaussian terms
T_i alpha_i c_i, so next event estimation treats every Gaussian as its own
light, like a mesh with many small emitters:

1. The light sampler picks the field (by its total power, against the
   scene's other lights), then Gaussian i with probability P_i. Two choices:
   - `power` (default): in proportion to the Gaussian's emitted power,
     Phi_i = 8 pi^2 o_i L_i s1 s2 s3 sqrt((s1^-2 + s2^-2 + s3^-2) / 3)
     (L_i the luminance of its view-independent colour; the exact flux
     with |M w| replaced by its RMS over directions). The same everywhere.
   - `tree` (`--field-sampler tree`, or `sampler="tree"` on the
     `<GaussianField>`): a light hierarchy on the field's acceleration
     structure. From the root, each step picks a child with probability
     proportional to an estimate of its contribution at the shading point
     x; a leaf picks among its Gaussians the same way. P_i is the product of
     the branch probabilities, recomputed for MIS by walking from Gaussian
     i's leaf to the root (branch probabilities shared by the Gaussians one
     ray passes are computed once per ray). The estimate of a node with
     power Phi, centre c, half-diagonal r, d = |c - x| and w = (c - x) / d
     is (stage 2c)

         emitter(w) / max(d^2, r^2) * cos_bound(n, w, r / d),

     - *emitter*: a Gaussian's emission toward x is o L(w) A(w), with
       A(w) = 2 pi |M w| / |det M| its exact projected area (a flat
       Gaussian is thin edge-on) and L(w) its SH radiance toward x, floored
       at a tenth of its view-independent radiance (L(w) is evaluated at one
       direction, the Gaussian is seen over a range). For a node,
       sum_i o_i L_i A_i(w) <= sqrt(W w^T Q w) by Cauchy-Schwarz, with
       W = sum_i o_i L_i and Q = sum_i o_i L_i (2 pi / |det M_i|)^2 M_i^T M_i,
       stored per node (6 floats); the SH lobe enters as the node's
       power-weighted luminance SH (SH is linear), the same floor applies.
       Near nodes (d < 2r), where w says little, use Phi / 4 pi.
     - *receiver*: below the horizon of an opaque surface nothing is
       reflected. cos_bound is 0 if the node's box lies below the tangent
       plane (its highest point, n.(c - x) + sum_a |n_a| h_a, is not above
       it; exact for axis-aligned normals), else the largest cosine between
       n and the cone of directions to the node's bounding sphere,
       cos(max(0, theta_c - theta_b)) with sin theta_b = r / d. It is 1 at
       volumes, transmissive materials, or inside the sphere. Boxes contain
       every Gaussian's support, so the bound is conservative: a Gaussian
       that reaches above the horizon keeps a positive probability.

     `tree-distance` keeps only Phi / max(d^2, r^2) (the hierarchy of stage
     2b), `tree-emitter` drops the receiver bound. The estimate only steers
     sampling: MIS uses the same P_i, so it changes variance, never the
     expected value. A node can reach above the horizon while all its
     children lie below it; a sample that gets there picks nothing (as in
     pbrt-v4's light BVH). Any Gaussian it could have picked lies below the
     horizon, so the sample is worth nothing either way, and it saves the
     shadow ray.
2. It draws a point y from the 3D Gaussian N(mu_i, Sigma_i) and connects
   x to it. The direction density is a closed-form line integral,

       p_i(w) = integral over t > 0 of N(x + t w; mu_i, Sigma_i) t^2 dt
              = (2 pi)^-3/2 |det M| e^{-d^2/2} / beta
                * [ (t*^2 + 1/beta^2) I0 + (t*/beta) e^{-beta^2 t*^2 / 2} ],

   with a = M (x - mu), b = M w, beta = |b|, t* = -a.b / beta^2, d^2 the
   whitened distance at t*, I0 = sqrt(pi/2) erfc(-beta t* / sqrt 2). It is
   invariant under the field's rotation and uniform scale.
3. The sample estimates term i only: alpha_i c_i at Gaussian i's maximum
   response along w, times the transmittance of surfaces and of every other
   Gaussian in front of it (Gaussian i itself is excluded from the shadow
   ray's transmittance).

On a BSDF-sampled ray, each Gaussian the ray passes is MIS-weighted against
its own light density P_field P_i p_i(w) with the power heuristic; a
Gaussian light sampling never picks (zero power) keeps weight 1. With
`--integrator nee`, field emission on BSDF rays counts only for such
Gaussians and after specular bounces. All three strategies are unbiased for
the particle model (tested below).

## Results: light sampling at equal time

`benchmarks/results/gaussian_lighting/`: 30 s per render, 2 seeds, 4 cores.
Two scenes with a Gaussian field as the only light:

- `gaussian_cornell_sphere`: the 155k-Gaussian stand-in of the Cornell box
  with the blue sphere inserted, 128x128, 8192-spp reference. One lamp
  carries almost all the power.
- `gaussian_lights`: 400 small bright Gaussians spread over a 14x14 area
  and a dim wall (`benchmarks/scenes/`), 320x240, 16384-spp reference.

![Convergence](../benchmarks/results/gaussian_lighting/plots/convergence_relmse.png)

relMSE (reference noise removed, mean of 2 seeds), relative to MIS with
power selection, on the whole image and on surfaces only (pixels where the
camera ray hits geometry, `benchmarks/region_metrics.py`; elsewhere the
camera sees the field directly and every strategy does the same):

| Method | Cornell stand-in: image | surfaces (sphere) | many lights: image | surfaces |
|---|---:|---:|---:|---:|
| MIS, power selection | 1.0 (1.9e-4) | 1.0 (4.7e-3) | 1.0 (1.0e-3) | 1.0 (1.7e-3) |
| BSDF sampling | 1.43 | 1.58 | 6.0 | 6.1 |
| light sampling, power | 13.3 | 16.1 | 3.1 | 3.1 |
| MIS, light tree | 1.07 | 1.07 | **0.54** | **0.54** |
| light sampling, light tree | 80 | 98 | 1.17 | 1.16 |

- **Light sampling of the field works, and MIS is never worse than the
  better single strategy.** Against BSDF sampling, the 3DGRT-style way of
  lighting objects from a capture, MIS lowers the error 1.6x on the
  sphere and 6x in the many-lights scene.
- **The light hierarchy wins where it should.** With 400 lights at very
  different distances it halves MIS's error (0.54x), although it renders
  10% fewer samples in the same time; light sampling alone improves 2.6x.
- **And loses where its heuristic is wrong.** In the stand-in, one lamp
  dominates. Power over distance moves probability from the lamp to the
  wall Gaussians near the sphere: light sampling alone becomes
  heavy-tailed (rare lamp samples with huge weights; its curve rises at
  the end), and MIS was 7% worse in this run. We attributed this to the
  flat wall Gaussians seen edge-on and expected an orientation bound to fix
  it. Stage 2c below shows otherwise: the receiver bound removes the tail,
  the orientation bound does not, and the 7% is within run-to-run noise.

In this run `mis_tree` / `nee_tree` are the stage 2b hierarchy, called
`tree-distance` since stage 2c.

![Renders](../benchmarks/results/gaussian_lighting/plots/renders.png)

## Results: the light tree's bounds (stage 2c)

`benchmarks/results/light_tree_bounds/`: the ablation of the node
estimate, 30 s per render, 2 seeds, 4 cores. The two scenes above and
`gaussian_spots` (`benchmarks/scenes/`, 320x240, 16384-spp reference):
24 flat downlights, 10 wall washers and 80 floor uplights, all with SH
degree-1 lobes, around a table. Power over distance misjudges all of
them: the lobes send little light sideways, the flat ones are thin
edge-on, and many lie below the horizon of most surfaces.

relMSE (reference noise removed, mean of 2 seeds) relative to MIS with
power selection at equal time; in brackets, per sample (the ratio times
the ratio of samples rendered), which shows what the estimate buys
before its cost:

| Selection | Cornell stand-in | many lights | spotlights | samples in 30 s, vs power |
|---|---:|---:|---:|---:|
| MIS, power | 1.0 (2.0e-4) | 1.0 (1.0e-3) | 1.0 (3.5e-3) | 1 |
| MIS, tree: distance (2b) | 1.00 (0.99) | 0.56 (0.49) | 0.90 (0.83) | 0.99 / 0.87 / 0.92 |
| MIS, tree: + emitter | 1.03 (0.99) | 0.59 (0.50) | 0.88 (0.72) | 0.96 / 0.84 / 0.82 |
| MIS, tree: all bounds | 0.97 (0.95) | **0.55** (0.43) | **0.81** (0.62) | 0.98 / 0.79 / 0.77 |
| light sampling, power | 13.4 | 3.1 | 4.7 | |
| light sampling, tree: distance | 74 | 1.19 | 5.9 | |
| light sampling, tree: + emitter | 77 | 1.32 | 4.6 | |
| light sampling, tree: all bounds | **10.7** | 1.32 | **4.6** | |

Spread between the two seeds of light sampling alone (larger relMSE over
smaller; heavy tails show up as a large spread):

| Selection | Cornell stand-in | many lights | spotlights |
|---|---:|---:|---:|
| power | 3.2 | 1.02 | 1.31 |
| tree: distance | 20 | 1.43 | 3.2 |
| tree: + emitter | 19 | 1.42 | 1.26 |
| tree: all bounds | **1.08** | 1.12 | 1.41 |

On surfaces only (`plots/regions.md`) the ratios are the same within 0.01,
except the Cornell sphere: MIS with all bounds 0.96, light sampling 12.7
against 91 with the distance tree.

- **Per sample, every bound does what it is for.** With view-dependent,
  flat lights, MIS's error per sample falls from 0.83 (distance) to 0.72
  (emitter) to 0.62 (all bounds). With 400 small isotropic lights the
  emitter term has nothing to see (0.49 to 0.50), and all bounds together
  gain 12% over distance alone.
- **At equal time the full tree wins or ties.** It renders 2-23% fewer
  samples than power selection and 2-16% fewer than the distance tree. In
  the spotlight scene the full tree is the best variant
  (0.81, against 0.90 for the distance tree); with many isotropic lights
  it ties with the distance tree (0.55 against 0.56); in the stand-in all
  variants are within noise of power selection.
- **The receiver bound removes the heavy tail of light sampling.** With
  the distance tree, and still with the emitter term, light sampling in
  the stand-in has one seed 20x worse than the other; with all bounds the
  two seeds agree within 8%, and the error is 7x lower than the distance
  tree's and 1.25x lower than power selection's. In the spotlight scene
  the distance tree's 3.2x spread also returns to that of power
  selection. What misled the distance heuristic was mostly probability
  given to Gaussians below the receiver's horizon, not flat Gaussians
  seen edge-on, as stage 2b had guessed.
- **Cost matters as much as the estimate.** The first implementation
  rendered 30% fewer samples than the distance tree in the spotlight scene
  and lost to it at equal time, although its per-sample error was the
  same as here. It evaluated SH of degree 3 for every channel at every
  node and leaf, used four square roots per horizon bound, and computed
  each leaf weight twice. Evaluating SH only to the field's degree, one
  luminance SH per Gaussian, and a two-root horizon bound gave the numbers
  above with identical probabilities up to the luminance change.
- **Noise.** MIS with power selection in the stand-in moved 6% between two
  runs of the same code (the sample count depends on machine load), so
  differences under about 5% are not significant; two seeds per method. The stage 2b
  run's 1.07 for the distance tree in the stand-in is 1.00 here.

![Convergence of the MIS variants](../benchmarks/results/light_tree_bounds/plots/convergence_relmse.png)

![Renders](../benchmarks/results/light_tree_bounds/plots/renders.png)

## Which Gaussians to light-sample (stage 5)

The scenes above hold a few bright Gaussians in front of little else. Real captures are
different: *every* surface emits its captured radiance. Selection by power then sends
most shadow rays to large dim walls, which BSDF rays find anyway, and evaluating the
selection probability of every dim Gaussian a BSDF ray crosses costs time. In
capture-like rooms the stage 2 tree is up to 2.3x *worse* than plain BSDF sampling.

**Compensated coverage** (`--field-compensation K`, K = 1 recommended). Selection uses
max(0, L_i - K Lbar) instead of L_i, with Lbar the field's mean radiance weighted by
projected area: MIS compensation (Karlik et al. 2019) carried from environment maps to
a field. A Gaussian at or below the mean is never light-sampled and keeps weight 1 on
BSDF rays, so the estimator is unbiased for any K. `--field-nee-threshold T` covers
Gaussians with L >= T instead, which is what methods that segment lamps do.

**Tree build** (`--field-tree cost`). The light tree is separate from the acceleration
structure, holds covered Gaussians only, and can be built with binned splits that
minimize power times area. The acceleration structure itself now uses a binned SAH. Over all Gaussians, binned splits make
little difference in the idealized captures (median splits have 0.84 to 1.15 times their error) and in the trained ones (0.94 to 1.16
times), but in the classroom from HDR photos they halve the error (`benchmarks/results/tree_builds`, on another day than the other
rows of the tables below). Even so the tree is not better than BSDF sampling in any of the real rooms.

**One weight per Gaussian, or per ray** (`--field-mis gaussian|ray`). By default every
Gaussian is its own light, weighted with its own density P_i p_i(w). That fails where many
Gaussians overlap, as they do in trained captures: each has a small share of the light
samples, so each alone looks badly covered and BSDF rays keep nearly all of the weight,
although the light samples cover the lamp as a whole. With `ray` the covered Gaussians are
one light. A light sample is a direction, its density is the sum of P_i p_i(w) over *all*
covered Gaussians on the ray (occluded ones included, since samples are drawn from them
too), and it brings back what they all emit along the ray up to the next surface. On a BSDF
ray their light gets one weight with the same density; the light of the others keeps weight
1. Both are unbiased. `benchmarks/overlap_study.py` shows the difference.

**Selection by arriving light** (`--field-sampler arrival`, the first half of the next step). In a trained capture the Gaussians of a lamp lie on
top of each other, and power counts all of them although only the outermost send light out. In the first capture of a *real* room, 99% of the
light that power goes for is hidden. That alone would do little harm, because with one weight per ray a sample brings back whatever its ray meets. But real
lamps are uneven: parts with 300 layers got nearly all light samples, and equally bright parts with 50 hardly any. 20% of the light from bright directions
came from where light samples are rarer than BSDF samples (`--field-report` prints this as `thin`).

With `arrival`, rays from the middles of the inserted objects measure what arrives from each Gaussian, a_i = the solid angle it covers from there, less what others hide.
a_i then replaces the projected area: Lbar becomes the mean radiance that arrives at the objects, and P_i is proportional to a_i max(0, L_i - K Lbar). This is the sampling table of an
environment map, MIS compensation included, but stored on the Gaussians, so that near lights keep their parallax. Half of the 65,000 rays (`--field-aim-rays`) are light samples and half go anywhere;
three rounds each aim with the result of the one before. A tenth of the samples stays with the power. It takes 0.1 to 2.4 s on 4 cores, once per placement of the
objects, and is the same on any number of cores. In the fused captures below it changes little. In captures of real rooms (the last table of this section) it decides.

A first version looked only at the middle of each Gaussian. That was no better than power in `lamps`, trained: of 4,862 bright Gaussians only 35 have a visible middle, and
the light samples piled up on them (0.061 of the error of BSDF sampling, by power 0.036, now 0.032). With 16,000 rays instead of 65,000 the lecture room gets 0.15, with 4,000 it gets 0.37.

**Directions from a mixture** (`--field-sampler mixture`, recommended since the evening of 28 December 2026; always with one weight per ray). Even with the lights chosen by what
arrives from them, two problems remain where Gaussians pile up. A lamp of many Gaussians shines evenly out to about three of their standard deviations, because their tails add up to something
opaque, but samples drawn from these Gaussians follow their bell curves and hardly ever reach its rim. And the density of a light sample is a sum over all lights on its ray, often hundreds.
But a light sample is only a direction. Any distribution may stand in for the lights when one is drawn, as long as its density goes into the weights on both sides; the light itself is still collected
from the capture, so the estimator stays unbiased. The rays that measure the arriving light (above) also tell where it comes from. Now they start all over the surfaces of the objects, and each gives one point:
a Gaussian on the ray, picked by its share of the light. The points, weighted with their light less the mean, are split again and again into halves with the same light, along the
direction in which a group is widest as seen from the objects, until there are about 512 groups (`--field-mixture N`; the number is not critical). Each group becomes one Gaussian with the mean and twice the covariance of its points, so that
neighbours add up to an even density. Three rounds of 8,000, 16,000 and 33,000 rays each aim with the mixture of the one before. `--field-mixture-out F` writes the mixture as a table.

The mixture is a map of the light, as path guiding learns it, but in space: near lights keep their parallax, and the density of a direction is the same closed-form line integral as for the capture's
own Gaussians, summed over a few dozen of them however many Gaussians a lamp has.

**Weighed at every point** (since 29 December 2026; `--field-mixture-weigh 0` turns it off, `cosine` in place of `0` leaves out the distance). The mixture is so small that all of its Gaussians can be weighed anew at every point to be lit: the light of each, times the cosine at the
receiver, over the squared distance, both softened by the size of the Gaussian (`weigh()` in `gaussian_field.cpp`). It takes 0.65 microseconds for 512 Gaussians. Light samples then go to near lights more often and hardly ever
below the horizon of the surface, where half of them went before. That lowers the error per sample, and each sample costs more, because hardly any light sample is dropped before its ray is traced.

What the two steps bring at equal time (95% intervals; the studies of the tables below):

| Capture | mixture against lights by what arrives | weighed at every point against the same everywhere |
|---|---:|---:|
| `lamps` | 1.25 [1.20, 1.31] | 0.70 [0.63, 0.78] |
| `panels` | 1.06 [1.00, 1.12] | 0.71 [0.67, 0.75] |
| `window` | 1.01 [0.97, 1.05] | 1.07 [1.05, 1.10] |
| `uplight` | 1.05 [1.00, 1.11] | 0.99 [0.95, 1.03] |
| `glow` | 0.87 [0.85, 0.90] | 0.63 [0.60, 0.65] |
| `lamps, clipped` | 0.98 [0.96, 1.00] | 0.93 [0.90, 0.95] |
| `panels, clipped` | 1.39 [1.33, 1.45] | 1.05 [1.01, 1.09] |
| `window, clipped` | 0.98 [0.95, 1.03] | 0.97 [0.94, 0.99] |
| `uplight, clipped` | 1.03 [0.99, 1.07] | 1.03 [0.99, 1.07] |
| Lamps, trained from HDR photos | 0.27 [0.23, 0.31] | 0.77 [0.72, 0.83] |
| Lamps, trained from ordinary photos | 0.96 [0.88, 1.04] | 0.79 [0.74, 0.85] |
| Lamps, trained from plain photos | 0.95 [0.87, 1.04] | 0.81 [0.73, 0.90] |
| Panels, trained from HDR photos | 0.66 [0.62, 0.69] | 0.79 [0.76, 0.84] |
| Panels, trained from ordinary photos | 0.86 [0.81, 0.92] | 0.97 [0.95, 0.99] |
| Panels, trained from plain photos | 0.91 [0.86, 0.96] | 0.98 [0.93, 1.06] |
| Window, trained from HDR photos | 0.92 [0.82, 1.03] | 0.98 [0.89, 1.08] |
| Window, trained from ordinary photos | 0.92 [0.85, 1.00] | 0.89 [0.84, 0.96] |
| Window, trained from plain photos | 0.89 [0.86, 0.92] | 0.94 [0.89, 0.99] |
| Glow, trained from HDR photos | 0.90 [0.87, 0.93] | 0.65 [0.59, 0.71] |
| Glow, trained from ordinary photos | 0.88 [0.86, 0.90] | 0.64 [0.59, 0.68] |
| Glow, trained from plain photos | 0.88 [0.83, 0.93] | 0.66 [0.65, 0.67] |
| Classroom, HDR photos | 0.81 [0.79, 0.83] | 0.85 [0.81, 0.89] |
| Classroom, ordinary photos | 1.02 [0.96, 1.08] | 0.84 [0.79, 0.88] |
| Classroom, plain photos | 0.96 [0.92, 1.00] | 0.80 [0.77, 0.84] |
| Conference room, HDR photos | 0.81 [0.78, 0.83] | 0.80 [0.78, 0.83] |
| Conference room, ordinary photos | 1.02 [0.97, 1.06] | 0.95 [0.87, 1.05] |
| Conference room, plain photos | 1.07 [1.01, 1.14] | 0.91 [0.87, 0.96] |
| Lecture room, HDR photos | 0.68 [0.65, 0.71] | 0.80 [0.76, 0.83] |
| Lecture room, ordinary photos | 1.10 [1.01, 1.21] | 0.93 [0.84, 1.02] |
| Lecture room, plain photos | 1.07 [1.01, 1.13] | 0.95 [0.93, 0.98] |

The cosine alone, which path guiding has added to such mixtures before ([notes](LITERATURE_REVIEW.md#guiding-by-the-place-that-light-comes-from-29-december-2026)), changes the error to 0.65-1.04x that of the unweighed
mixture in the fused rooms and to 0.74-0.85x in the real ones. The distance adds almost nothing there (0.94-1.06x and 0.98-1.02x), because the lamps are
far from the objects (`benchmarks/results/mixture_weights`). It counts once a light is near (`benchmarks/near_study.py`): with a lamp 24 cm above one of the objects, the error is
0.92x [0.86, 0.98] that with the cosine alone, and with a window 13 cm beside them 0.81x [0.74, 0.89].

The size of the mixture is not critical (`benchmarks/results/mixture_settings`): 

| relMSE relative to BSDF sampling | `lamps`, fused | `window`, fused | `panels`, fused, clipped | `lamps`, each of 1000 overlapping Gaussians | lecture room, HDR photos |
|---|---:|---:|---:|---:|---:|
| 64 Gaussians | 0.009 | 0.10 | 0.28 | 0.042 | 0.086 |
| 256 Gaussians | 0.008 | 0.11 | 0.32 | 0.037 | 0.068 |
| **512 Gaussians, 65,000 rays (default)** | **0.009** | **0.11** | **0.38** | **0.036** | **0.061** |
| 1024 Gaussians | 0.010 | 0.12 | 0.47 | 0.037 | 0.063 |
| 512 Gaussians, 16,000 rays | 0.009 | 0.11 | 0.39 | 0.040 | 0.076 |
| 512 Gaussians, 262,000 rays | 0.009 | 0.11 | 0.38 | 0.035 | 0.062 |
| lights by what arrives, for comparison | 0.010 | 0.10 | 0.27 | 0.42 | 0.12 |
| the same, one of 4 light samples | 0.009 | 0.12 | 0.35 | 0.49 | 0.086 |

**Resampled light samples** (`--field-candidates M`, for comparison). Resampled importance sampling (Talbot et al. 2005), which ReSTIR builds on: of M light samples one is traced, picked by what
it would bring if nothing but the light it samples stood in the way, times its MIS weight (not with `mixture` or `map`). All M count in the MIS weights, on BSDF rays too. With one weight per Gaussian a candidate is cheap, as its density has a closed
form. With one weight per ray it takes the traversal that finds the lights on its ray.

**Evaluation of bounce and shadow rays** (`--field-eval`): `exact`; `single` (one
Gaussian, drawn by contribution, stands for the ray's sum, so one MIS weight per ray);
`stochastic` (stochastic transparency for bounce and shadow rays); `hybrid` (stochastic
bounce rays, exact shadow rays). All are unbiased. **In fused captures none beats `exact` at equal
time**: they save little time and add more noise than that buys. In trained captures `stochastic` does.
`exact` stays the default.

relMSE on the inserted objects relative to BSDF sampling, 3 s per render on 4 cores of an otherwise idle Intel Xeon, 16 paired seeds (`benchmarks/results/rooms_mixture`, 29 December
2026). On an AMD EPYC 9554 the error of compensated selection relative to BSDF sampling differs by at most 13% (`rooms_rays`):

| Method | lamps | panels | window | uplight | glow | lamps, clipped | panels, clipped | window, clipped | uplight, clipped |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| BSDF sampling | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| BSDF sampling, stochastic rays | 1.01 | 1.03 | 1.02 | 1.01 | 1.06 | 1.12 | 1.04 | 1.09 | 1.02 |
| MIS, one weight per Gaussian, power (stage 2a) | 0.049 | 0.19 | 0.25 | 0.36 | 1.04 | 1.11 | 0.71 | 0.93 | 0.40 |
| the same, one of 16 light samples (resampling) | 0.020 | 0.069 | 0.25 | 0.35 | 1.42 | 2.40 | 0.64 | 1.49 | 0.40 |
| MIS, one weight per Gaussian, light tree, binned splits (`tree_builds`) | 0.066 | 0.27 | 0.37 | 0.66 | 1.75 | 2.00 | 1.28 | 1.53 | 0.75 |
| MIS, one weight per Gaussian, lamps by threshold | 0.022 | 0.090 | 0.14 | 0.55 | 0.99 | 1.14 | 0.26 | 0.82 | 0.71 |
| the same, one of 16 light samples | 0.010 | 0.037 | 0.18 | 0.78 | 1.02 | 1.80 | 0.24 | 1.28 | 1.06 |
| MIS, one weight per Gaussian, compensated | 0.024 | 0.090 | 0.14 | 0.27 | 0.89 | 0.93 | 0.35 | 0.66 | 0.30 |
| the same, one of 16 light samples | 0.010 | 0.037 | 0.17 | 0.23 | 1.11 | 1.87 | 0.35 | 1.08 | 0.26 |
| MIS, one weight per Gaussian, compensated + tree | 0.018 | 0.078 | 0.16 | 0.28 | 0.88 | 1.06 | 0.45 | 0.84 | 0.31 |
| MIS, one weight per ray, power | 0.023 | 0.13 | 0.17 | 0.26 | 1.06 | 1.40 | 0.66 | 0.96 | 0.33 |
| MIS, one weight per ray, light tree, median splits | 0.036 | 0.22 | 0.33 | 0.62 | 1.87 | 2.94 | 1.22 | 1.87 | 0.74 |
| MIS, one weight per ray, lamps by threshold | 0.009 | 0.054 | 0.10 | 0.55 | 1.01 | 1.17 | 0.22 | 0.83 | 0.74 |
| MIS, one weight per ray, compensated | 0.010 | 0.057 | 0.093 | 0.18 | 0.79 | 1.06 | 0.28 | 0.62 | 0.22 |
| MIS, one weight per ray, compensated + tree | 0.011 | 0.058 | 0.13 | 0.21 | 0.87 | 1.56 | 0.46 | 0.98 | 0.24 |
| MIS, one weight per ray, compensated, by arriving light | 0.009 | 0.048 | 0.098 | 0.17 | 0.81 | 1.07 | 0.26 | 0.62 | 0.20 |
| MIS, directions from the mixture, the same everywhere | 0.011 | 0.051 | 0.098 | 0.18 | 0.71 | 1.05 | 0.36 | 0.61 | 0.21 |
| **MIS, directions from the mixture, weighed at every point** | **0.008** | **0.036** | **0.11** | **0.18** | **0.44** | **0.97** | **0.37** | **0.59** | **0.21** |
| same, stochastic bounce rays (`hybrid`) | 0.010 | 0.039 | 0.11 | 0.21 | 0.48 | 1.04 | 0.38 | 0.62 | 0.24 |
| same, stochastic bounce and shadow rays (`stochastic`) | 0.010 | 0.040 | 0.11 | 0.21 | 0.48 | 1.06 | 0.39 | 0.63 | 0.25 |
| MIS, directions from one map per object | 0.064 | 0.14 | 0.11 | 0.18 | 0.57 | 0.98 | 0.39 | 0.55 | 0.20 |
| MIS, directions from eight maps per object | 0.12 | 0.23 | 0.16 | 0.22 | 0.60 | 0.99 | 0.55 | 0.59 | 0.25 |

- **Use `--field-compensation 1 --field-sampler mixture`.** It beats plain MIS and BSDF sampling in all nine captures, BSDF sampling with HDR by 9.5 to 127 times where lamps, panels or a window
  light the objects. In the clipped `lamps` it is hardly better than BSDF sampling (0.97x, 95% interval 0.95-1.00): light samples lower the error per sample (0.58x), but cost nearly as much.
- Compensation beats plain MIS in all nine cases with both kinds of weights (0.48-0.86x and 0.42-0.76x, every interval below 1).
- One weight per ray improves compensated selection in seven captures (0.43-0.88x), changes little in the clipped `window` (0.95x) and costs 1.15x in the clipped `lamps`. Without compensation it can cost more than it
  gains (1.26x there), because the density then runs over all Gaussians.
- Lights chosen by what arrives change little here (0.84-1.05x). Other discs hide up to 75% of the power in `lamps`, but fusion covers all parts of a lamp evenly, so light samples go to the right places anyway.
- The mixture, weighed at every point, lowers the error per sample in all nine captures (0.51-0.92x that of compensated selection by power), but takes more time. At equal time it pays off where light comes from all
  sides or from several lamps (0.56x in `glow`, 0.63x in `panels`, 0.77x in `lamps`), and costs more than it brings in `window` (1.13x) and the clipped `panels` (1.33x). It is made for captures whose Gaussians overlap (below).
- The tree gains only with one weight per Gaussian and where small lamps are at different distances
  (0.75x in `lamps`, 0.87x in `panels`, HDR). With one weight per ray it never does (1.02-1.65x).
- Resampling (one of 16 light samples is traced) helps standard MIS where the nearest of several small lamps matters most (0.36-0.41x in `lamps` and `panels`) and raises its error elsewhere (up to 2.17x).
  Together with compensation, and with the best of 4, 16 and 64 light samples in each capture (`benchmarks/results/resampling_settings`), it comes closest to ours here: 0.75x our error in the clipped `panels` (4 samples),
  0.92-1.05x in `panels` (16), `uplight` and the clipped `lamps` and `window` (4), and 1.2-1.6x in `lamps` (16), `window`, `glow` and the clipped `uplight` (4). Where Gaussians pile up it falls far behind: 2.9x our error in the
  conference room and 4.4x in the classroom (16), 5.8x in the lecture room (64), 16x and 3.3x in `lamps` and `window` trained from HDR photos (64 and 4), and 28x with 1000 overlapping Gaussians (64).
- Lamps found by a perfect threshold are as good a choice where lamps or a window light the objects (ours has 0.66-1.66x their error), and have more than three times our error where a bright patch
  of ceiling does (`uplight`).
- Maps of the light at the objects are about as good where the sources are large or clipped (1.30x our error in `glow`, 1.03x in `window`, 1.02x in `uplight`, 0.94-1.04x in the clipped captures), and far behind
  where they are small (4.0x in `panels`, 8.1x in `lamps`).
- Clipped captures lose most of the benefit: their lamps are no longer much brighter than the walls.
- K = 0, a mixture fitted to all light, as in path guiding, has 1.8 to 4.5 times the error in all twelve HDR captures (`benchmarks/results/kappa_zero`). Above that K is not critical (`benchmarks/results/kappa_mixture`): from 1 to 4 the error changes little, and 8 is worse in `uplight`.

Where Gaussians overlap, the weights decide, and then where light samples go (`benchmarks/results/overlap_mixture`, the room `lamps` in HDR, relative to
BSDF sampling at equal time, 3 s per render, 16 paired seeds):

| Each lamp made of | discs side by side | 10 overlapping | 100 overlapping | 1000 overlapping |
|---|---:|---:|---:|---:|
| lights on the ray of a light sample | 27 | 20 | 96 | 975 |
| MIS, one weight per Gaussian, compensated | 0.023 | 0.018 | 0.22 | 2.17 |
| the same, one of 16 light samples | 0.010 | 0.011 | 0.047 | 1.50 |
| MIS, one weight per ray, compensated | 0.010 | 0.012 | 0.031 | 0.52 |
| MIS, one weight per ray, compensated, by arriving light | 0.009 | 0.011 | 0.031 | 0.43 |
| MIS, directions from the mixture, the same everywhere | 0.011 | 0.011 | 0.012 | 0.042 |
| **MIS, directions from the mixture, weighed at every point** | **0.008** | **0.008** | **0.008** | **0.034** |
| MIS, directions from one map per object | 0.064 | 0.053 | 0.067 | 0.22 |

With our mixture the noise of a sample no longer depends on what a lamp consists of: at equal sample counts the error is 0.0035-0.0041x that of BSDF sampling. With 1000 Gaussians in each lamp a sample
takes 4.4 times as long as with discs, because every ray into a lamp blends all of them.

**In captures trained by 3DGS** this decides everything (`benchmarks/results/trained_mixture`, relative to BSDF sampling at equal time, 10 s per render on 4 cores, 10 paired seeds):

| Method | lamps, HDR | lamps, ordinary | lamps, plain | panels, HDR | panels, ordinary | panels, plain | window, HDR | window, ordinary | window, plain | glow, HDR | glow, ordinary | glow, plain |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| BSDF sampling | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| BSDF sampling, stochastic rays | 0.95 | 0.96 | 0.98 | 0.93 | 0.97 | 0.96 | 0.86 | 0.91 | 0.92 | 0.91 | 0.97 | 0.92 |
| MIS, one weight per Gaussian, power (stage 2a) | 0.70 | 1.05 | 1.14 | 0.87 | 1.00 | 0.96 | 0.50 | 0.96 | 1.14 | 1.15 | 1.16 | 1.12 |
| the same, one of 16 light samples (resampling) | 0.15 | 1.52 | 1.38 | 0.38 | 0.71 | 0.69 | 0.31 | 1.14 | 1.33 | 1.44 | 1.43 | 1.34 |
| MIS, one weight per Gaussian, light tree, binned splits (`tree_builds`) | 1.01 | 1.70 | 1.58 | 1.27 | 1.53 | 1.51 | 0.95 | 1.60 | 1.63 | 1.99 | 1.81 | 1.80 |
| MIS, one weight per Gaussian, lamps by threshold | 0.63 | 1.01 | 1.13 | 0.80 | 0.74 | 0.79 | 0.37 | 0.85 | 1.10 | 1.08 | 1.28 | 1.25 |
| the same, one of 16 light samples | 0.13 | 1.31 | 1.28 | 0.35 | 0.42 | 0.45 | 0.27 | 1.01 | 1.16 | 1.10 | 1.63 | 1.57 |
| MIS, one weight per Gaussian, compensated | 0.60 | 0.90 | 1.06 | 0.83 | 0.77 | 0.83 | 0.37 | 0.81 | 1.06 | 1.11 | 1.13 | 1.11 |
| the same, one of 16 light samples | 0.13 | 1.29 | 1.22 | 0.35 | 0.45 | 0.45 | 0.26 | 1.06 | 1.20 | 1.40 | 1.40 | 1.34 |
| MIS, one weight per Gaussian, compensated + tree | 0.63 | 1.02 | 1.15 | 0.77 | 0.83 | 0.78 | 0.43 | 0.97 | 1.15 | 1.23 | 1.23 | 1.30 |
| MIS, one weight per ray, power | 0.046 | 1.07 | 1.13 | 0.15 | 0.43 | 0.38 | 0.13 | 0.74 | 0.79 | 1.05 | 1.06 | 0.97 |
| MIS, one weight per ray, light tree, median splits | 0.12 | 1.95 | 1.96 | 0.28 | 0.74 | 0.66 | 0.23 | 1.34 | 1.31 | 1.76 | 1.75 | 1.54 |
| MIS, one weight per ray, lamps by threshold | 0.042 | 1.36 | 1.22 | 0.12 | 0.26 | 0.26 | 0.095 | 0.76 | 0.87 | 1.03 | 1.37 | 1.25 |
| MIS, one weight per ray, compensated | 0.039 | 0.88 | 0.97 | 0.12 | 0.29 | 0.25 | 0.086 | 0.57 | 0.69 | 0.79 | 0.87 | 0.80 |
| MIS, one weight per ray, compensated + tree | 0.089 | 1.13 | 1.34 | 0.23 | 0.47 | 0.44 | 0.19 | 0.86 | 1.14 | 1.13 | 1.26 | 1.09 |
| MIS, one weight per ray, compensated, by arriving light | 0.036 | 0.84 | 0.94 | 0.081 | 0.28 | 0.26 | 0.087 | 0.55 | 0.58 | 0.69 | 0.74 | 0.75 |
| MIS, directions from the mixture, the same everywhere | 0.009 | 0.81 | 0.89 | 0.054 | 0.24 | 0.24 | 0.080 | 0.50 | 0.52 | 0.62 | 0.65 | 0.66 |
| **MIS, directions from the mixture, weighed at every point** | **0.007** | **0.64** | **0.72** | **0.042** | **0.23** | **0.24** | **0.079** | **0.45** | **0.49** | **0.40** | **0.41** | **0.44** |
| same, stochastic bounce rays (`hybrid`) | 0.007 | 0.60 | 0.71 | 0.040 | 0.22 | 0.23 | 0.068 | 0.40 | 0.45 | 0.36 | 0.36 | 0.41 |
| same, stochastic bounce and shadow rays (`stochastic`) | 0.004 | 0.58 | 0.70 | 0.032 | 0.20 | 0.21 | 0.067 | 0.41 | 0.40 | 0.32 | 0.34 | 0.35 |
| MIS, directions from one map per object | 0.062 | 0.85 | 0.89 | 0.18 | 0.38 | 0.37 | 0.096 | 0.50 | 0.52 | 0.60 | 0.60 | 0.63 |
| MIS, directions from eight maps per object | 0.12 | 0.80 | 0.88 | 0.25 | 0.52 | 0.50 | 0.13 | 0.52 | 0.54 | 0.59 | 0.62 | 0.64 |

- With HDR photos our method has 13 to 136 times less error than BSDF sampling where lamps, panels or a window light the objects. With one weight per Gaussian most of that is lost, and with one weight per ray but lights chosen by power much of it.
- Its error is below that of BSDF sampling in all twelve captures. From ordinary photos, which clip the lamps, it is 0.23-0.72x that of BSDF sampling.
- The light tree is worse than selection by power in all twelve.
- Stochastic rays (`--field-eval stochastic`) pay off in these captures, because many more Gaussians overlap on a ray: 0.59-0.97x our error.
- All twelve captures were trained twice. In the first set (`benchmarks/results/trained_mixture_even`, measured on another machine, before the mixture was weighed at every point) the error of the row "the same everywhere" differs by at most 9%, that of compensated selection by power with one weight per ray by up to 33%: what training makes of a lamp hardly matters to the mixture.

**In captures of three real rooms** (`benchmarks/real_rooms.py`), trained from public HDR photos (`benchmarks/results/real_mixture`) and from the same photos clipped as ordinary ones are (`benchmarks/results/real_other`),
relative to BSDF sampling at equal time, 10 s per render on 4 cores, 10 paired seeds:

| Method | classroom, HDR | classroom, ordinary | classroom, plain | conference room, HDR | conference room, ordinary | conference room, plain | lecture room, HDR | lecture room, ordinary | lecture room, plain |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| BSDF sampling | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| BSDF sampling, stochastic rays | 1.31 | 1.09 | 1.17 | 1.23 | 0.94 | 0.97 | 1.64 | 1.39 | 1.48 |
| MIS, one weight per Gaussian, power (stage 2a) | 0.72 | 1.15 | 1.30 | 0.88 | 1.10 | 1.08 | 1.09 | 1.03 | 1.08 |
| the same, one of 16 light samples (resampling) | 0.23 | 1.50 | 1.60 | 0.44 | 1.39 | 1.38 | 0.46 | 1.18 | 1.16 |
| MIS, one weight per Gaussian, light tree, binned splits (`tree_builds`) | 0.99 | 1.99 | 2.02 | 1.29 | 1.78 | 1.68 | 1.15 | 1.22 | 1.31 |
| MIS, one weight per Gaussian, lamps by threshold | 0.62 | 1.06 | 1.18 | 0.80 | 1.04 | 0.98 | 1.12 | 1.02 | 1.06 |
| the same, one of 16 light samples | 0.20 | 1.20 | 1.40 | 0.38 | 1.40 | 1.30 | 0.45 | 1.01 | 1.05 |
| MIS, one weight per Gaussian, compensated | 0.54 | 1.11 | 1.23 | 0.77 | 1.04 | 1.05 | 1.09 | 1.04 | 1.03 |
| the same, one of 16 light samples | 0.18 | 1.44 | 1.53 | 0.38 | 1.34 | 1.32 | 0.44 | 1.06 | 1.11 |
| MIS, one weight per Gaussian, compensated + tree | 0.45 | 1.37 | 1.59 | 0.73 | 1.18 | 1.23 | 0.76 | 1.10 | 1.17 |
| MIS, one weight per ray, power | 0.21 | 1.37 | 1.44 | 0.39 | 1.30 | 1.34 | 0.67 | 1.16 | 1.23 |
| MIS, one weight per ray, light tree, median splits | 2.28 | 2.68 | 2.96 | 0.72 | 2.09 | 2.18 | 1.43 | 1.61 | 1.69 |
| MIS, one weight per ray, lamps by threshold | 0.13 | 1.12 | 1.26 | 0.29 | 1.19 | 1.19 | 0.57 | 1.00 | 1.01 |
| MIS, one weight per ray, compensated | 0.11 | 1.06 | 1.26 | 0.28 | 1.13 | 1.18 | 0.56 | 1.04 | 1.08 |
| MIS, one weight per ray, compensated + tree | 0.12 | 1.67 | 2.02 | 0.35 | 1.56 | 1.65 | 0.50 | 1.36 | 1.36 |
| MIS, one weight per ray, compensated, by arriving light | 0.064 | 1.05 | 1.16 | 0.20 | 1.07 | 1.06 | 0.12 | 0.93 | 0.96 |
| MIS, directions from the mixture, the same everywhere | 0.052 | 1.07 | 1.11 | 0.16 | 1.08 | 1.13 | 0.078 | 1.02 | 1.02 |
| **MIS, directions from the mixture, weighed at every point** | **0.044** | **0.90** | **0.89** | **0.13** | **1.03** | **1.03** | **0.063** | **0.95** | **0.97** |
| same, stochastic bounce rays (`hybrid`) | 0.054 | 0.98 | 1.03 | 0.15 | 0.93 | 1.06 | 0.11 | 1.24 | 1.33 |
| same, stochastic bounce and shadow rays (`stochastic`) | 0.064 | 0.95 | 1.01 | 0.16 | 0.97 | 0.98 | 0.12 | 1.24 | 1.41 |
| MIS, directions from one map per object | 0.12 | 0.88 | 0.92 | 0.27 | 1.01 | 1.00 | 0.23 | 0.93 | 0.92 |
| MIS, directions from eight maps per object | 0.17 | 0.89 | 0.95 | 0.35 | 0.95 | 0.96 | 0.28 | 0.91 | 0.91 |

- With HDR photos all steps count, and ours has the lowest error in all three rooms, below that of every other row with a 95% interval: 7.7 to 23 times less than BSDF sampling. Plain MIS gains at most 1.4 times.
- The rays that measure the arriving light take 0.1 to 1.8 s before the rendering and are not part of the 10 s.
- Stochastic rays do not pay off here. They save about as much time as in the captures above, but the Gaussians on one ray differ more in brightness: one sample of BSDF
  sampling gets 34 to 72% noisier, against 1 to 6% there.
- **With ordinary photos of real rooms there is little to gain.** Their lamps are clipped at white and light comes from everywhere. Ours has 0.89-1.03x the error of BSDF sampling, one map per object 0.88-1.01x, and plain MIS
  1.03-1.30x. Better: take HDR photos.
- At 12 other places in the three rooms (HDR, `benchmarks/results/real_places`) ours has 3.3 to 33 times less error than BSDF sampling.
- The smoother the objects, the less there is to gain, because BSDF rays find the lamps themselves. With all three objects of the same material (`benchmarks/results/materials`), ours has this many times less error than
  BSDF sampling in `lamps` and in the lecture room: matte 345 and 88, plastic of roughness 0.35 248 and 42, metal of roughness 0.5 106 and 13, of 0.25 18 and 3.6, and of 0.1, nearly a mirror, 1.8 and 1.5. Down to 0.25 no other method
  has less error. At 0.1 lamps by threshold have 0.63x our error in `lamps` and the same in the lecture room.
- With the Stanford dragon in place of the three objects (871,306 triangles, 75 cm long, plastic; `benchmarks/results/dragon`) ours has the lowest error in all four captures tried: 190 times less than BSDF sampling in `lamps`,
  42 times in the lecture room, 36 in the classroom and 12 in the conference room. Its folds hide the lamps from parts of it, which the light samples do not know.
- The gain hardly depends on how long a render takes (`benchmarks/results/convergence`): from 0.5 to 32 s ours has 99 to 154 times less error than BSDF sampling in `lamps` and 15 to 22 times in the lecture room.
- One mixture reaches some decimetres: fitted to the light 0.25 or 0.5 m beside the objects, it changes the error by at most 2% on average. At 1 m the error is 14% higher, at 1.5 m 25% (`benchmarks/results/reach`).

The earlier runs `rooms_sampling`, `rooms_sampling_uplight`, `kappa` and `kappa_uplight` had one weight per
Gaussian only. They also contain `single`.

`benchmarks/field_study.py` produces these numbers. It interleaves everything, because the speed of a shared
machine drifts: a first version ran each method's seeds as a block, and the same method came out 1.4x apart
in two runs whose errors per sample were identical. With all seeds of a capture in a row, one ratio
still came out as 0.97 and as 1.20. Now every seed runs all methods on all captures.

## Check for bias in whole captures

The references of the studies are rendered with our method. If it were biased, every other method would look worse than it is.
`benchmarks/bias_check.py` therefore renders a capture for a long time with BSDF sampling, which samples no lights and
so cannot share such a mistake, and also with ours, and compares the light on the objects
(`benchmarks/results/bias_mixture`):

| Capture | BSDF sampling / ours | 95% interval | BSDF sampling, 4 cores | ours |
|---|---:|---:|---:|---:|
| `lamps` | 0.9982 | 0.9970-0.9994 | 600 s | 120 s |
| `lamps`, repeated | 0.9999 | 0.9991-1.0007 | 1200 s | 240 s |
| `lamps`, each lamp made of 1000 overlapping Gaussians | 0.9989 | 0.9972-1.0007 | 600 s | 120 s |
| `lamps`, trained, HDR photos | 0.9992 | 0.9966-1.0018 | 600 s | 120 s |
| `uplight` | 1.0001 | 0.9998-1.0004 | 600 s | 240 s |
| conference room, trained, HDR photos | 0.9997 | 0.9985-1.0009 | 600 s | 240 s |
| `lamps`, clipped | 1.0000 | 0.9999-1.0001 | 600 s | 600 s |

One in twenty 95% intervals misses 1 even without a bias, and here one does. The rule, fixed before the other results were in: such a capture is repeated with new random numbers and twice the time, and both runs are reported
(`benchmarks/results/bias_mixture_again`). That interval contains 1. The three captures of `lamps` with HDR were rendered with the same random numbers, so their deviations depend on each other.

`benchmarks/point_check.py` is much sharper, for matte surfaces lit directly by the capture. A white square of 1 cm takes the place of the objects, and its light with our method is compared with the sum over pictures of the capture
that are taken from there in all directions, which need no light sampling (`benchmarks/results/bias_points`). At 36 points on the objects in six captures the two differ by at most 0.04%. The standard error is
0.03% or less at all but three points of the lecture room (0.05% at two, 0.15% at one). A point where the two differ by more than three standard errors, or where that error is above 0.1%, is measured again with new random numbers, more pictures and more renders
(`benchmarks/results/bias_points_again`). This happened to one in the conference room (0.9996, 3.6 standard errors; again: 0.9998, 1.7 standard errors) and to the one with 0.15% in the lecture room (again: 1.0001, with 0.04%).

## Baselines in the same renderer

`--field-lighting` replaces the field as the light on objects; the camera still sees it.

| Mode | Stands for | Simplification to state in a paper |
|---|---|---|
| `envmap` | LightHarmony3D-style: one environment map at the insertion point (`--field-probe`) | theirs is generated by a network; ours is the capture itself, the best case for the method |
| `bright` | GaSLight-style: Gaussians above a threshold emit, the rest only block | GaSLight turns the rest into diffuse surfaces lit by the emitters; ours drops their light |
| `points` | 3DIS-style: N point lights | theirs are optimized; ours are drawn by power and share one energy factor matched at the probe |

`--field-nee-threshold` with full MIS stands for GraftRay's emitter sampling, given a
perfect lamp mask.

`--field-sampler map` stands for path guiding, which learns for each region of a scene from which directions light comes. Here one
map per object is measured in advance (`--field-aim-rays N` rays from points all over the object, `--field-map-texel-rays` of them through each texel), less its mean as in
MIS compensation. A light sample is a direction drawn from the map, and brings back all light along it; its density is a table lookup.
`--field-map-cells C` cuts each object's bounding box into C^3 parts with a map of their own. Ours has the advantage that lights are where they are: small lamps near
an object of 40 cm lie in different directions from its two sides, and a map has to spread them over all of these. First comparison (relMSE
relative to BSDF sampling at equal time, 3 s on 4 cores, 4 seeds, `benchmarks/results/map_settings`):

| Method | rays | `lamps`, fused | `window`, fused |
|---|---:|---:|---:|
| **by arriving light (ours)** | 65,000 | **0.009** | **0.096** |
| one map per object, 4 / 16 / 64 rays per texel | 65,000 | 0.35 / 0.55 / 0.33 | 0.24 / 0.13 / 0.16 |
| one map per object, 16 / 64 rays per texel | 524,000 | 0.29 / 0.064 | 0.11 / 0.11 |
| eight maps per object, 16 / 64 rays per texel | 524,000 | 0.16 / 0.11 | 0.12 / 0.16 |
| 64 parts per object, 16 / 64 rays per texel | 4,190,000 | 0.10 / 0.08 | 0.14 / 0.16 |

The studies use the third line with 64 rays per texel (`map_ray` in `field_study.py`) and the fourth (`maps_ray`).

## Relighting the capture (stage 5b)

`--field-receivers` renders what captured surfaces *receive*: the first Gaussian a
camera ray stops at becomes a white diffuse receiver, oriented by its shortest axis, and
inserted geometry in front of it is ignored. Rendered with and without the objects at the
same seed, the ratio E1 / E0 multiplies the captured pixel: shadows, blocked light and
light reflected by the object, without a proxy mesh or an albedo estimate.

Trained surfaces need `--receiver-clear D` (we use 10 cm everywhere). They are several layers thick, and
their own layers would hide the light: the capture within D of the receiver is ignored (objects
still count, so contact shadows remain). And their Gaussians face in all directions, on the table
of the trained `lamps` 17 degrees off at the median and 55 for a tenth of them: the normal is the
shortest axis of all Gaussians within D taken together, there 5 and 9 degrees off. This lowers the error of
the predicted change in the trained `lamps` from 0.153 to 0.112, where the fused capture has 0.111
(0.102 without it). Features thinner than D, such as the side of the table top, get the direction of
their surroundings.
The two renders must choose lights in the same way, or their noise does not cancel. In real rooms power misleads here too:
with `--field-sampler arrival` and the middles of the objects given in both renders (`--field-aim-at X,Y,Z`, once for each), the noise on the table in front of them is half as high in the lecture room.
`benchmarks/insertion_study.py` does this by power and scores it against path-traced truth. The truth of `uplight` needs
`--truth-time 1200`: where noise exceeds the threshold of 5%, it passes for an effect of the objects.
Glossy captured surfaces are treated as diffuse, and the object does not see its own
shadow on the capture.

relMSE on the objects against path-traced truth (4x4 block averages), and in brackets the
RMS error of the predicted change on the capture:

| Lighting | lamps | panels | window | uplight | glow |
|---|---:|---:|---:|---:|---:|
| ignoring the objects | (0.28) | (0.31) | (0.36) | (0.50) | (0.31) |
| **field (ours)** | 0.006 (0.11) | 0.007 (0.07) | 0.011 (0.09) | 0.005 (0.10) | 0.018 (0.06) |
| environment map | 0.058 (0.13) | 0.073 (0.10) | 0.025 (0.11) | 0.016 (0.13) | 0.021 (0.07) |
| bright Gaussians only | 0.278 (0.16) | 0.147 (0.09) | 0.416 (0.26) | 0.076 (0.28) | 0.772 (0.31) |
| 1024 point lights | 0.043 (0.17) | 0.023 (0.19) | 0.391 (0.19) | 0.007 (0.19) | 0.031 (0.17) |
| field, clipped capture | 0.039 (0.13) | 0.096 (0.19) | 0.062 (0.15) | 0.006 (0.10) | 0.018 (0.06) |
| **field, trained capture, HDR photos** | 0.005 (0.11) |  | 0.011 (0.09) |  |  |
| environment map, trained capture, HDR photos | 0.039 (0.13) |  | 0.026 (0.10) |  |  |
| field, trained capture, ordinary photos | 0.035 (0.12) |  | 0.060 (0.15) |  |  |

Clipped input makes the objects 24-39% too dark in the three rooms whose lamps clip
strongly, whatever the lighting model.

## Radiance of trained captures

3DGS trained on photographs stores display values. `<GaussianField transfer="srgb">`
decodes them; without it dark surfaces emit several times too much. `gain` scales the
radiance. See [CAPTURES.md](CAPTURES.md).

## Tests

`tests/test_gaussian_estimators.cpp` (stage 5):

| Test | Checks |
|---|---|
| `field_stochastic_hits_follow_compositing_weights` | stochastic transparency stops at Gaussian i with probability T_i alpha_i; exclusion |
| `field_estimators_are_unbiased` | 32 combinations of evaluation, selection, tree build, compensation, threshold, unit of the MIS weights and resampling, under each strategy, against quadrature |
| `field_direction_pdf_is_the_density_of_light_samples` | one weight per ray: directions of light samples follow the summed density (chi-square over the sphere), which integrates to the share of valid samples; selection by power, by arriving light, by the tree, and directions from the mixture (weighed at every point by angle and distance, by the angle alone, or not) and from a map, with and without compensation |
| `field_ray_weights_survive_overlapping_lamps` | a lamp of 400 overlapping Gaussians cut by a plate, 200 more hidden: both units agree with BSDF sampling, and one weight per ray has less than half the noise |
| `field_arrival_counts_the_light_that_gets_out` | a lamp of 300 Gaussians on top of each other, one of 3 and a hidden one: selected in proportion to what arrives from them by quadrature; probabilities, the mean radiance, repeatability, and the same light as BSDF sampling with less noise than by power, and no more than with a map of the light at that very point; directions from a mixture have less noise still |
| `field_arrival_looks_from_every_object` | two objects on either side of a dark wall with a lamp each: both lamps get half of the light samples |
| `field_ray_weights_count_lights_behind_a_surface` | a glowing cloud cut by a plate: Gaussians behind the surface that a BSDF ray ends on count in its weight; the same with directions from maps and with resampling, which lowers the noise of light sampling; light samples that go below the horizon bring nothing, but count |
| `field_mixture_of_any_size_is_unbiased` | two lamps of 150 overlapping Gaussians each and a wall, in a field that is placed, scaled and turned: with a mixture of 1, 10 or 500 Gaussians the density integrates to 1, comes out the same when fitted again, and all strategies and evaluations agree with BSDF sampling; aim points lie all over the surface of an object; the table that `--field-mixture-out` writes has the same density. Weighed at every point, more light samples go to the lamp above it and to the one that the surface faces, and none to those behind it |
| `field_light_coverage_selects_bright_gaussians` | probabilities sum to 1 over covered Gaussians, are 0 elsewhere, and follow L - K Lbar |
| `field_baseline_lighting_models` | each baseline equals the field where its assumption holds, and differs where it does not |
| `field_receivers_measure_irradiance` | closed-form irradiance of a captured floor, and its shadow |
| `field_receivers_see_past_their_own_surface` | with a clear distance, a receiver behind bright layers of its own surface gets the light of an uncovered one, for every estimator; geometry still blocks it |
| `field_smooth_normals_follow_the_surface` | Gaussians tilted by up to 50 degrees around a plane: with their neighbours they face as the plane does, within 6 degrees; one without neighbours keeps its own normal |
| `field_srgb_transfer_decodes_stored_colours` | a decoded field equals one that stores linear radiance |

Seven injected bugs (farthest hit wins, a wrong single-sample weight, no MIS weight,
exclusion ignored, a positive probability for uncovered Gaussians, compensation applied
to the coverage only, a baseline's field still seen by bounce rays) are all caught. So are
14 in the ray weights: far, occluded or hidden Gaussians left out of the density on either
side, only the sampled one counted, the choice of the field or the receiver's normal
forgotten, light samples that look through surfaces or through Gaussians or stop too early,
dim light weighted on BSDF rays or brought back by light samples, swapped weights, light
counted twice without MIS, stale branch probabilities, a density integral cut off too early.
Three of them first slipped through; the last two tests above, and the across-points test
below with ray weights, were written or sharpened for them. And 14 in selection by arriving light
and in the maps: a wrong density of the measuring rays, a mean or an arrival that ignores what hides
the light, the measurement or the part by power left out, the field's own mean instead of the one that
arrives, rays from one of two objects only, a selection density 10% off; map densities per texel
instead of per solid angle, a transposed or wrongly mirrored map, BSDF rays that keep their full weight,
light samples that end early, a map looked up from the wrong point. One slipped through at first (the
test with two objects was written for it). Three more only cost accuracy, and no test notices them: one or two
rounds of measuring instead of three, and maps from which the mean is not subtracted. And 17 in the mixture that is
weighed at every point and in resampling: weights remembered for another normal or from an earlier mixture, light samples
and densities with different weights, the normal forgotten on either side, a wrong sum over the blocks of sixteen, the scale or
the turn of the placement forgotten, a mixture kept when the lights change, a density 3% off; resampled light samples or BSDF rays
weighted as if there were one candidate, a sum of weights that is not averaged, always the last candidate, the visibility of a single
Gaussian left out, candidates that bring nothing not counted. This last one slipped through at first (the test with the plate has had lights
below the horizon since). One changes a probability that nothing uses, since the density of the whole ray takes its place, and goes unnoticed.

`tests/test_gaussians.cpp`:

| Test | Checks |
|---|---|
| `sh_basis_is_orthonormal_and_matches_reference` | Gram matrix of the 16 basis functions by quadrature; spot values against the reference formulas; clamp at 0 |
| `gaussian_ply_loads_like_the_reference` | a file in the reference layout: sigmoid opacity, clamp, log scales, unnormalized quaternion, channel-major `f_rest`, dropping of invisible Gaussians, loading and placing through a scene file |
| `gaussian_alpha_matches_closed_form` | one rotated anisotropic Gaussian: alpha through the mean and off-axis, segment limits |
| `gaussian_field_matches_brute_force_and_transforms` | 300 random Gaussians, 400 rays: acceleration structure + sorting equals brute force; a transformed field equals the untransformed one in local coordinates |
| `gaussian_field_lights_a_floor` | the field as the only light: floor radiance against quadrature, all strategies |
| `gaussian_field_shadows_a_point_light` | a black Gaussian on a shadow ray passes exactly 1 - opacity |
| `gaussian_field_attenuates_what_is_behind_it` | an emitter seen through a Gaussian |
| `gaussian_emission_sampling_matches_pdf` | the direction density integrates to 1 (outside and inside the Gaussian); the sampler reports it; a chi-square test of sampled directions on a gnomonic grid |
| `gaussian_field_light_sampling_is_unbiased` | 14 overlapping Gaussians (view-dependent colour, a small bright lamp Gaussian, a zero-power Gaussian with a positive SH lobe) and a point light shadowed by them: every strategy and both selections against a quadrature of the field's own trace(); MIS less noisy than BSDF sampling |
| `gaussian_light_tree_selection_is_consistent` | 500 flat, rotated, view-dependent Gaussians under a transform, every tree variant, with and without a normal: probabilities sum to 1 at any point (at most 1 with the receiver bound, and failed selections occur exactly that often), the reported pmf matches, sampled choices pass a chi-square test; a near light beats an equally bright far one, power selection does not care |
| `gaussian_light_tree_mis_weights_match_its_sampling` | a near and a far Gaussian where tree and power selection disagree: every strategy against quadrature, every tree variant |
| `gaussian_light_tree_receiver_bound_is_conservative` | 400 Gaussians at tilted normals: probability zero exactly where a Gaussian's support box lies below the tangent plane, positive wherever it reaches above |
| `gaussian_light_tree_mis_is_consistent_across_points` | rays alternating between two floor points, Gaussians low over the horizon whose probabilities the receiver bound changes more than 2x: MIS and light sampling against each point's quadrature |

Mutation-tested. Stage 1: compositing without sorting, dropping the path
attenuation or the shadow-ray transmittance, a transposed whitening matrix,
coefficient-major `f_rest`. Stage 2: the direction pdf without its t^2
Jacobian, MIS weights without the field's or the Gaussian's selection
probability, a sampled Gaussian blocking its own light, ignoring light-
sampling-only mode, dropping zero-power Gaussians, and sampling with the
whitening matrix instead of its inverse; for the tree, a pmf walk that
swaps the children and MIS weights that use the power pmf while sampling
uses the tree. Stage 2c: MIS weights without the receiver normal, a
per-ray branch memo that is never reset, a horizon bound that ignores the
node's extent, and a plane test without the box's extent or dropped
altogether. Every one is caught. Four first slipped through and led to
better tests: the zero-power test Gaussian's lobe faced away from the
floor; the power-pmf weights were invisible in a scene where both
selections agree (the near/far test was written for it); and the receiver
normal and the memo were invisible while every test shaded a single point
under a single BVH leaf (the across-points test).

What the tests cannot catch, by design: the node estimate only steers
sampling, so a worse estimate (no orientation term, no SH floor, a normal
given to a transmissive surface) changes variance, not the expected value.
Those are judged by the benchmark below.

## A Gaussian scene without a GPU

Training 3DGS needs a CUDA GPU. To run the insertion loop without one,
`benchmarks/points_to_gaussians.py` builds an *unoptimized* stand-in from a
dataset ([DATASETS.md](DATASETS.md)): every few training pixels become a
flat Gaussian on the visible surface, oriented by the normal map, sized by
the pixel footprint (stretched along the view direction at grazing angles)
and coloured with the pixel's HDR radiance. It is crude (blurred edges,
emitters grown at grazing angles, view-dependent effects baked per view),
but it has the right structure: a trained 3DGS `.ply` of the same dataset
replaces it one to one.

`benchmarks/insertion_demo.py` then renders a test view of the Gaussian
scene alone and with the dataset's inserted objects, the field being the
only light, and scores both against the path-traced ground truth in three
regions: the object, its influence region (where the ground truth with and
without the object differ: shadow, reflected light) and the rest.

![Insertion into a Gaussian stand-in of the Cornell box](figures/insertion_demo.png)

`cornell_box` with the blue sphere: 24 training views at 1024 spp, a stand-in
of 154,711 Gaussians (`--stride 3`), test view 1 at 256 spp, 3.5 minutes for
both renders on 4 cores. relMSE against ground truth, mean (median):

| Comparison | object | influence | rest |
|---|---:|---:|---:|
| Gaussian scene vs. the scene it reconstructs | 0.0157 (0.0011) | 0.0086 (0.0005) | 52.8 (0.0013) |
| Gaussian scene + sphere vs. ground truth | 0.0367 (0.0021) | 0.099 (0.0007) | 53.6 (0.0012) |
| Ground truth without the sphere vs. with it | 0.427 (0.13) | 0.106 (0.0016) | 0.0001 (0.00001) |

(relMSE per channel, as in the metrics library. These renders predate
light sampling of the field, stage 2.)

- **Object.** The sphere, lit only by the Gaussian scene, has 12x lower error
  than leaving it out. What remains is mostly noise: the stand-in's lamp is a
  cluster of small bright Gaussians that only BSDF rays find (the speckled
  highlight). That is contribution C1's target.
- **Influence.** 0.099 against 0.106 for ignoring the sphere altogether: the
  sphere's shadow and the blue light it reflects onto the floor and the red
  wall are missing, because the field does not receive light. That is
  contribution C2's target, now measured.
- **Rest.** The median (0.0012) is the stand-in's reconstruction error. The
  mean is 54 because 1% of the pixels carry 93% of it: where the stand-in's
  enlarged lamp (luminance about 9) covers dark ceiling (about 0.08). A mean
  alone would misreport the reconstruction, so the demo reports both.

Reproduce:

```bash
python3 benchmarks/make_dataset.py cornell_box --insert benchmarks/inserts/cornell_blue_sphere.xml \
    --poses jitter --train 24 --test 4 --spp 1024 --width 256 --exposure 1.5
python3 benchmarks/points_to_gaussians.py datasets/cornell_box --stride 3
python3 benchmarks/insertion_demo.py datasets/cornell_box --view 1 --spp 256
```

## Limitations

- One field per scene; the field does not scatter light. The inserted object's
  shadow and reflected light are added by the receiver ratio above, for diffuse
  receivers only.
- The light tree's estimate is a heuristic of the receiver's horizon, not
  of its BSDF: a glossy receiver gets the same probabilities as a diffuse
  one, and its SH term looks at one direction per node rather than bounding
  emission over the cone of directions to it. Its cost (up to 23% of the
  samples in the scenes above) decides whether it pays off at equal time.
- The particle model is what a trained 3DGS shows when ray traced, not a
  continuous volume; a ray's result depends on the order of maximum
  responses, as in 3DGRT.
- CPU traversal: a binary SAH BVH over the Gaussians' support
  boxes and a sort per ray. About 15 s for 256x256 at 16 spp through 155k
  Gaussians on 4 cores. Fast enough for experiments, not for interaction.
