# A new problem: what light is a capture missing?

Status: **chosen and developed further on 25 December 2026; see
[LIGHT_AWARE_CAPTURE.md](LIGHT_AWARE_CAPTURE.md)**. This page is the original proposal with its
feasibility experiment. Its open theory question is answered there: the linear programs
work, once the capture measures its own tolerance and one surface has a known albedo.
Targeted searches found no prior work ([LITERATURE_REVIEW.md](LITERATURE_REVIEW.md), third and fourth
check). That is evidence, not proof: see "Before committing".

## The problem

People capture a scene by photographing its subject. Then a synthetic object is
inserted, and it is lit by everything *around* it: the ceiling, the lamp behind the
photographer, the window nobody pointed the camera at. Three things go wrong, and
no current method reports any of them:

1. **Holes.** Directions no photo covers send no light. The object is too dark.
2. **Clipping.** Lamps and windows saturate in ordinary photos. The object loses its
   main light and its highlights.
3. **Silence.** The render looks plausible anyway. Methods that fill in missing light
   (diffusion, fitted lamps) make it look better and still do not say which part
   was measured and which was guessed.

Next-best-view planning for radiance fields does not address this. It asks which photo
improves *the image of the scene*. The question here is which photo, **and at which
exposure**, improves *the light arriving at a place*, for a capture that may look
finished.

> **Light-aware capture.** Given a partial capture and a place where objects will
> be inserted: (a) bound the error that missing and clipped light can cause
> there, and (b) choose the next photo and exposure that reduces it most.

## Why it is solvable: light transport is linear

For fixed geometry, the object's appearance is linear in the emitted radiance. So the
renderer that lights the object with the capture also measures what the
capture does *not* know, by rendering a different emission:

- make every known Gaussian black and put a unit environment behind the capture:
  the result is **U**, each pixel's response to unknown light;
- set the clipped Gaussians to 1 and all others to 0: **C**, its response to clipped
  light.

If unknown radiance is at most B, and clipped radiance exceeds its recorded value by
at most B, the true appearance lies in

    [ L ,  L + (U + C) B ]

per pixel, with no ground truth and no learning. The bound assumes that the known
geometry is right and that nothing unseen stands in front of it. It gives an error bar
on an inserted object and a map of where on the object it applies.

For planning, the same quantity is split by direction: a candidate photo is
worth the response-weighted unknown light it would look at, and a candidate short
exposure is worth the response-weighted clipped surface it would resolve.

## Feasibility experiment

`benchmarks/capture_planning.py`, five synthetic rooms, numbers in
`benchmarks/results/capture_planning/`. Error is the mean absolute error of the inserted
objects' appearance relative to a capture made from all 84 photos.

![Error of the inserted objects against photos taken](../paper/figures/planning.png)

**Which photo next.** Start: 4 photos of the table. Mean error over the five rooms:

| Photos added | 0 | 1 | 2 | 4 | 6 | 10 |
|---|---:|---:|---:|---:|---:|---:|
| more photos of the subject | 38% | 36% | 30% | 28% | 26% | 25% |
| random (3 runs) | 38% | 34% | 27% | 16% | 13% | 7% |
| most new surface, an *oracle* that knows what each photo will show | 38% | 20% | 17% | 13% | 6% | 3% |
| **light-aware** | 38% | 20% | **12%** | **8%** | **5%** | 4% |

- Photographing the subject more, which is what people do, barely helps.
- Light-aware choice needs no knowledge of unseen geometry and matches or beats the oracle that has
  it, most clearly for 2 to 4 photos. It is not better at every step: in `room_uplight`
  the oracle's first photo is the better one, and after ten photos it is slightly ahead
  (2% against 4%).
- `room_partition` hides a cluttered store room from the objects. The oracle spends
  photos there; light-aware choice does not (8 photos to reach 10% error, against 9). The
  difference is smaller than hoped.

**Which photos to repeat with a short exposure.** All photos taken, exposed for the walls:

