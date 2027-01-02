# Everything Emits: the code

The renderer (C++20), all experiments of the paper (Python), and the numbers that they gave. This copy is anonymous, for the
review. The public version has the license (MIT) and the names.

## Build

Linux or macOS, CMake 3.19 or later, a compiler for C++20 and libpng. Python 3.10 or later with numpy, scipy, matplotlib and pillow.
CMake will warn that glfw and imgui are missing: they belong to an interactive viewer that is not part of this copy.

```bash
cmake -B build -DCMAKE_BUILD_TYPE=Release -DUSE_BUNDLED_GLM=ON && cmake --build build -j 8
ctest --test-dir build -j4        # correctness tests, some minutes
```

## A first look, in about ten minutes on four cores

```bash
python3 benchmarks/capture_rooms.py room_lamps      # path traces the room with two lamps and fuses it into Gaussians
python3 benchmarks/field_study.py captures/room_lamps/hdr.xml --methods bsdf mis_power comp_power_ray mixture --time 3 --seeds 4 --ref-time 60 --name first_look
```

The table that this prints, also in `benchmarks/results/first_look/table.csv`, gives the error of each method at equal time relative to BSDF sampling: standard
multiple importance sampling with lights chosen by power, compensation with one weight per ray, and the full method.

A picture with our method, and one with BSDF sampling after the same time:

```bash
build/Raytracer --scene captures/room_lamps/hdr.xml --time-budget 3 --no-denoise --field-compensation 1 --field-sampler mixture --out ours.png
build/Raytracer --scene captures/room_lamps/hdr.xml --time-budget 3 --no-denoise --integrator bsdf --out bsdf.png
```

Any 3DGS capture works as a `<GaussianField file="point_cloud.ply"/>` in a scene file; the ones that the scripts write are examples.

## Where the method is

| In the paper | In the code |
|---|---|
| Compensation, which Gaussians are lights | `gaussian_field::set_light_coverage`, `nee_radiance` in `src/engine/gaussian_field.cpp` |
| One weight per ray: the density of a direction | `gaussian_field::direction_pdf`, and for one Gaussian (last section of the supplement) `direction_pdf_local` |
| The light on a ray, with its weight | `gaussian_field::trace_light_sample`, `trace_bounce`, `ray_weight` |
| Looking for the light from the objects | `gaussian_field::look_for_light` |
| Fitting the mixture, weighing it at a point | `gaussian_field::fit_mixture`, `weigh` |
| The path tracer around it | `trace_path` in `src/engine/integrator.cpp` |
| Light hierarchy, resampling, maps of the light | `gaussian_field::node_importance`, `resampled_field_light` in `integrator.cpp`, `gaussian_field::set_guides` |
| Relighting the capture | the light that captured surfaces receive: `trace_path` with `field_receivers`; the ratio: `benchmarks/insertion_study.py` |

## The numbers of the paper

`benchmarks/results` has the numbers behind every table and figure. In every folder, `run.json` has the exact options of the renderer for each method.

```bash
python3 paper/make_figures.py     # tables, figures and the numbers in the text, from benchmarks/results
python3 paper/check_claims.py     # what the text says about them, checked
```

## All experiments again

Every script explains itself in its header. The times are for four cores. Timed studies need an otherwise idle machine.

| Paper | Command |
|---|---|
| The nine fused captures | `python3 benchmarks/capture_rooms.py` |
| Main comparison | `python3 benchmarks/field_study.py captures/room_*/hdr.xml captures/room_*/ldr.xml --time 3 --seeds 16 --ref-time 90 --name rooms_mixture` (about 6 hours) |
| Lamps made of overlapping Gaussians, densities across a lamp | `python3 benchmarks/overlap_study.py`, and with `--densities` |
| Captures trained from rendered photos | `python3 benchmarks/trained_rooms.py room_lamps room_window room_panels room_glow --steps photos train noise look insertion pictures --captures complete-hdr complete complete-plain` (`--device cpu` without a GPU, 40 minutes per capture) |
| The light tree, built with binned splits (in the tables of the paper) and with median splits | `python3 benchmarks/field_study.py captures/room_*/hdr.xml captures/room_*/ldr.xml --methods bsdf mis_power mis_tree mis_tree_cost comp_tree --time 3 --seeds 16 --ref-time 48 --name tree_builds/fused`, and the same with the trained captures, `--methods bsdf mis_tree mis_tree_cost --white 1 --time 10 --seeds 10 --name tree_builds/trained` |
| Without compensation | the same with the HDR captures and `--methods bsdf mixture kappa_0_mixture`, `--name kappa_zero/fused` and `kappa_zero/trained` |
| Captures of real rooms, other places | `python3 benchmarks/real_rooms.py --data DIR --steps photos train noise look places pictures` (the header says where the photos are) |
| Insertion error and its sources | `python3 benchmarks/insertion_study.py captures/room_*` |
| Bias, whole objects and single points | `python3 benchmarks/bias_check.py ...`, `python3 benchmarks/point_check.py ...` |
| Materials, the dragon | `python3 benchmarks/material_study.py ...` |
| Lights beside the objects, directions of light samples, pictures of noise | `near_study.py`, `light_directions.py`, `noise_images.py` |

The environment for training captures on a GPU is in `environment-gpu.yml`.
