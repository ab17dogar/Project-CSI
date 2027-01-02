#!/usr/bin/env python3
"""The pictures of all methods in one HTML file, to compare them pixel by pixel: part of the supplement.

    python3 paper/make_viewer.py        # writes paper/supplement_images.html

Takes the captures that have a picture of every method in benchmarks/results/noise_images_large/, or else in
noise_images/, where the pictures of the paper are. The file holds everything it needs, loads nothing from the network
and names no author.
"""
import base64
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parent / "benchmarks" / "results"
METHODS = {"bsdf": "BSDF sampling", "mis_power": "Selection by power, standard MIS", "mis_power_M16": "Power, resampled (one of 16 samples)", "mis_tree_cost": "Light hierarchy, standard MIS",
           "emitters_ray": "Emitters by threshold, one weight per ray", "map_ray": "Maps of the light at the objects", "comp_power_ray": "Compensated, one weight per ray", "mixture": "Ours", "reference": "Reference"}
CAPTURES = {"real_classroom_complete-hdr": "Classroom (photographs)", "real_conference_complete-hdr": "Conference room (photographs)", "real_lectureroom_complete-hdr": "Lecture room (photographs)",
            "real_lectureroom_complete-hdr_dragon": "Lecture room, dragon",
            "room_lamps_complete-hdr": "Lamps (rendered photos)", "room_window_complete-hdr": "Window (rendered photos)", "room_uplight_hdr": "Uplighter (idealized)"}

PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Everything Emits: pictures after the same time</title>
<style>
:root { color-scheme: light dark; --ink: #1d1d1b; --soft: #5a5954; --line: #d6d5cf; --page: #fbfaf7; --raised: #ffffff; --mark: #1f66bd; --on-mark: #ffffff; }
@media (prefers-color-scheme: dark) { :root { --ink: #ecebe6; --soft: #aeada6; --line: #3c3c39; --page: #171716; --raised: #22221f; --mark: #6fa8ee; --on-mark: #10131a; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink); font: 1rem/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width: 68rem; margin: 0 auto; padding: 1.5rem 1rem 3rem; }
h1 { font-size: 1.45rem; line-height: 1.25; margin: 0 0 .35rem; }
p { max-width: 46rem; margin: 0 0 1rem; color: var(--soft); }
button { font: inherit; color: inherit; background: var(--raised); border: 1px solid var(--line); border-radius: .4rem; cursor: pointer; text-align: left; }
button:hover { border-color: var(--mark); }
button:focus-visible, input:focus-visible { outline: 3px solid var(--mark); outline-offset: 2px; }
button[aria-pressed="true"] { background: var(--mark); border-color: var(--mark); color: var(--on-mark); }
.captures { display: flex; flex-wrap: wrap; gap: .4rem; margin: 0 0 1rem; }
.captures button { padding: .4rem .8rem; }
.stage { position: relative; width: 100%; border-radius: .4rem; overflow: hidden; touch-action: pan-y; cursor: ew-resize; background: #000; }
.stage img { display: block; width: 100%; height: auto; image-rendering: pixelated; user-select: none; }
.stage .right { position: absolute; inset: 0; }
.stage .line { position: absolute; top: 0; bottom: 0; width: 2px; margin-left: -1px; background: #fff; box-shadow: 0 0 0 1px rgba(0, 0, 0, .55); pointer-events: none; }
.stage span { position: absolute; bottom: .5rem; max-width: 46%; padding: .15rem .5rem; border-radius: .25rem; background: rgba(0, 0, 0, .72); color: #fff; font-size: .85rem; pointer-events: none; }
.stage .left-name { left: .5rem; } .stage .right-name { right: .5rem; text-align: right; }
.divider { width: 100%; margin: .6rem 0 1.2rem; accent-color: var(--mark); }
.sides { display: grid; grid-template-columns: repeat(auto-fit, minmax(19rem, 1fr)); gap: 1.5rem; }
h2 { font-size: 1rem; margin: 0 0 .5rem; }
.methods { display: grid; gap: .3rem; }
.methods button { display: flex; justify-content: space-between; gap: 1rem; padding: .35rem .7rem; }
.methods b { font-weight: 600; font-variant-numeric: tabular-nums; }
.note { margin-top: 1.5rem; font-size: .9rem; }
</style>
</head>
<body>
<main>
<h1>Everything Emits: pictures after the same time</h1>
<p>The objects of the paper in /*COUNT*/ captures, path traced for the same time with each method. Drag across the picture to compare two methods. The numbers are the relMSE on the objects, against the reference.
Keys: 1 to 9 choose the method on the right, with Shift the one on the left, C the next capture.</p>
<div class="captures" role="group" aria-label="Capture" id="captures"></div>
<div class="stage" id="stage"><img alt="" id="left"><img alt="" id="right" class="right"><div class="line" id="line"></div><span class="left-name" id="left-name"></span><span class="right-name" id="right-name"></span></div>
<input class="divider" id="divider" type="range" min="0" max="100" step="0.5" value="50" aria-label="Where the left picture ends and the right one begins">
<div class="sides"><section><h2 id="left-title">Left</h2><div class="methods" role="group" aria-labelledby="left-title" id="left-methods"></div></section>
<section><h2 id="right-title">Right</h2><div class="methods" role="group" aria-labelledby="right-title" id="right-methods"></div></section></div>
<p class="note">All pictures of a capture have the same exposure and are shown without interpolation./*LARGE*/ The captures of the real rooms were trained from photographs of the EAG-PT data set, CC BY 4.0./*DRAGON*/</p>
</main>
<script>
const DATA = /*DATA*/, METHODS = /*METHODS*/;
const $ = id => document.getElementById(id), keys = Object.keys(METHODS), names = Object.keys(DATA);
const state = { capture: names[0], left: "bsdf", right: "mixture", at: 50 };
const digits = e => e === undefined ? "" : e >= 1e-6 ? e.toPrecision(2) : "0";
function group(parent, items, chosen, choose) {
  parent.replaceChildren(...items.map(([key, name, number]) => {
    const b = document.createElement("button");
    b.type = "button";
    b.setAttribute("aria-pressed", key === chosen);
    b.append(name);
    if (number) { const n = document.createElement("b"); n.textContent = number; b.append(n); }
    b.onclick = () => { choose(key); parent.querySelector('[aria-pressed="true"]').focus(); };
    return b;
  }));
}
function show() {
  const c = DATA[state.capture];
  group($("captures"), names.map(n => [n, DATA[n].name]), state.capture, n => { state.capture = n; show(); });
  for (const side of ["left", "right"]) {
    const m = state[side], label = METHODS[m] + (c.errors[m] === undefined ? "" : " " + digits(c.errors[m]));
    $(side).src = c.pictures[m];
    $(side).alt = `${c.name}: ${label}`;
    $(side + "-name").textContent = label;
    group($(side + "-methods"), keys.map(k => [k, METHODS[k], digits(c.errors[k])]), m, k => { state[side] = k; show(); });
  }
  split();
}
function split(at = state.at) {
  state.at = Math.min(100, Math.max(0, at));
  $("right").style.clipPath = `inset(0 0 0 ${state.at}%)`;
  $("line").style.left = state.at + "%";
  $("divider").value = state.at;
}
const follow = e => { const r = $("stage").getBoundingClientRect(); split(100 * (e.clientX - r.left) / r.width); };
$("stage").addEventListener("pointerdown", follow);
$("stage").addEventListener("pointermove", e => { if (e.pointerType === "mouse" || e.buttons) follow(e); });
$("divider").addEventListener("input", e => split(Number(e.target.value)));
$("stage").addEventListener("dragstart", e => e.preventDefault());
document.addEventListener("keydown", e => {
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const n = /^(?:Digit|Numpad)([1-9])$/.exec(e.code);
  if (n && keys[n[1] - 1]) { state[e.shiftKey ? "left" : "right"] = keys[n[1] - 1]; show(); }
  else if (e.key.toLowerCase() === "c") { state.capture = names[(names.indexOf(state.capture) + 1) % names.length]; show(); }
});
show();
</script>
</body>
</html>
"""


def main():
    data, large = {}, True
    for folder, name in CAPTURES.items():
        d = next((d for kind in ("noise_images_large", "noise_images") for d in [RESULTS / kind / folder] if all((d / f"{m}.png").is_file() for m in METHODS)), None)
        if d is None:
            print("without", folder, "- not every method has a picture there")
            continue
        large &= d.parent.name == "noise_images_large"
        errors = json.loads((d / "errors.json").read_text())
        data[folder] = {"name": name, "errors": {m: errors[m] for m in METHODS if m in errors},
                        "pictures": {m: "data:image/png;base64," + base64.b64encode((d / f"{m}.png").read_bytes()).decode() for m in METHODS}}
    out = HERE / "supplement_images.html"
    dragon = " The dragon is a model of the Stanford Computer Graphics Laboratory." if any("dragon" in k for k in data) else ""
    note = " They have four times as many pixels as those in the paper, after the same time per pixel, so the errors differ slightly from the ones printed there." if large else ""
    out.write_text(PAGE.replace("/*COUNT*/", str(len(data))).replace("/*LARGE*/", note).replace("/*DRAGON*/", dragon).replace("/*DATA*/", json.dumps(data)).replace("/*METHODS*/", json.dumps(METHODS)))
    print(f"wrote {out}: {len(data)} captures, {out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
