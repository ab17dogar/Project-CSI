# What the Walls Know: the code

The method (Python), the path tracer behind it (C++20), all experiments of the paper, and the numbers that they gave. This copy is anonymous, for the
review. The public version has the license (MIT) and the names.

## Build

Linux or macOS, CMake 3.19 or later, a compiler for C++20 and libpng. Python 3.10 or later with numpy, scipy, matplotlib, pillow and highspy, the solver of the linear programs.
CMake will warn that glfw and imgui are missing: they belong to an interactive viewer that is not part of this copy.

```bash
cmake -B build -DCMAKE_BUILD_TYPE=Release -DUSE_BUNDLED_GLM=ON && cmake --build build -j 8
python3 tests/test_light_bounds.py    # the method, on small random rooms
ctest --test-dir build -j4            # the path tracer, some minutes
```

## A first look, in about five minutes

```bash
python3 benchmarks/light_aware.py subject room_lamps --first
```

This path traces 84 photos of the room with two lamps, makes a capture of four that show the table, and asks the walls about the light that is missing, without and with a photo of a sheet of white paper. It
prints, for a plastic, a metal and a clay object, the brightness relative to the truth: as captured -> our estimate [darkest, brightest]. Two lines are for photos with full dynamic range, two for ordinary ones, whose lamps clip.
The number in front of them is the error that the capture finds on its own walls.

For a trained 3DGS capture (`point_cloud.ply`) and its cameras (`cameras.json` or `transforms.json`), a pixel on which the object will stand, and a pixel of the sheet of paper:

```bash
python3 benchmarks/light_report.py point_cloud.ply --cameras cameras.json --on IMG_012 830 610 --paper-in IMG_031 700 540
```

It reports how bright a white object would be there, how dark or bright it could be, and which photo to take next.

## Where the method is

| In the paper | In the code |
|---|---|
| Known light, and the response of tiles and objects to all unknown light (Sec. 3.1) | `tools/light_transport.cpp`, `src/engine/transport.cpp`; called by `run_transport` in `benchmarks/light_bounds.py` |
| What may shine: clipped clusters, unseen space, the floor (Sec. 3.1) | `lamps`, `unseen_cells`, `floor_receivers` |
| Tiles and paint (Sec. 3.2) | `make_tiles`, `paint_segments` |
| Consistent light as a linear program (Sec. 3.3) | `consistent_light._build` |
| The capture rates itself (Sec. 3.3) | `tile_accuracy`, `standard_error` |
| Estimate and range, colors (Sec. 3.4) | `consistent_light.estimate`, `variation`, `consistent_light.extremes`, `in_color` |
| A sheet of paper, flat or folded (Sec. 3.5) | `with_paper`, `half_sheet` |
| Which photo next (Sec. 3.6) | `next_action`, `worst_case` and `looseness` in `benchmarks/light_aware.py` |
| Captured lamps scaled to the light of the photos (Sec. 4) | `same_light` |

## The numbers of the paper

`benchmarks/results/light_*` has the numbers behind every table and figure.

```bash
python3 paper2/make_figures.py       # tables, figures and the numbers in the text, from benchmarks/results
python3 paper2/check_claims.py       # what the text says about them, checked
python3 paper2/make_supplement.py    # figures and tables of the supplement
```

## All experiments again

Every script explains itself in its header. `ROOMS` stands for `room_lamps room_panels room_window room_uplight room_partition room_glow`. Each command works on one core (`--threads 4` renders with four), so
start one per room. All of Secs. 4.1 to 4.5, 4.8 and 4.9 together take about 16 hours on one core.

| Paper | Command |
|---|---|
| Sec. 3.5, white walls in the worst case | `python3 benchmarks/light_aware.py example room_lamps` |
| Sec. 4.1, main result, colors | `python3 benchmarks/light_aware.py subject ROOMS`, `... colors ROOMS` |
| Sec. 4.1, what the walls add to the sheet of paper; the cap of Sec. 3.4 | `python3 benchmarks/light_aware.py alone ROOMS`, `... cap ROOMS`, `python3 benchmarks/real_light.py --photos 4 --alone` |
| A real mirror ball, and learned ones | `python3 benchmarks/learned_light.py photos`, `python3 benchmarks/chrome_balls.py ...`, `python3 benchmarks/learned_light.py evaluate` |
| Pictures | `python3 benchmarks/light_pictures.py conference classroom conference:hdr room_window room_uplight:hdr room_lamps:hdr`, then `python3 paper2/make_viewer.py` for the HTML part of the supplement |
| Sec. 4.2, which photo next | `python3 benchmarks/light_aware.py plan ROOMS`, and with `--clipped --strategies subject surface bracket "look ahead"` |
| Sec. 4.3, anywhere in the room | `python3 benchmarks/light_aware.py elsewhere ROOMS` |
| Sec. 4.4, is the tolerance honest? | `python3 benchmarks/light_aware.py tolerance ROOMS` |
| Sec. 4.5, one assumption broken | `python3 benchmarks/light_aware.py stress room_lamps room_lamps-patterned room_lamps-glossy room_lamps-clutter` and the same for `room_window` |
| Sec. 4.6, trained captures | `python3 benchmarks/trained_rooms.py room_window room_lamps room_panels room_partition room_glow --steps photos train report` (a GPU, or `--device cpu` and a day) |
| Sec. 4.7, real photographs | `python3 benchmarks/real_light.py`, and with `--folded`, `--apart`, `--folded --apart`, `--blocks 1.2`, `--probes 0`, all but the first of these with `--photos 4`; `python3 benchmarks/real_plan.py conference classroom`. First get the photos and train the captures with `benchmarks/real_rooms.py`, whose header says where they are |
| Sec. 4.8, ablation | `python3 benchmarks/light_aware.py ablation ROOMS`, `... estimates ROOMS`, `... power ROOMS` |
| Sec. 4.9, matte and mirror | `python3 benchmarks/light_aware.py materials room_lamps room_panels room_window room_uplight` |
| Sec. 4.10, cost | `python3 benchmarks/light_aware.py cost room_lamps room_window room_uplight`, `python3 benchmarks/real_cost.py lectureroom:place3 conference:table`, on a machine that does nothing else |

The environment for training captures on a GPU is in `environment-gpu.yml`.
