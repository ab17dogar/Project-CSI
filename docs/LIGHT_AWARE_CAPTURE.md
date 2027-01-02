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
  narrows the range (brightest over darkest) from 5.6 to 2.1; twenty more photos of the subject narrow it to 3.0.
  The estimate takes the sheet as a measurement and shows it as the photo does. Folded in the middle, the sheet stands like a roof and shows light from two
  sides, and after a quarter turn from the other two: two photos, and a narrower range.

## What we found

![A real conference room, and three objects on its table: as captured, as estimated, at both ends of the range, and in truth](../paper2/figures/teaser.png)

*Four ordinary photos of a table in a real room. Above the objects: all that they see (hatched: what no photo shows). Numbers: brightness relative to the
truth, for which all 190 photos of the room stand in. Photographs: EAG-PT data set, CC BY 4.0.*

Six synthetic rooms with different lights, 84 photos each, path-traced truth. Error of an inserted object's brightness, and
the range of what the walls still allow (brightest over darkest):

| Capture | Error as captured | Error of the estimate | Range | Range with a sheet of paper |
|---|---:|---:|---:|---:|
| 4 photos of the table, HDR | 33% | **3%** | 5.6 | **2.1** |
| 4 photos, ordinary | 49% | **2%** | 7.2 | **2.4** |
| 8 photos, ordinary | 44% | **2%** | 3.7 | **1.7** |
| 24 photos, ordinary | 43% | **2%** | 3.4 | **1.7** |

- **The range is honest.** Over all experiments it holds the truth in 3,356 of 3,360 cases. In the four exceptions the light the capture *already shows* is too bright; missing light never escaped the range.
  For this the captured lamps have to be right: before they were scaled to send the light of the photos, 120 ranges began above the truth.
- **A sheet of paper is worth more than twenty photos of the subject.** Four photos of the table and the paper leave less doubt than
  24 without it. It also helps objects elsewhere in the room, 0.9 to 2.5 m from where it lay: with four HDR photos the range narrows
  from 6.5 to 3.0.
- **Broken assumptions widen the range instead of making it wrong.** With striped walls, posters and planks the capture reports
  10% error of its own instead of 4%, and the range grows from 1.8 to 5.0. It holds the truth in 179 of 180 such cases.
- **The estimate hardly ever does harm.** With the sheet of paper it is farther from the truth than the capture as it is in 1 of 252 cases.
- **The sheet alone is not enough.** If everything unseen sends the same light, as much as the sheet asks for, the objects are off by 9% (HDR) and 17% (ordinary photos). The sheet tells how much light is missing,
  the walls tell where it is.
- **The planner knows where to look.** Range after adding shots to four photos of the table and one of the paper:

| Shots added | 0 | 1 | 2 | 4 | 6 |
|---|---:|---:|---:|---:|---:|
| HDR: most new surface (an oracle) | 2.13 | 2.04 | 1.69 | 1.48 | 1.38 |
| **HDR: ours** | 2.13 | 1.76 | 1.53 | 1.36 | 1.22 |
| Ordinary: the oracle, every photo bracketed | 2.62 | 2.63 | 2.59 | 1.85 | 1.70 |
| **Ordinary: ours** | 2.62 | 2.17 | 1.87 | 1.59 | 1.48 |

**Trained captures.** Five of the rooms, trained with 3D Gaussian Splatting on a GPU from rendered photos. The settings were chosen on the rooms with lamps and
with a window ([results](../benchmarks/results/light_trained)), then fixed for the rooms with ceiling panels, a partition and a glowing ceiling
([results](../benchmarks/results/light_trained_test)). The range holds in 240 of 240 cases. Average over a white cube at three places, with a sheet of
paper:

| Capture | Lamps, window: as captured | estimate | range | Other three: as captured | estimate | range |
|---|---:|---:|---:|---:|---:|---:|
| 80 photos of the table, HDR | 18% | **4%** | 9.6 | 42% | **19%** | 11.7 |
| 80 photos of the table, ordinary | 54% | **22%** | 8.7 | 52% | **22%** | 7.1 |
| the whole room, ordinary | 34% | **19%** | 2.5 | 24% | **12%** | 2.9 |
| the whole room, HDR | 4% | **4%** | 1.6 | 2% | **2%** | 2.4 |

