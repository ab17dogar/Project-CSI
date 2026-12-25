# A new problem: what light is a capture missing?

Status: proposal with a feasibility experiment, 25 December 2026. Four targeted
searches found no prior work ([LITERATURE_REVIEW.md](LITERATURE_REVIEW.md), third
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

@@RESULTS@@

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

Not implemented. Whether the interval is narrow enough to be useful is the first
experiment to run, and the answer is publishable either way: it says how well an
object's lighting is determined by a casual capture *in principle*.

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
