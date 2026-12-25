# Light-aware capture

*What light is a capture missing, and which photo or exposure should come next?*

This is the second research direction of the project, chosen in December 2026 from
[NEW_DIRECTION.md](NEW_DIRECTION.md). The paper draft is in [../paper2](../paper2). This page
explains the idea, how to use it on your own capture, and what is still open.

## The idea

A synthetic object placed into a capture is lit by everything around it, and most of
that is not in the photos: the ceiling, the lamp behind the photographer, the window that
clipped to white. But the missing light also fell on the walls, and the walls *are* in the
photos. So every visible surface is used as a crude light probe.

For a matte tile k with paint (albedo) rho, captured radiance L, known light E and response F to
unknown light x:

    L_k / rho = E_k + F_k x

This is linear in 1/rho and x. "All light that explains the walls to within the capture's own
accuracy" is therefore a polyhedron, and three questions about it are linear programs:

| Question | Answer |
|---|---|
| How bright is the object, most plausibly? | the *simplest* consistent light |
| How dark or bright could it possibly be? | the extremes over *all* consistent light |
| Which photo or short exposure would settle it? | the one after which the extremes are closest |

Two details make it work:

- **The capture rates itself.** Light fitted to half of the tiles predicts the other half; the
  error of that prediction is the tolerance. When an assumption fails (patterned walls, gloss, noise)
  the tolerance grows and the range widens, instead of being wrong.
- **A sheet of white paper.** Dark paint under much light looks like bright paint under little.
  One surface of known albedo settles that. With four photos of the subject, one more that shows a sheet of A4
  narrows the range (brightest over darkest) from 10.4 to 3.4; twenty more photos of the subject narrow it to 3.1.

## Use it on your own capture

You need a trained 3D Gaussian capture of a room (`point_cloud.ply`, see [CAPTURES.md](CAPTURES.md)) and its cameras:
`cameras.json` from the reference implementation or `transforms.json` from nerfstudio.

```bash
python3 benchmarks/light_report.py point_cloud.ply --cameras cameras.json --at X Y Z --paper X Y Z --paper-srgb R G B
```

`--at` is where the object will stand. Positions are in the capture's coordinates (read them off in any splat
viewer). The report says how bright a white object is there as captured and as estimated, how dark or bright
it could be, and what to photograph next ("stand where you took IMG_012 and turn 48 degrees up"). `map.png` shows
the places from above.

**The tool has been tested on synthetic captures only**: rotated, rescaled, sRGB-encoded and clipped as real ones are,
but without the errors of real training.

### Protocol for a room of your own

This is the experiment the paper needs most. One room, an afternoon.

1. **Prepare.** A room with matte walls and one or two lamps. Lay a sheet of white office paper flat on the table.
   Lock focus, white balance and exposure for the whole session (expose for the walls; lamps may clip).
2. **Casual capture.** 60 to 100 photos as anyone would take them: around the table. Include one that shows the paper
   well, without your own shadow on it. Then remove the paper.
3. **Complete capture.** 150 to 250 photos of everything, ceiling and corners included, each bracketed at
   0, -3 and -6 stops.
4. **Truth.** Put a matte white ball and a chrome ball where the object will stand, and photograph them from the
   direction of the later renders, bracketed. A matte gray card beside them checks the exposure.
5. **Train** one capture from step 2 and one from step 3, in the same coordinates.
6. **Report** on the casual capture. Compare the estimate and the range with the complete capture and with the
   photographed balls.
7. **Follow the advice**: add the photos the tool asks for, retrain, and record how the range shrinks. Compare with adding as many
   photos of your own choice.

Keep people out of the pictures, and ask before photographing rooms that are not yours.

## Reproduce the experiments

```bash
pip install numpy scipy matplotlib highspy
python3 benchmarks/light_aware.py subject   room_lamps ...       # photos of the subject only, with and without paper
python3 benchmarks/light_aware.py plan      room_lamps ...       # which photo next? add --clipped for ordinary photos
python3 benchmarks/light_aware.py elsewhere room_lamps ...       # objects anywhere in the room
python3 benchmarks/light_aware.py stress    room_lamps room_lamps-patterned room_lamps-glossy room_lamps-clutter ...
python3 benchmarks/light_aware.py materials room_lamps ...       # matte against mirror, per block of pixels
python3 paper2/make_figures.py teaser
```

The rooms are `room_lamps`, `room_panels`, `room_window`, `room_uplight`, `room_partition` and `room_glow`; the first
run renders their photos. Each room takes 3 to 15 minutes per experiment on one CPU core. Results are committed in
`benchmarks/results/light_*`.

| File | What it does |
|---|---|
| `src/engine/transport.{h,cpp}`, `tools/light_transport.cpp` | itemized light transport: known light and the response to every unknown |
| `benchmarks/light_bounds.py` | tiles, paint segments, consistent light, estimate and range |
| `benchmarks/light_aware.py` | the planner and all experiments |
| `benchmarks/light_report.py` | the tool for a trained capture |
| `tests/test_transport.cpp`, `tests/test_light_bounds.py` | tests; the second is run with `python3 tests/test_light_bounds.py` |

## What it assumes

- Visible surfaces are mostly matte, and connected surfaces of one color are one paint.
- Hidden sources radiate evenly in all directions.
- Nothing unseen stands between known light and the object.
- The capture's geometry is right where it exists.

The first two are tested by breaking them; the range held in every case we tried. The range covers light the
capture is *missing*. Errors in what it does show are covered only on average, through the tolerance.
