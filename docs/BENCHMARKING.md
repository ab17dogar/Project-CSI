# Benchmarking and error measurement

How to produce the numbers a rendering paper needs: error against a
reference, at equal render time, on a fixed scene suite, reproducibly.

## Quick start

```bash
cmake --build build                                   # Raytracer, rt_compare, tests
python3 benchmarks/render_references.py --spp 65536   # once per scene suite / renderer change
python3 benchmarks/run_benchmarks.py --time 60 --repeats 3
python3 benchmarks/plot_convergence.py benchmarks/results/<run>   # needs matplotlib
python3 benchmarks/plot_renders.py benchmarks/results/<run>       # image grid; needs the .pfm files
```

References live in `benchmarks/references/` and are not committed (they are
large and regenerable). Each results run copies their metadata into its
`run.json`. `run_benchmarks.py` prints where it wrote its results. Each run directory holds
per-pass CSV logs, final images, `summary.csv`, `run.json` (commit, machine,
settings) and, after plotting, `plots/` with figures and a markdown table.

## The pieces

| Piece | What it does |
|---|---|
| `Raytracer --time-budget S` | Progressive rendering for S seconds of render time |
| `Raytracer --reference R.pfm --ref-variance V.pfm --log L.csv` | Error after every pass |
| `Raytracer --variance-out V.pfm` | Per-pixel variance of the mean |
| `rt_compare test.pfm ref.pfm` | MSE / relMSE / MAPE / FLIP of any two images, `--json`, `--flip-map` |
| `benchmarks/make_scenes.py` | Generates the scene suite |
| `benchmarks/render_references.py` | References with their own seed and metadata |
| `benchmarks/run_benchmarks.py` | Equal-time sweeps over scenes x methods x seeds |
| `benchmarks/plot_convergence.py` | Error-vs-time figures and a summary table |
| `benchmarks/region_metrics.py` | relMSE on surfaces versus what the camera sees directly (for scenes with a Gaussian field) |
| `benchmarks/plot_renders.py` | Reference and final renders side by side, one row per scene |
| `tools/validate_flip.sh` | Checks the FLIP integration against NVIDIA's published values |

Studies on capture-like rooms (not committed; `capture_rooms.py` regenerates them):

| Script | Question | Time on 4 cores |
|---|---|---|
| `benchmarks/capture_rooms.py` | path traces furnished rooms from inside and fuses them into Gaussian captures, HDR and clipped, with ground truth for inserted objects | 0.5 min per room, 10 min for `room_uplight` |
| `benchmarks/field_study.py` | which way of finding the capture's light has the least error at equal time, with confidence intervals; takes any scene lit by a `<GaussianField>` | 5 min per scene |
| `benchmarks/material_study.py` | the same with all objects matte, of plastic, or of metal from rough to nearly a mirror, or with the Stanford dragon in their place | 30 min per scene, the dragon 10 to 25 |
| `benchmarks/near_study.py` | whether the distance matters once a light is near: the objects right beside a lamp and right at a window | 10 min |
| `benchmarks/insertion_study.py` | how much of an insertion's error comes from clipping, the lighting model and missing shadows | 5 min per room |
| `benchmarks/capture_planning.py` | what light a capture is missing, and which photo or exposure to take next | 6 min per room |
| `benchmarks/real_light.py` | what the walls in a few real photos of a table say about the light that only the other photos of the room show, in the three public rooms of `real_rooms.py` | minutes per place |
| `benchmarks/real_plan.py` | which of these rooms' photos the planner takes next, against random ones and an oracle; with `--clipped` also short exposures | minutes per shot |
| `benchmarks/learned_light.py` | how well the objects are lit by a chrome ball that a diffusion model paints into a photo, and by a real mirror ball | 1 min per room, and a GPU for the diffusion model |

## Metrics

Averaged over pixels and the three color channels, with `t` the test image
and `r` the reference:

| Metric | Definition | Notes |
|---|---|---|
| MSE | mean (t − r)² | |
| relMSE | mean (t − r)² / (r² + 0.01) | the standard Monte Carlo rendering metric (Rousselle et al. 2011) |
| MAPE | mean \|t − r\| / (r + 0.01) | |
| HDR-FLIP | NVIDIA FLIP on HDR input, mean error in [0, 1] | perceptual; exposure range taken from the reference |

FLIP is NVIDIA's reference implementation (`src/3rdParty/flip`, BSD-3,
unmodified). `tools/validate_flip.sh` reproduces the values published in
NVIDIA's own test suite: LDR-FLIP 0.159693 and HDR-FLIP 0.283547, both exact.

### Reference noise correction

A reference rendered with N samples is itself noisy. With test image t and
reference r independent and unbiased,
E[(t − r)²] = E[(t − μ)²] + Var(r), so measured error has a floor.
`--ref-variance` (or `rt_compare --ref-variance`) subtracts the reference's
per-pixel variance of the mean; logs report both raw and corrected values.
Corrected values at or below zero mean "error below the reference's noise
floor": render a better reference.

