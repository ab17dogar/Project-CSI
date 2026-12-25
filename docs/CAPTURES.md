# Running the study on real, trained captures

Every result in this repository so far uses *synthetic* captures: rooms path traced
and fused into Gaussians without optimization (`benchmarks/capture_rooms.py`). A paper
needs trained ones. That takes a CUDA GPU, which the development machine does not have.
Everything after training runs on a CPU.

## 1. Captures to train

At least three, covering the cases that behave differently:

| Case | Example | What to expect |
|---|---|---|
| Room lit by small lamps | your own room at night; ScanNet++ | largest gain, *if* the lamps' true radiance is known |
| Room lit by windows | Mip-NeRF 360 `room`, `kitchen` | moderate gain |
| Even light | Mip-NeRF 360 `garden`, overcast | none; MIS must not lose to BSDF sampling |

Any trainer that writes the standard `.ply` works (the reference implementation,
gsplat, nerfstudio's splatfacto):

```bash
python train.py -s <dataset> --eval --iterations 30000
# -> output/<run>/point_cloud/iteration_30000/point_cloud.ply
```

The synthetic rooms can be trained too, which is the one case with exact ground
truth for the inserted objects. Their views come from `capture_rooms.py` through
`make_dataset.py`'s layout; see [DATASETS.md](DATASETS.md).

## 2. Radiance: the step that is easy to get wrong

1. **Decode.** Trainers learn the photographs' display values, so the stored colours
   are sRGB-encoded. As light they must be linear: use `transfer="srgb"`. Without it
   dark walls light the object several times too strongly.
2. **Clipping.** An ordinary photograph clips lamps and windows at 1. In our rooms that
   removes most of the lamps' light and nearly all of the benefit of light sampling
   (see the results in [GAUSSIAN_FIELDS.md](GAUSSIAN_FIELDS.md)). Capture HDR
   brackets, or repeat a few photos with a short exposure;
   `benchmarks/capture_planning.py` studies which ones. Then fuse the brackets into
   linear images, train on those, and leave `transfer` at its default.

## 3. Scene and study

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

## 4. Decision

- `comp_tree` or `comp_power` clearly below `mis_power` and `emitters` on HDR captures:
  the sampling paper stands on real data.
- Equal to `emitters` everywhere: the contribution shrinks to "no emitter mask
  needed". Lead with the capture-planning problem instead
  ([NEW_DIRECTION.md](NEW_DIRECTION.md)).
- Worse than `bsdf` anywhere: a bug or a new effect. Synthetic captures never show it.
