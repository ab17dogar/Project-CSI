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
minimize power times area. The acceleration structure itself now uses a binned SAH.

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
own Gaussians, summed over about 30 of them however many Gaussians a lamp has. relMSE relative to BSDF sampling at equal time in the first tests, before its Gaussians were weighed at every point (3 s and 10 s per render, 8 and 5
paired seeds):

| Capture | by arriving light | mixture of 256 | mixture of 512 | mixture of 1024 | one map per object |
|---|---:|---:|---:|---:|---:|
| `lamps`, fused | 0.009 | 0.010 | 0.011 | 0.011 | 0.063 |
| `window`, fused | 0.096 | 0.107 | 0.101 | 0.098 | 0.109 |
| `lamps`, each of 100 overlapping Gaussians | 0.034 | 0.014 | 0.013 | 0.014 | 0.072 |
| lecture room, trained from HDR photos | 0.137 | 0.089 | 0.090 | 0.080 | 0.235 |
| classroom, trained from HDR photos | 0.056 | 0.047 | 0.047 | 0.049 | 0.105 |

**Weighed at every point** (since 29 December 2026; `--field-mixture-weigh 0` turns it off, `cosine` in place of `0` leaves out the distance). The mixture is so small that all of its Gaussians can be weighed anew at every point to be lit: the light of each, times the cosine at the
receiver, over the squared distance, both softened by the size of the Gaussian (`weigh()` in `gaussian_field.cpp`). It takes 0.65 microseconds for 512 Gaussians. Light samples then go to near lights more often and hardly ever
below the horizon of the surface, where half of them went before. That lowers the error per sample by up to 46%, and each sample costs more, because hardly any light sample is dropped before its ray is traced. The error at equal time, relative to that of
512 Gaussians that count the same everywhere (3 s and 10 s per render, 5 and 4 paired seeds, 95% intervals):

| Capture | 128, weighed | 256, weighed | 512, weighed |
|---|---:|---:|---:|
| `lamps`, fused | 0.66 [0.63, 0.68] | 0.73 [0.69, 0.76] | 0.77 [0.73, 0.81] |
| `panels`, fused | 0.79 [0.73, 0.85] | 0.74 [0.69, 0.79] | 0.70 [0.65, 0.76] |
| `window`, fused | 1.05 [1.03, 1.07] | 1.11 [1.06, 1.16] | 1.11 [1.04, 1.19] |
| `uplight`, fused | 0.94 [0.90, 0.98] | 0.96 [0.91, 1.01] | 1.01 [0.98, 1.04] |
| `glow`, fused | 0.56 [0.49, 0.61] | 0.56 [0.50, 0.62] | 0.62 [0.54, 0.69] |
| `lamps`, fused, clipped | 0.72 [0.69, 0.76] | 0.77 [0.74, 0.80] | 0.83 [0.77, 0.89] |
| `panels`, fused, clipped | 0.85 [0.82, 0.88] | 0.95 [0.91, 0.99] | 1.05 [0.98, 1.10] |
| lecture room, trained from HDR photos | 0.92 [0.84, 0.99] | 0.75 [0.72, 0.80] | 0.65 [0.62, 0.71] |
| classroom, trained from HDR photos | 1.01 [0.95, 1.08] | 0.85 [0.81, 0.90] | 0.81 [0.75, 0.86] |
| conference room, trained from HDR photos | 0.99 [0.98, 1.01] | 0.85 [0.81, 0.88] | 0.82 [0.78, 0.85] |

Real rooms want more Gaussians than idealized ones with one or two simple lamps. 512 stays the default.

**Resampled light samples** (`--field-candidates M`, for comparison). Resampled importance sampling (Talbot et al. 2005), which ReSTIR builds on: of M light samples one is traced, picked by what
it would bring if nothing but the light it samples stood in the way, times its MIS weight (not with `mixture` or `map`). All M count in the MIS weights, on BSDF rays too. With one weight per Gaussian a candidate is cheap, as its density has a closed
form. With one weight per ray it takes the traversal that finds the lights on its ray.

