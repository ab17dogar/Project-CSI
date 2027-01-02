# Real, trained captures: what to run on a GPU

Every result so far uses *synthetic* captures: rooms path traced and fused into Gaussians without
optimization. Both papers need trained ones. That takes an NVIDIA GPU. Everything after training runs on a CPU.

There are two steps, in this order. The first needs no camera and has exact ground truth, so if something breaks it is
clear what. The second is the real thing.

## Setup (once)

Linux, or Windows inside WSL2 (`wsl --install`; NVIDIA's normal Windows driver is enough). You need
[conda or micromamba](https://conda-forge.org/download/). The environment downloads 2 to 4 GB and changes nothing outside itself.

```bash
git clone -b beautiful-hamilton-nvx670 https://github.com/ab17dogar/Project-CSI.git
```

```bash
cd Project-CSI && conda env create -f environment-gpu.yml && conda activate csi-gpu
```

```bash
cmake -B build -DCMAKE_BUILD_TYPE=Release -DRAYTRACER_BUILD_GUI=OFF && cmake --build build -j
```

**On a cluster**, the login node usually has no GPU, and conda would then install the version without one. Name the CUDA version that `nvidia-smi` shows on a GPU
node: `CONDA_OVERRIDE_CUDA=13.1 conda env create -f environment-gpu.yml`. Run the steps below as separate jobs, with `--steps photos`, `--steps train` and
`--steps report`: only `train` needs a GPU. Without one, `--device cpu` trains on the processor (`benchmarks/splat_cpu.cpp`, compiled with g++ when it is first used), in hours instead of minutes.

A rehearsal, to see that all parts work before the long run:

```bash
python benchmarks/trained_rooms.py room_window --folder rehearsal --captures casual --width 320 --photos 40 40 --spp 32 --iterations 2000
```

It ends with lines of this form (invented numbers): `casual  table  paper own error 0.08: 0.55 -> 0.93 [0.70, 1.60]`. They give the brightness as captured, our
estimate, and the possible range, all relative to the truth. At this size they mean nothing yet.

## Step 1: the synthetic rooms, trained

```bash
python benchmarks/trained_rooms.py room_window room_lamps room_panels room_partition room_glow
```

Per room this path traces 240 photos (about half an hour on 4 CPU cores), trains eight captures (photos of the table only and of the whole
room, each ordinary, with full dynamic range, without distances, and with plain 3DGS) and compares the reports with the truth. It can be interrupted and started again.
Then, for the first paper, how noisy the ways to sample light are in the captures of the whole room (about 40 minutes per capture, three per room,
so eight hours for all four rooms; it needs the renderer of commit d18f0bd or later, and an otherwise idle machine):

```bash
python benchmarks/trained_rooms.py room_lamps room_window room_panels room_glow --steps noise --captures complete-hdr complete complete-plain
```

Its results go to `benchmarks/results/trained_mixture`. Three earlier runs are kept. In `trained_sampling`, every Gaussian had its own
weight, which barely helped in trained captures ([why](GAUSSIAN_FIELDS.md#which-gaussians-to-light-sample-stage-5)). In `trained_rays`, lights were selected by the power they emit. In `trained_mixture_even`,
light samples came from the mixture, but it was the same at every point.

Send the results back by committing them (they are small text files):

```bash
git add benchmarks/results/light_trained benchmarks/results/trained_mixture && git commit -m "Results on trained captures" && git push
```

**What to look for.** In `<room>_training.json`, `traced` compares the capture, as the path tracer sees it, with its photos: `mean` (light of the walls) and
`opacity` should be close to 1. In `<room>.csv`, `holds` should be 1 nearly everywhere, and `accuracy`, the error the capture admits, should be below about 0.15. If it is much
larger, the trained walls are poor probes: bare walls give a trainer nothing to hold on to. That would be a finding, and the next thing to fix.

## Step 2: your own room

Take the photos as in the [photo guide](photo-guide.pdf). `own_room.py` needs OpenCV and pycolmap, rawpy for RAW files, and pillow-heif for the HEIC files of iPhones:

```bash
pip install opencv-python-headless pycolmap rawpy pillow-heif scipy highspy
python3 benchmarks/own_room.py TEST --steps check                     # a few test photos with the lamp: which exposure times it needs, and whether it flickers
python3 benchmarks/own_room.py PHOTOS --steps check                   # are the photos good?
python3 benchmarks/own_room.py PHOTOS --room mine                     # camera positions, scale, HDR photos
python3 benchmarks/real_rooms.py mine --steps train noise             # 3DGS, and the sampling study of paper 1
python3 benchmarks/own_room.py PHOTOS --room mine --steps compare     # virtual objects against the real ones
python3 benchmarks/own_light.py mine --show 0 4                       # paper 2: the light on them and on the folded sheet, from four photos of the table
```

It takes linear light from RAW files (with the shading maps that phones write into them, up to a factor of 4 in the corners) or
finds the camera's tone curve from the exposure series, undoes lens and dark corners, aligns the photos of a series that
a hand took, merges them, and gets scale and orientation from the marker sheet.

**Rehearsal.** `own_room.py` was tested with photos of a synthetic room taken as the guide asks by a simulated phone: 186 series of
three JPEGs, 1440 pixels wide, with lens distortion, noise, a tone curve, dark corners and a hand that turned by 0.3 degrees within a series. What it found, against
the truth:

| Step | Result |
|---|---|
| Camera positions | 185 of 186 series placed, 1 to 3 mm off (median per round), 0.01 degrees |
| Scale from the marker sheet | 0.1% off |
| Tone curve | at most 2% off between codes 10 and 250; sRGB instead would be 34% off |
| Exposure ratios | 8.0 and 64.7 for 8 and 64 |
| HDR photos | 0.7% off (median) after one common factor, 1.4% for nine pixels in ten and for the lamps |
| Positions of the real objects, from their outlines | 0.3 mm off, the box 0.02 degrees |
| Capture, trained in 5,000 steps | 34.5 dB, 99% of the photos' light, lamps 99 to 101% in every photo |
| Objects in the capture | their fitted colors 1 to 5% off, so the light on them is |

Two things went wrong at first, and both would have in a real room:

- **Lamps have no detail.** COLMAP finds no points on an evenly white lamp. A training that starts without any there showed the wall behind one of the two lamps, and
  still reached 33 dB. `own_room.py` now finds lamps as the places that all photos see bright, and starts with points on their surfaces.
- **A weaker bulb does not make a lamp darker in the photos**, because it lights the walls that the exposure is set for. What counts is the size of the shade and the number of
  lamps: one globe of 20 cm in a small room is about 390 times as bright as the walls, two of 40 cm are about 50 times. With the darkest photo at 1/64, 140 is the limit.

`train_gaussians.py` alone is enough for ordinary photos without a marker sheet:

```bash
python benchmarks/train_gaussians.py --photos my_photos/ --out captures/my_room
```

COLMAP finds the camera positions first. It needs detail to match: posters, books, furniture and a lot of overlap between photos. It
placed 3 of 26 photos of a synthetic room with bare walls and all 18 of the same room with textured surfaces. It prints how many photos it placed.

Open the straightened photos in `captures/my_room/colmap/images/` in any viewer, note the pixel where the object will stand and one in the middle of the
sheet of paper, and ask:

```bash
python benchmarks/light_report.py captures/my_room/point_cloud.ply --cameras captures/my_room/cameras.json --on IMG_012 830 610 --paper-in IMG_031 700 540 --out captures/my_room/report
```

Captures from other trainers can be read as well: the reference implementation's `point_cloud.ply` and `cameras.json` fit as they are. They may look different to a
path tracer, though. 3DGS draws an approximation of each Gaussian on the screen, while a path tracer follows rays through it, and walls that were trained in front of
a black background may be half transparent. `train_gaussians.py` therefore spends the second half of the training on evaluating the Gaussians along rays, in front of
random backgrounds. It also leaves out the opacity resets of 3DGS, which forget where the first points were: without distances, surfaces ended up 25 and 48 cm off with
them in the two test rooms, and 11 and 12 cm without. `--plain` trains plain 3DGS instead.

**What was tested.** The synthetic rooms were trained on an H200 and on an RTX 5000 Ada: 15,000 steps take 60 to 90 seconds and less than 1 GB of GPU memory. Poses from
COLMAP were right to a millimetre in a textured room. `benchmarks/real_rooms.py` trains captures from [public photos of three real rooms](GAUSSIAN_FIELDS.md).

### Walls need distances

The most important lesson of the first real trainings: a capture can reproduce every photo and still have its walls in the wrong place, because a bare wall looks the same
at any depth. From photos of the table alone, surfaces ended up half a metre off (median); with distances they are 2 to 3 cm off. So give the training distances if you can:

- **A phone or tablet with a depth sensor**, and an app that exports poses and depth maps. `train_gaussians.py DATASET` reads
  [nerfstudio's format](https://docs.nerf.studio/quickstart/data_conventions.html): a `transforms.json` whose frames name a `depth_file_path` (16-bit PNG in millimetres, 0 where unknown).
- **Without one**, `--photos` uses the distances of the points COLMAP matched. There are none on bare walls, so tape printed pages, posters or newspaper to them.

## Which captures the papers need

At least three, covering the cases that behave differently:

| Case | Example | What to expect |
|---|---|---|
| Room lit by small lamps | `room_lamps`; your own room at night; ScanNet++ | largest gain, *if* the lamps' true radiance is known |
| Room lit by windows | `room_window`; Mip-NeRF 360 `room`, `kitchen` | moderate gain |
| Even light | `room_glow`; Mip-NeRF 360 `garden`, overcast | none; MIS must not lose to BSDF sampling |

## Radiance: the step that is easy to get wrong

1. **Decode.** Trainers learn the photographs' display values, so the stored colours
   are sRGB-encoded. As light they must be linear: use `transfer="srgb"`. Without it
   dark walls light the object several times too strongly.
2. **Clipping.** An ordinary photograph clips lamps and windows at 1. In our rooms that
   removes most of the lamps' light and nearly all of the benefit of light sampling
   (see the results in [GAUSSIAN_FIELDS.md](GAUSSIAN_FIELDS.md)). Capture HDR
   brackets, or repeat a few photos with a short exposure;
   `benchmarks/capture_planning.py` studies which ones. Then fuse the brackets into
   linear images, train on those, and leave `transfer` at its default.

## The sampling study on any other capture

```xml
<Objects>
  <GaussianField file="point_cloud.ply" transfer="srgb">
    <Rotation x="180" y="0" z="0"/>   <!-- COLMAP is y-down; adjust per capture -->
  </GaussianField>
  <Sphere> ... </Sphere>              <!-- the inserted object, standing on a surface -->
</Objects>
```

The rest of the file is as in `captures/room_lamps/hdr.xml` (written by
`capture_rooms.py`). Then:

```bash
python3 benchmarks/field_study.py my_scene.xml --white 1.0 --time 20 --seeds 10 --ref-time 600 --name real_captures
```

It prints each method's error relative to BSDF sampling with a 95% interval, measured
on the inserted objects only. On an idle machine the default settings take about three
minutes per scene; the settings above, for publication, about an hour.

## Decision for paper 1

Our method is `mixture` in `benchmarks/field_study.py`: compensation, one MIS weight per ray, and light samples from a small mixture that is fitted to where the light at the objects comes from
([how it works](GAUSSIAN_FIELDS.md#which-gaussians-to-light-sample-stage-5)). It grew with four runs of the study in trained captures.

**The first run** (`benchmarks/results/trained_sampling`, two rooms, one weight per Gaussian) kept the ranking but not the gain. Compensated
selection had a lower error than BSDF sampling and than selection by power in all six captures, but in five of them only 4 to 16% lower than BSDF sampling. The
likely cause: training stacks many Gaussians in a lamp, and each had its own weight. `benchmarks/overlap_study.py` shows the effect with lamps made of overlapping Gaussians.

**The second run** (`benchmarks/results/trained_rays`, four rooms) had one weight per ray and lights chosen by power. It decided that the sampling paper stands on trained data: 8.5 to 18 times less
error than BSDF sampling in the HDR captures of lamps, panels and window, and less error in all twelve captures.

**The third run** (`benchmarks/results/trained_mixture_even`) had the mixture, the same at every point: 12 to 102 times less error than BSDF sampling in the same three captures, and again less in all twelve.

**The fourth run** (`--steps noise`, `benchmarks/results/trained_mixture`, the one in the paper) weighs the mixture at every point, in captures that were trained again: 13 to 136 times less error, and less in all twelve
([table](GAUSSIAN_FIELDS.md#which-gaussians-to-light-sample-stage-5)). Lamps found by a perfect threshold have 1.2 to 5.7 times its error there.

**Real rooms** (`benchmarks/real_rooms.py`): 7.7 to 23 times less error with HDR photos, and little gained with ordinary photos, which clip every lamp (0.89-1.03x the error of BSDF sampling).

`lights.json` next to the results tells how many light-sampled Gaussians the ray of a light sample meets, which is what one weight per Gaussian suffers from.