## Protocol

**Seeds.** A test render must never share random streams with its
reference. Each sample's stream depends only on (pixel, sample index, seed),
so a test with the reference's seed repeats the reference's first samples,
and its error falls faster than 1/N. References use seed 1000003; test runs
use seeds 1..999. `run_benchmarks.py` refuses a collision.

**Equal time.** Passes double the sample count (1, 1, 2, 4, ... spp); with a
budget, the final passes shrink to fit it, based on the measured cost per
sample. Only rendering is timed. Scene loading, BVH construction and metric
evaluation are excluded. Overshoot depends on how well the previous pass
predicts the next one's cost; in practice it is a few milliseconds (a 2 s
budget ends at 2.001 s).

**Determinism.** A render is bit-identical for any thread count, tile size
or pass split (tested). Two runs that differ only in method therefore differ
only in the method.

**Fair timing.** Run on an otherwise idle machine, keep `--threads` fixed,
and report the machine (`run.json` records CPU, core count and commit).
Repeat with several seeds (`--repeats`). The plots show the geometric mean
across seeds.

**References.** A reference is an estimate, not ground truth. Render
references with as many samples as the hardware allows, and at least an
order of magnitude more than any test run. `glass_caustic` converges slowly
for a unidirectional path tracer, and its reference stays noisy at any
practical sample count. Treat its numbers as relative.

## Scene suite

Generated by `benchmarks/make_scenes.py` into `benchmarks/scenes/`.

| Scene | Tests | Resolution |
|---|---|---|
| `cornell_box` | diffuse interreflection, small area light | 256² |
| `cornell_glossy` | glossy floor, rough copper, glass (MIS + caustics) | 256² |
| `veach_mis` | Veach's four plates x four lights of equal power | 384x256 |
| `glass_caustic` | a glass sphere focusing a small light | 256² |
| `env_objects` | four materials under an HDR sky with a 1° sun (`benchmarks/env/sunsky.hdr`) | 320x240 |
| `sun_sky_bunny` | 144k-triangle mesh, analytic sun + sky | 320x240 |
| `gaussian_lights` | a Gaussian field as the only light: 400 small bright Gaussians at very different distances and a dim wall (`gaussian_lights.ply`, generated); power versus light-hierarchy selection | 320x240 |
| `gaussian_spots` | view-dependent, flat Gaussian lights (SH degree-1 lobes): 24 downlights, 10 wall washers and 80 floor uplights around a table (`gaussian_spots.ply`, generated); the light tree's emitter and receiver bounds | 320x240 |

**Results from before 31 December 2026 show slightly other scenes.** Quads that are turned against the axes had a bounding
box that was too small, and rays missed parts of them. That concerned the boxes of `cornell_box`, the four plates of
`veach_mis`, one quad of `gaussian_lights` and three of `gaussian_spots`: a box had a hole in its top, and one plate was not there
at all. References and tests had the same flaw, so the comparisons below were fair, but new renders differ from the old
ones. No capture and no scene of the papers has such quads. `quads_may_face_any_way` in `tests/test_bvh.cpp` tests for this now.

`benchmarks/make_sunsky_hdr.py` writes the HDR sky: a gradient sky, darker
ground, and a small sun delivering most of the irradiance.

**Check where the error comes from before trusting a ranking.** The first
benchmark run had NEE 7-110x worse than MIS on the diffuse Cornell box, with
a 15x spread between seeds. Five pixels carried 98.7% of the error: rare
fireflies from paths entering the 1 mm gap between the ceiling and a
*two-sided* light, where light sampling sees the emitter's back at almost
zero distance. Real Cornell box lights emit downward only. With a one-sided
light (`<TwoSided value="0"/>` on an `Emissive` material), NEE and MIS give
the same variance, as theory predicts for a diffuse scene. The scene design
was wrong, not the integrator.

## Results (preliminary)

`benchmarks/results/preliminary/`: 30 s per render, 2 seeds per method,
4 threads on a cloud container with 4 logical cores (Xeon, 2.8 GHz), 16384-spp references.
The per-pass logs, `summary.csv`, `run.json` and the plots are committed; the
renders and references are not (regenerate them with the scripts).

![relMSE convergence](../benchmarks/results/preliminary/plots/convergence_relmse.png)

Final relMSE (reference-noise corrected, mean over seeds) and the error of
each single strategy relative to MIS at equal time (> 1 means worse than
MIS). Full table: [`plots/summary.md`](../benchmarks/results/preliminary/plots/summary.md).
HDR-FLIP plot: [`convergence_flip.png`](../benchmarks/results/preliminary/plots/convergence_flip.png).