**Evaluation of bounce and shadow rays** (`--field-eval`): `exact`; `single` (one
Gaussian, drawn by contribution, stands for the ray's sum, so one MIS weight per ray);
`stochastic` (stochastic transparency for bounce and shadow rays); `hybrid` (stochastic
bounce rays, exact shadow rays). All are unbiased. **In fused captures none beats `exact` at equal
time**: they save little time and add more noise than that buys. In trained captures `stochastic` does.
`exact` stays the default.

relMSE on the inserted objects relative to BSDF sampling, 3 s per render on 4 cores of an otherwise idle Intel Xeon, 16 paired seeds (`benchmarks/results/rooms_arrival`, 28 December
2026). The same study without selection by arriving light on an AMD EPYC 9554 is in `rooms_rays`; the error of compensated selection relative to BSDF sampling differs by at most 10% there:

| Method | lamps | panels | window | uplight | glow | lamps, clipped | panels, clipped | window, clipped | uplight, clipped |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| BSDF sampling | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| BSDF sampling, stochastic rays | 1.05 | 1.00 | 1.05 | 0.99 | 1.09 | 1.14 | 1.05 | 1.04 | 1.01 |
| MIS, one weight per Gaussian, power (stage 2a) | 0.050 | 0.19 | 0.26 | 0.36 | 1.08 | 1.10 | 0.74 | 0.92 | 0.42 |
| MIS, one weight per Gaussian, light tree (stage 2c) | 0.056 | 0.24 | 0.43 | 0.59 | 1.68 | 1.91 | 1.07 | 1.59 | 0.73 |
| MIS, one weight per Gaussian, lamps by threshold | 0.023 | 0.089 | 0.15 | 0.60 | 1.03 | 1.12 | 0.27 | 0.81 | 0.79 |
| MIS, one weight per Gaussian, compensated | 0.025 | 0.086 | 0.15 | 0.28 | 0.92 | 0.96 | 0.36 | 0.67 | 0.31 |
| MIS, one weight per Gaussian, compensated + tree | 0.020 | 0.075 | 0.17 | 0.30 | 0.92 | 1.14 | 0.45 | 0.82 | 0.35 |
| MIS, one weight per ray, power | 0.022 | 0.13 | 0.17 | 0.28 | 1.13 | 1.42 | 0.68 | 0.94 | 0.33 |
| MIS, one weight per ray, light tree | 0.037 | 0.20 | 0.33 | 0.62 | 2.03 | 3.07 | 1.28 | 1.87 | 0.76 |
| MIS, one weight per ray, lamps by threshold | 0.009 | 0.050 | 0.10 | 0.55 | 1.06 | 1.14 | 0.24 | 0.80 | 0.74 |
| MIS, one weight per ray, compensated | 0.011 | 0.053 | 0.094 | 0.18 | 0.85 | 1.11 | 0.31 | 0.59 | 0.21 |
| MIS, one weight per ray, compensated + tree | 0.012 | 0.054 | 0.13 | 0.21 | 0.92 | 1.59 | 0.49 | 0.95 | 0.26 |
| **MIS, one weight per ray, compensated, by arriving light** | **0.009** | **0.047** | **0.099** | **0.17** | **0.84** | **1.16** | **0.27** | **0.62** | **0.20** |
| same, stochastic bounce rays (`hybrid`) | 0.011 | 0.050 | 0.11 | 0.20 | 0.88 | 1.29 | 0.31 | 0.70 | 0.24 |
| same, stochastic bounce and shadow rays (`stochastic`) | 0.014 | 0.054 | 0.11 | 0.20 | 0.91 | 1.29 | 0.31 | 0.72 | 0.25 |
| MIS, directions from one map per object | 0.066 | 0.13 | 0.11 | 0.18 | 0.60 | 0.97 | 0.39 | 0.54 | 0.22 |
| MIS, directions from eight maps per object | 0.12 | 0.22 | 0.17 | 0.22 | 0.62 | 0.98 | 0.57 | 0.60 | 0.26 |

- **Use `--field-compensation 1 --field-mis ray --field-sampler arrival`.** It beats BSDF sampling and plain MIS in eight of nine captures.
  The exception is the clipped `lamps`, where no light sampling beats BSDF sampling: light samples
  still lower the error per sample (0.84x), but cost more than that
  (1.16x at equal time, 95% interval 1.10-1.23).
- Compensation beats plain MIS in all nine cases with both kinds of weights (0.45-0.87x and
  0.42-0.78x, every interval below 1).
- One weight per ray improves compensated selection in eight captures (0.44-0.92x)
  and costs 1.16x in the clipped `lamps`. Without compensation it can cost more than it
  gains (1.28x there), because the density then runs over all Gaussians.
- Selection by arriving light changes little here (0.86-1.05x). Other discs hide 58 to 75% of the power, but fusion covers
  all parts of a lamp evenly, so light samples go to the right places anyway.
- The tree gains only with one weight per Gaussian and where small lamps are at different distances
  (0.83x in `lamps`, 0.87x in `panels`, HDR). With one weight per ray it never does (1.03-1.59x).
- Lamps found by a perfect threshold are as good a choice where lamps or a window light the
  objects (ours has 0.78-1.14x their error), and have more than three times our error where a bright patch
  of ceiling does (`uplight`).
- Maps of the light at the objects are as good or better where the sources are large or clipped (0.71x our error in `glow`, 0.83x in the clipped
  `lamps`, 0.86x in the clipped `window`, 1.05x and 1.12x in `uplight` and `window`), and far behind where they are small (2.8x in `panels`, 7.1x in `lamps`).
- Clipped captures lose most of the benefit: their lamps are no longer much brighter than
  the walls.
- K is not critical: from 1 to 4 the error changes by at most a quarter (for the better in `lamps`), and 8 is a third worse in `uplight`
  (`benchmarks/results/kappa_arrival`).

Where Gaussians overlap, the weights decide (`benchmarks/results/overlap_arrival`, the room `lamps` in HDR, relative to
BSDF sampling at equal time, 3 s per render, 16 paired seeds):

| Each lamp made of | discs side by side | 10 overlapping | 100 overlapping | 1000 overlapping |
|---|---:|---:|---:|---:|
| lights on the ray of a light sample | 27 | 20 | 96 | 975 |
| compensated, one weight per Gaussian | 0.023 | 0.019 | 0.23 | 2.27 |
| compensated, one weight per ray | 0.010 | 0.012 | 0.032 | 0.49 |
| **the same, by arriving light** | 0.010 | 0.012 | 0.031 | 0.42 |
| one map of the light per object | 0.065 | 0.056 | 0.067 | 0.20 |

With 1000 Gaussians in a lamp, a sample of ours is as good as one from a map (0.058 and 0.056x the error of BSDF sampling at equal samples), but takes twice as
long: the densities of about a thousand lights have to be added up for each ray, and a map gets its density from one pixel. The mixture above solves this.

**In captures trained by 3DGS** this decides everything (`benchmarks/results/trained_rays`, relative to BSDF sampling at equal time,
10 s per render on 7 cores, 10 paired seeds):

| Capture | photos | lights on a ray | power, per Gaussian | compensated, per Gaussian | lamps by threshold, per ray | **compensated, per ray** | same, stochastic rays |
|---|---|---:|---:|---:|---:|---:|---:|
| lamps | HDR | 742 | 0.84 | 0.79 | 0.052 | 0.054 | 0.054 |
| lamps | ordinary | 43 | 1.02 | 0.95 | 1.52 | 0.89 | 0.82 |
| lamps | ordinary, plain 3DGS | 39 | 1.03 | 0.96 | 1.08 | 0.90 | 0.84 |
| panels | HDR | 248 | 0.90 | 0.83 | 0.12 | 0.12 | 0.094 |
| panels | ordinary | 113 | 0.99 | 0.79 | 0.28 | 0.28 | 0.25 |
| panels | ordinary, plain 3DGS | 135 | 1.03 | 0.87 | 0.28 | 0.29 | 0.27 |
| window | HDR | 97 | 0.55 | 0.41 | 0.11 | 0.10 | 0.091 |
| window | ordinary | 55 | 0.97 | 0.83 | 0.78 | 0.55 | 0.48 |
| window | ordinary, plain 3DGS | 119 | 1.02 | 0.96 | 0.86 | 0.65 | 0.55 |
| glow | HDR | 66 | 1.07 | 1.04 | 1.02 | 0.81 | 0.73 |
| glow | ordinary | 79 | 1.05 | 1.04 | 1.16 | 0.82 | 0.66 |
| glow | ordinary, plain 3DGS | 116 | 1.14 | 1.14 | 1.31 | 0.85 | 0.70 |

- With HDR photos our method has 8.5 to 18 times less error than BSDF sampling where lamps, panels or a window light the objects.
  With one weight per Gaussian most of that is lost.
- Its error is below that of BSDF sampling in all twelve captures, and below that of the same selection with one weight per Gaussian.
- The light tree is worse than selection by power in all twelve.
- Stochastic rays (`--field-eval stochastic`) pay off in these captures, because many more Gaussians overlap on a ray: 0.80-0.99x our error.

**In captures of three real rooms**, trained from public HDR photos (`benchmarks/real_rooms.py`), all three steps count (`benchmarks/results/real_rays`,
relative to BSDF sampling at equal time, 10 s per render on 4 cores, 10 paired seeds):

| Method | lecture room | conference room | classroom |
|---|---:|---:|---:|
| BSDF sampling | 1.00 | 1.00 | 1.00 |
| BSDF sampling, stochastic rays | 1.66 | 1.22 | 1.26 |
| MIS, one weight per Gaussian, power (stage 2a) | 1.08 | 0.87 | 0.72 |
| MIS, one weight per Gaussian, light tree (stage 2c) | 1.30 | 1.18 | 1.85 |
| MIS, one weight per Gaussian, lamps by threshold | 1.02 | 0.81 | 0.61 |
| MIS, one weight per Gaussian, compensated | 1.03 | 0.79 | 0.57 |
| MIS, one weight per Gaussian, compensated + tree | 0.74 | 0.71 | 0.47 |
| MIS, one weight per ray, power | 0.68 | 0.38 | 0.21 |
| MIS, one weight per ray, light tree | 1.40 | 0.69 | 2.30 |
| MIS, one weight per ray, lamps by threshold | 0.57 | 0.29 | 0.13 |
| MIS, one weight per ray, compensated | 0.55 | 0.28 | 0.11 |
| MIS, one weight per ray, compensated + tree | 0.52 | 0.34 | 0.12 |
| **MIS, one weight per ray, compensated, by arriving light** | **0.12** | **0.20** | **0.068** |
| same, stochastic bounce rays (`hybrid`) | 0.21 | 0.25 | 0.080 |
| same, stochastic bounce and shadow rays (`stochastic`) | 0.23 | 0.29 | 0.10 |
| MIS, directions from one map per object | 0.22 | 0.27 | 0.12 |
| MIS, directions from eight maps per object | 0.28 | 0.35 | 0.17 |

- Ours has the lowest error in all three rooms, below that of every other row with a 95% interval, and 5.1 to 14.8 times less than BSDF sampling. Plain MIS gains at most 1.4 times.
- The rays that measure the arriving light take 0.8 to 2.4 s before the rendering and are not part of the 10 s. If they were, ours would still have 19 to 31% less error than the best of the others.
- Stochastic rays do not pay off here. They save about as much time as in the captures above, but the Gaussians on one ray differ more in brightness: one sample of BSDF
  sampling gets 33 to 72% noisier, against 1 to 7% there.

The earlier runs `rooms_sampling`, `rooms_sampling_uplight`, `kappa` and `kappa_uplight` had one weight per
Gaussian only. They also contain `single`.

`benchmarks/field_study.py` produces these numbers. It interleaves everything, because the speed of a shared
machine drifts: a first version ran each method's seeds as a block, and the same method came out 1.4x apart
in two runs whose errors per sample were identical. With all seeds of a capture in a row, one ratio
still came out as 0.97 and as 1.20. Now every seed runs all methods on all captures.

## Check for bias in whole captures

The references of the studies are rendered with our method. If it were biased, every other method would look worse than it is.
`benchmarks/bias_check.py` therefore renders a capture for a long time with BSDF sampling, which samples no lights and
so cannot share such a mistake, and for as long with ours, and compares the light on the objects
(`benchmarks/results/bias`):

| Capture | BSDF sampling / ours | 95% interval | per method, 4 cores |
|---|---:|---:|---:|
| `lamps` | 0.9989 | 0.9977-1.0001 | 500 s |
| `lamps`, clipped | 1.0000 | 0.9999-1.0001 | 960 s |
| `uplight` | 1.0000 | 0.9995-1.0005 | 160 s |
| `lamps`, each lamp made of 1000 overlapping Gaussians | 0.9997 | 0.9972-1.0022 | 500 s |
| `lamps`, trained, HDR photos | 0.9985 | 0.9959-1.0011 | 500 s |
| `window`, trained, HDR photos | 0.9996 | 0.9988-1.0004 | 500 s |

Every interval contains 1.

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