Clipped windows and lamps, and walls that are uneven by centimetres, make these harder than the exact captures above. HDR photos of the table alone help only
if the lights are in them: photos of a table show half of the ceiling. Photograph the ceiling, too, and give the training distances if you can
([why](CAPTURES.md#walls-need-distances)).

**Real photos.** Three rooms that others photographed with exposure series (`benchmarks/real_light.py`, [results](../benchmarks/results/light_real)): a classroom, a conference room and a lecture room of 16 x 11 m.
A white cube at 14 places, 4 or 12 photos that show the place, and all photos of the room (99 to 278) as the truth. The range holds in 268 of 268 cases, with a sheet of paper in 134 of 134. Average over the rooms, with a sheet of paper:

| Photos of the place | As captured | estimate | range |
|---|---:|---:|---:|
| 4, ordinary | 65% | **9%** | 7.2 |
| 12, ordinary | 56% | **9%** | 4.5 |
| 4, HDR | 40% | **8%** | 5.9 |
| 12, HDR | 20% | **5%** | 3.5 |

- The estimate helps in every room, with ordinary photos (61% to 6%, 53% to 5%, 80% to 16% with four) and with HDR photos (56% to 7%, 44% to 6%, 21% to 12%). Only where the photos already show nearly all of the light, as twelve HDR photos
  of the lecture room do, it adds a little that is not there (3% to 9%).
- The sheet alone, with the same light from everything unseen, is off by 39% with four ordinary photos and by 12% with four HDR photos. With twelve HDR photos it does as well as the walls (4%).
- The ranges are wide, because these captures explain their own walls to within 8% only (4% in the synthetic rooms).
- **Fold the sheet** and stand it up like a roof, in two photos instead of one: with four photos of the place the range narrows from 7.2 to 4.1 (ordinary) and from 5.9 to 3.6 (HDR). It holds the truth in 134 of 134 cases.
- The sheet did not really lie there: its color is computed from the truth. Distances come from a capture of all photos.

What did *not* work, so that nobody has to try again: the light that fits the walls best (it fits noise); errors
measured in logarithms (local optima make the range too narrow without warning); a hard error limit for every tile (it can exclude the truth);
rays aimed at every unseen patch (no gain); other notions of simple light, such as the least power of the hidden lamps among
surfaces that reflect (as accurate, and it looks no more like the room). Two limits to keep in mind: the range assumes hidden light spread over patches of at least 0.6 m,
and with smaller patches it gets wider; and for single pixels, above all on mirrors, it is less reliable than for whole objects.

## Use it on your own capture

You need a trained 3D Gaussian capture of a room (`point_cloud.ply`, see [CAPTURES.md](CAPTURES.md)) and its cameras:
`cameras.json` from the reference implementation or `transforms.json` from nerfstudio.

```bash
python3 benchmarks/light_report.py point_cloud.ply --cameras cameras.json --on IMG_012 830 610 --paper-in IMG_031 700 540
```

`--on` names a photo and the pixel on which the object will stand, `--paper-in` a pixel of the sheet of paper. (`--at X Y Z` and `--paper X Y Z` take
positions in the capture's coordinates instead.) A folded sheet is read from photos taken as the [photo guide](photo-guide.pdf) asks: `own_room.py` writes
`paper.json`, and `--folded paper.json` takes the place of `--paper-in`. The report says how bright a white object is there as captured and as estimated, how dark or bright
it could be, and what to photograph next ("stand where you took IMG_012 and turn 48 degrees up"). `map.png` shows
the places from above.

**The tool has been tested** on trained captures of five synthetic rooms (from rendered photos), on synthetic captures that were rotated, rescaled, sRGB-encoded and clipped as real ones are, and, with photos as they are, in three real rooms
(above). A room with real objects and a real sheet of paper is still to come, see the protocol below.

### Protocol for a room of your own

This is the experiment the paper needs most. One room, an evening. The [photo guide](photo-guide.pdf) has the steps
to take along, for both papers at once, with a marker sheet to print, and there are [pages for bare walls](wall-pages.pdf) (`benchmarks/photo_guide.py` makes all of this). In short:

1. **Prepare.** A room with matte walls and one or two lamps with large closed shades, at night; a ceiling lamp will do if its shade is 30 cm wide. COLMAP needs detail to find the camera positions, so choose a room with
   posters, books and furniture, and tape a wall page to every metre of bare wall, each page only once. From 3 m, COLMAP finds about 500 points of such a page again, and 13 of a page of text, whose lines all look alike. A phone with a
   depth sensor is better still ([why](CAPTURES.md#walls-need-distances)). The marker sheet and a sheet of white office paper lie flat on the table, each
   with another sheet underneath, or the table shines through. The two halves of one more will be folded together.
   Focus, white balance and ISO stay fixed. Every spot gets a series of three exposures: one for the walls, then 3 and 6 stops darker.
2. **Casual capture.** Around the table, as anyone would take photos of it, 60 spots. The casual capture uses only the exposure for the walls.
3. **Complete capture.** These and about 105 spots more: everything, ceiling and corners included, and each lamp from all sides.
4. **Truth.** A matte white ball, a mirror-like ball and a box on the crosses of the marker sheet, from 12 spots, with nothing else changed.
   Then the folded paper on its corner marks: two series from two sides, a quarter turn, two more.
5. **Train** one capture from step 2 and one from step 3 ([commands](CAPTURES.md#step-2-your-own-room)). Both have the coordinates of the marker sheet, in metres.
6. **Report.** `python3 benchmarks/own_light.py mine` draws four photos of the table at random and predicts how bright the four halves of the folded
   paper are, with the blank middle of the marker sheet as the sheet of paper. The photos of step 4 are the truth, and no color has to be guessed.
   Once `own_room.py --steps compare` has found where the balls and the box stood, it predicts how bright they are, too. With `--show 0 4` it
   renders virtual ones in their place, for two of their photos: as captured, as estimated, the darkest and the brightest.
7. **Follow the advice**: add the photos the tool asks for, retrain, and record how the range shrinks. Compare with adding as many
   photos of your own choice.

Keep people out of the pictures, and ask before photographing rooms that are not yours.

## Reproduce the experiments

```bash
pip install numpy scipy matplotlib highspy
python3 benchmarks/light_aware.py subject   room_lamps --first   # a first look: four photos, with and without paper, a few minutes
python3 benchmarks/light_aware.py subject   room_lamps ...       # photos of the subject only, with and without paper
python3 benchmarks/light_aware.py plan      room_lamps ...       # which photo next? add --clipped for ordinary photos
python3 benchmarks/light_aware.py elsewhere room_lamps ...       # objects anywhere in the room
python3 benchmarks/light_aware.py stress    room_lamps room_lamps-patterned room_lamps-glossy room_lamps-clutter ...
python3 benchmarks/light_aware.py ablation  room_lamps ...       # simpler ways, parts of the method, sizes
python3 benchmarks/light_aware.py materials room_lamps ...       # matte against mirror, per block of pixels
python3 benchmarks/light_aware.py tolerance room_lamps ...       # would the true light pass the capture's own test?
python3 benchmarks/light_aware.py estimates | colors | power  room_lamps ...   # how closely to fit, the objects' colors, another notion of simple light
python3 benchmarks/light_aware.py alone | cap  room_lamps ...    # what the sheet can do without the walls, and whether our limit on the brightness of hidden lamps matters
python3 benchmarks/light_aware.py example   room_lamps           # what the worst case makes of the white walls, with and without paper
python3 benchmarks/light_aware.py cost      room_lamps ...       # seconds per capture state and per decision, on a machine that does nothing else
python3 benchmarks/real_cost.py conference:table lectureroom:place3     # the same for a place in a real room
python3 benchmarks/light_pictures.py conference classroom room_window room_uplight:hdr room_lamps:hdr   # what the objects see and how they look
python3 paper2/make_figures.py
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
| `benchmarks/real_light.py`, `benchmarks/own_light.py` | the test on photos of public rooms, and in a room of your own with real paper and real objects |
| `benchmarks/light_pictures.py` | pictures of what the objects see and how they look under each light |
| `tests/test_transport.cpp`, `tests/test_light_bounds.py` | tests; the second is run with `python3 tests/test_light_bounds.py` |

## What it assumes

- Visible surfaces are mostly matte, and connected surfaces of one color are one paint.
- Hidden sources radiate evenly in all directions.
- What is white in a photo may be a lamp, unless it faces up or lies on something that does: tables, floors and cups reflect light but do not emit any.
  Nor does the floor where no photo shows it: it sends at most 95% of the light that reaches it. So photograph patches of direct sunlight on floors and tables with a
  short exposure, too; the program cannot know of them.
- Nothing unseen stands between known light and the object.
- The capture's geometry is right where it exists.

The first two are tested by breaking them, and so are the exposures, the camera's curve, the size of the room and the color of the paper: the range held in 179 of 180 such cases, and the exception began 1.5% above the truth. In real rooms it held in all 268.
The range covers light the capture is *missing*. Errors in what it does show are covered only on average, through the tolerance.