| Scene | MIS relMSE | BSDF / MIS | NEE / MIS | MIS HDR-FLIP |
|---|---:|---:|---:|---:|
| `cornell_box` | 1.31e-4 | 71 | 0.99 | 0.029 |
| `cornell_glossy` | 2.11e-3 | 5.8 | 3.8 | 0.065 |
| `veach_mis` | 1.35e-4 | 441 | 3924 | 0.015 |
| `glass_caustic` | 2.41e-2 | 13 | 0.99 | 0.064 |
| `env_objects` | 3.06e-2 | 9.0 | 1.04 | 0.018 |
| `sun_sky_bunny` | 4.55e-5 | 0.99 | 41 | 0.004 |

The final renders of seed 1 next to the references. Each scene has one
display exposure for all columns; the metrics are computed on the HDR images.

![Equal-time renders](../benchmarks/results/preliminary/plots/renders.png)

What the numbers say:

- **MIS is within 1% of the better single strategy in every scene, and up
  to three orders of magnitude better than the worse one.** That is the
  behaviour the power heuristic promises, measured rather than assumed. The
  0.99 ratios are inside the seed-to-seed spread.
- **`cornell_glossy` is the only scene where MIS beats both strategies**
  (3.8x and 5.8x): it mixes diffuse walls, where NEE wins, with a glossy floor
  and rough copper, where BSDF sampling wins. `veach_mis` shows the two
  failure modes in isolation: NEE fails on the sharp plates under the large
  lights, BSDF sampling on the rough plates under the small ones.
- **BSDF sampling renders 1.1-1.8x more samples in the same time** (no shadow
  rays) and still loses everywhere except `sun_sky_bunny`.
- **`sun_sky_bunny` is the textbook case for BSDF sampling.** The sun is a
  delta light, so every strategy samples it explicitly; the strategies only
  differ on the sky, a smooth gradient. For a diffuse or rough receiver,
  cosine-weighted BSDF sampling is then nearly proportional to the
  integrand, and a light sampler that does not know the surface normal
  cannot be. Sampling the sky by luminance (as the HDRI light does) does not
  change that: an A/B run on the same reference and seeds gives light
  sampling 40.9x the error of MIS with uniform sky sampling (`a766e03`) and
  40.0x with luminance sampling (`benchmarks/results/sky_uniform`,
  `sky_luminance`). Closing the gap would take product sampling of sky and
  cosine; MIS already matches the better strategy without it.
- **All curves reach the 1/t slope** once the rare high-energy paths that
  dominate the first passes (the bumps in `glass_caustic` and `env_objects`
  below 1 s) are resolved.

Caveats before quoting any of this:

- **Hardware.** A shared 4-core cloud container. Absolute times and Mrays/s
  are only comparable within this run. The ratios are what matter.
- **References.** 16384 spp, 4-13x the test runs' final sample counts,
  short of the order of magnitude asked for above. The relMSE
  correction removes the reference noise on average, but HDR-FLIP has no such
  correction: on `glass_caustic` the FLIP curves flatten near 0.064 because
  the reference itself is noisy there.
- **Mixed reference commits.** The `cornell_*` references were rendered at
  `588e930` (after the one-sided light fix). The others were rendered before
  that commit, at `d56cfdd` with the uncommitted Phase 2 changes,
  `117693e` and `33f4e35`, all of which have the same light transport.
  `run.json` records the commit of each reference.
- **Two seeds.** `veach_mis` NEE varies 2.2x between seeds (relMSE 0.33 and
  0.73): its error is heavy-tailed, so 3924 is an order-of-magnitude figure.
- For publication: re-render the references at 10^5-10^6 spp on a dedicated
  machine, use at least 5 seeds, and report a confidence interval on each
  ratio.

## Adding a method

Add an entry to `METHODS` in `benchmarks/run_benchmarks.py` mapping a label
to renderer flags, and give it a color slot in `METHOD_STYLE` in
`plot_convergence.py`. The existing labels keep their colors.

## Regression testing

`ctest` includes a statistical regression test
(`statistical_regression_against_stored_references` in `tests/test_eval.cpp`).
It renders `cornell_box` and `veach_mis` at 48 px width with 2048 spp and
compares them with stored 65536-spp references (`tests/data/`), in units of
standard error:

- per-channel global bias z;
- median block z² over 4x4-pixel blocks;
- fraction of blocks beyond |z| = 3.29.

Variances are derived from the reference, and channels are tested
separately. Pooling correlated R, G and B as independent, or using the
test's own variance estimate, made the statistics overdispersed (measured
over 20 seeds). The thresholds are set from the measured null distribution.
Mutation checks confirm the test fails for emitters 1% too bright and for a
broken MIS weight. A 10% change in GGX roughness fails only narrowly: subtle
material changes are covered by the BSDF unit tests.

If the expected image changes on purpose, regenerate with
`tests/data/make_regression_refs.sh` and say so in the commit message.
