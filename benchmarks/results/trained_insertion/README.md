# Objects in trained captures

`python3 benchmarks/trained_rooms.py room_lamps room_window --steps photos train insertion pictures --captures complete-hdr complete --device cpu`

Three objects in captures that 3DGS trained from 240 path-traced photos of the whole room, with full dynamic range (`complete-hdr`) and
as ordinary photos (`complete`), against the path-traced room with the objects. `<room>/table.csv` has the errors
([what they mean](../../insertion_study.py)), `<room>/pictures` what it looks like, and `<room>/training.json` describes the captures.

These captures were trained on a CPU (`--device cpu`), and the study of the noise (`../trained_mixture`) uses them, too. Those of `../trained_rays` were trained on a GPU, from the same photos and by the same program.
They are not identical, but equally good: 1% fewer or more Gaussians, the same PSNR on photos left out, and surfaces off by the same 2.0 cm (median).