| Short exposures added | 0 | 1 | 2 | 3 | 4 | 5 |
|---|---:|---:|---:|---:|---:|---:|
| random (3 runs) | 31% | 23% | 21% | 20% | 19% | 16% |
| photos with the most clipped pixels | 31% | 22% | 15% | 13% | 11% | 10% |
| **light-aware** | 31% | 15% | **7%** | **5%** | **3%** | **3%** |

Two short exposures chosen for their effect on the object do more than five chosen by how
much they clip. The gain comes from the rooms with several sources (`room_lamps`,
`room_panels`); with one window, or one bright patch, counting clipped pixels finds the
same photo. This is the stronger half of the idea, and nobody seems to have asked the
question.

**Does the bound hold?** Yes: the interval holds the true appearance for 99% of
object regions on average over every room, strategy and step, 93% in the worst case (with 5%
tolerance for render noise). U correlates with the true error at 0.91-0.97 within each
room, without ground truth.

**Is it tight?** For clipping it is 1.6 times the light really missing (median over the
steps with more than 5% error). For unseen directions it is about 120 times: anything could be out there,
including the brightest lamp in the building. U says *how much* of the
light is unknown and not how bright it is, so its scale differs between rooms.

These rooms are Lambertian, noise is low, and photos are fused with exact depth. It
shows that the idea works in principle, nothing more.

## The open theory question: a dark room cannot hide a bright lamp

The interval above needs B, a guess at how bright unknown light can be. The capture
itself constrains it, because hidden light also falls on surfaces the capture *does*
show. For a diffuse visible surface k with albedo rho_k,

    pi L_k / rho_k = E_known,k + E_hidden,k(x),        x >= 0,

where L_k is captured, E_known,k is computed from the field (the receiver mode already
does this), and E_hidden,k is linear in the unknown emission x of the holes. Albedo lies
in some range [rho_min, 1], so every visible surface gives two linear constraints:

    pi L_k - E_known,k  <=  E_hidden,k(x)  <=  pi L_k / rho_min - E_known,k .

The left one can *prove that light is missing* (a wall brighter than its known light
allows). The right one caps how much can be hidden. The largest and smallest
appearance of the object subject to these constraints are two linear programs, whose
answer is an interval that needs no B at all. Learned albedo estimates narrow
[rho_min, 1] and with it the interval.

Implemented since, with two changes that turned out to be necessary: the errors of real tiles
need a tolerance (which the capture can measure on itself), and tiles of one paint must share their
albedo. Results are in [LIGHT_AWARE_CAPTURE.md](LIGHT_AWARE_CAPTURE.md).

## What would make it a paper

| Part | Status |
|---|---|
| Problem statement, linear bound | here |
| Planner for photos and exposures | heuristic version works on synthetic rooms |
| Per-pixel bound checked against truth | to do: coverage of the interval, per pixel |
| A bound without B | to do: the two linear programs above |
| Occlusion, clutter, several rooms | to do: the test rooms are nearly convex, which favours simple surface coverage |
| Trained captures and a real room | needs a GPU and a camera: photograph a room twice, casually and exhaustively, with a chrome and a diffuse ball as truth |
| An app that guides the photographer | stretch goal, and the natural demo |

**Baselines**: random, more photos of the subject, next-best-view for reconstruction
(FisherRF-style information gain), most clipped pixels, exhaustive HDR capture.

**Metric**: error of the inserted object against its appearance in the exhaustive
capture, per photo spent.

**Venues**: 3DV, Eurographics, EGSR; with the capture app, ISMAR (augmented reality is
where captures are casual and objects are inserted). Vision and robotics venues fit
the planning side.

## Before committing

1. Search forward citations of FisherRF, GaSLight and LightHarmony3D on Google Scholar,
   and ICRA / IROS / RSS / ISMAR for "lighting" with "active" or "view planning".
2. Read Manifold Sampling (SIGGRAPH Asia 2024) in full: it plans *illumination* for
   relightable capture and is the nearest neighbour.
3. Test one cluttered, non-convex scene. If light-aware planning only ties with
   surface coverage there too, the photo half of the idea is weak and the paper
   should lead with exposures and the bound.
