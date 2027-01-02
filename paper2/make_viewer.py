#!/usr/bin/env python3
"""What the walls allow, in one HTML file: part of the supplement.

    python3 paper2/make_viewer.py        # writes paper2/supplement_images.html

Compares the objects under two lights: as captured, our estimate, the darkest and the brightest light that the walls
allow, anything between these two (every mixture of two consistent lights is consistent, and a picture is linear in the
light), and the truth. Takes what benchmarks/light_pictures.py has rendered. The file holds everything it needs, loads
nothing from the network and names no author.
"""
import base64
import io
import json

import numpy as np

from make_figures import HERE, composed

CASES = {("real_conference", "clipped"): "Conference room (real), ordinary photos", ("real_classroom", "clipped"): "Classroom (real), ordinary photos",
         ("real_conference", "hdr"): "Conference room (real), full range", ("room_window", "clipped"): "Window, ordinary photos",
         ("room_lamps", "hdr"): "Lamps, full range", ("room_uplight", "hdr"): "Uplighter, full range"}
LIGHTS = {"known": "As captured", "estimate": "Our estimate", "darkest": "Darkest that the walls allow", "brightest": "Brightest that the walls allow", "between": "Anything between", "truth": "Truth"}
LUMINANCE, GAMMA = np.array([0.2126, 0.7152, 0.0722]), 2.2

PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>What the Walls Know: everything that the walls allow</title>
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
.stage canvas { display: block; width: 100%; height: auto; user-select: none; }
.stage .right { position: absolute; inset: 0; }
.stage .line { position: absolute; top: 0; bottom: 0; width: 2px; margin-left: -1px; background: #fff; box-shadow: 0 0 0 1px rgba(0, 0, 0, .55); pointer-events: none; }
.stage span { position: absolute; bottom: .5rem; max-width: 46%; padding: .15rem .5rem; border-radius: .25rem; background: rgba(0, 0, 0, .72); color: #fff; font-size: .85rem; pointer-events: none; }
.stage .left-name { left: .5rem; } .stage .right-name { right: .5rem; text-align: right; }
.divider { width: 100%; margin: .5rem 0 .6rem; accent-color: var(--mark); }
.sides { display: grid; grid-template-columns: repeat(auto-fit, minmax(19rem, 1fr)); gap: 1.5rem; }
h2 { font-size: 1rem; margin: 0 0 .5rem; }
.lights { display: grid; gap: .3rem; margin: 0 0 .8rem; }
.lights button { display: flex; justify-content: space-between; gap: 1rem; padding: .35rem .7rem; }
.lights b { font-weight: 600; font-variant-numeric: tabular-nums; }
.mix { display: flex; align-items: center; gap: .6rem; margin: 0 0 .8rem; font-size: .9rem; color: var(--soft); }
.mix input { flex: 1; min-width: 0; accent-color: var(--mark); }
.seen { width: 100%; height: auto; display: block; border-radius: .4rem; }
figure { margin: 0; } figcaption { font-size: .9rem; color: var(--soft); margin-top: .3rem; }
.photos { display: grid; grid-template-columns: repeat(auto-fit, minmax(9rem, 1fr)); gap: .5rem; }
.photos img { width: 100%; height: auto; display: block; border-radius: .25rem; }
.below { margin: 1.5rem 0 0; }
.note { margin-top: 1.5rem; font-size: .9rem; }
</style>
</head>
<body>
<main>
<h1>What the Walls Know: everything that the walls allow</h1>
<p>Three objects on a table, lit by what four photos show, by our estimate from these photos and a sheet of white paper, and by the darkest and the brightest light that the walls allow. Every mixture of these two explains the walls, too:
the sliders below the picture go through all of them. Drag across the picture to compare two lights. Numbers: brightness of the objects relative to the truth. Keys: 1 to 6 for the light on the right, with Shift on the left; C for the next capture.</p>
<div class="captures" role="group" aria-label="Capture" id="captures"></div>
<div class="stage" id="stage"><canvas id="left" role="img"></canvas><canvas id="right" role="img" class="right"></canvas><div class="line" id="line"></div><span class="left-name" id="left-name"></span><span class="right-name" id="right-name"></span></div>
<input class="divider" id="divider" type="range" min="0" max="100" step="0.5" value="50" aria-label="Where the left picture ends and the right one begins">
<div class="sides" id="sides"></div>
<section class="below"><h2>The four photos</h2><div class="photos" id="photos"></div></section>
<p class="note">The darkest and the brightest light are those for the green channel and the average of the three objects, in the color of what the estimate adds. In the real rooms, all photos of the room together stand in for the truth.
All pictures of a capture have the same exposure. Photographs of the real rooms: EAG-PT data set, CC BY 4.0.</p>
</main>
<script>
const DATA = /*DATA*/, LIGHTS = /*LIGHTS*/, GAMMA = /*GAMMA*/;
const $ = id => document.getElementById(id), keys = Object.keys(LIGHTS), names = Object.keys(DATA), SIDES = ["left", "right"];
const state = { capture: names[0], left: "known", right: "estimate", at: 50, mix: { left: 0.5, right: 0.5 } };
const encode = Uint8ClampedArray.from({ length: 4097 }, (_, i) => Math.round(255 * Math.pow(i / 4096, 1 / GAMMA)));
const loaded = {};
for (const side of SIDES) {
  const s = document.createElement("section"), t = side === "left" ? "Left" : "Right";
  s.innerHTML = `<label class="mix">darkest<input type="range" min="0" max="1" step="0.005" value="0.5" id="${side}-mix" aria-label="${t}: between the darkest and the brightest light">brightest</label>
<h2 id="${side}-title">${t}</h2><div class="lights" role="group" aria-labelledby="${side}-title" id="${side}-lights"></div>
<figure><canvas class="seen" role="img" id="${side}-seen"></canvas><figcaption id="${side}-caption"></figcaption></figure>`;
  $("sides").append(s);
  $(side + "-mix").addEventListener("input", e => { state.mix[side] = Number(e.target.value); state[side] = "between"; show(); });
}
// A picture as linear values: the files hold them relative to the brightest one, with a gamma curve.
async function linear(url, most) {
  const image = new Image();
  image.src = url;
  await image.decode();
  const c = document.createElement("canvas");
  [c.width, c.height] = [image.naturalWidth, image.naturalHeight];
  const g = c.getContext("2d", { willReadFrequently: true });
  g.drawImage(image, 0, 0);
  const bytes = g.getImageData(0, 0, c.width, c.height).data, out = new Float32Array(c.width * c.height * 3);
  const decode = Float32Array.from({ length: 256 }, (_, i) => most * Math.pow(i / 255, GAMMA));
  for (let i = 0, j = 0; i < bytes.length; i += 4) { out[j++] = decode[bytes[i]]; out[j++] = decode[bytes[i + 1]]; out[j++] = decode[bytes[i + 2]]; }
  return { width: c.width, height: c.height, values: out };
}
function fetchCapture(name) {
  return loaded[name] ??= (async () => {
    const out = { picture: {}, seen: {} };
    await Promise.all(["picture", "seen"].flatMap(kind => Object.entries(DATA[name][kind]).map(async ([light, url]) => { out[kind][light] = await linear(url, DATA[name].most[kind]); })));
    return out;
  })();
}
function draw(canvas, lights, light, mix) {
  const a = lights[light === "between" ? "darkest" : light], b = light === "between" ? lights.brightest : null;
  if (canvas.width !== a.width || canvas.height !== a.height) [canvas.width, canvas.height] = [a.width, a.height];
  const g = canvas.getContext("2d"), image = g.createImageData(a.width, a.height), out = image.data, p = a.values, q = b && b.values;
  for (let i = 0, j = 0; j < p.length; i += 4) {
    for (let k = 0; k < 3; k++, j++) out[i + k] = encode[Math.min(4096, Math.round(4096 * (q ? (1 - mix) * p[j] + mix * q[j] : p[j])))];
    out[i + 3] = 255;
  }
  g.putImageData(image, 0, 0);
}
function brightness(c, light, mix) { return light === "between" ? (1 - mix) * c.brightness.darkest + mix * c.brightness.brightest : c.brightness[light]; }
function group(parent, items, chosen, choose) {
  const focused = parent.contains(document.activeElement);
  parent.replaceChildren(...items.map(([key, name, number]) => {
    const b = document.createElement("button");
    b.type = "button";
    b.setAttribute("aria-pressed", key === chosen);
    b.append(name);
    if (number) { const n = document.createElement("b"); n.textContent = number; b.append(n); }
    b.onclick = () => choose(key);
    return b;
  }));
  if (focused) parent.querySelector('[aria-pressed="true"]').focus();
}
async function show() {
  const name = state.capture, c = DATA[name];
  group($("captures"), names.map(n => [n, DATA[n].name]), name, n => { state.capture = n; photos(); show(); });
  for (const side of SIDES) {
    const light = state[side], number = k => brightness(c, k, state.mix[side]).toFixed(2), label = `${LIGHTS[light]} ${number(light)}`;
    $(side + "-name").textContent = label;
    for (const id of [side, side + "-seen"]) $(id).setAttribute("aria-label", `${c.name}: ${id === side ? "the objects" : "what they see"}, ${label}`);
    $(side + "-caption").textContent = "What the objects see" + (light === "known" || light === "truth" ? ". Hatched: what no photo shows." : ".");
    group($(side + "-lights"), keys.map(k => [k, LIGHTS[k], number(k)]), light, k => { state[side] = k; show(); });
    $(side + "-mix").value = state.mix[side];
  }
  split();
  const all = await fetchCapture(name);
  if (name !== state.capture) return;
  for (const side of SIDES) { draw($(side), all.picture, state[side], state.mix[side]); draw($(side + "-seen"), all.seen, state[side], state.mix[side]); }
}
function photos() {
  $("photos").replaceChildren(...DATA[state.capture].photos.map((url, i) => { const p = new Image(); p.src = url; p.alt = `Photo ${i + 1} of 4`; return p; }));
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
document.addEventListener("keydown", e => {
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const n = /^(?:Digit|Numpad)([1-9])$/.exec(e.code);
  if (n && keys[n[1] - 1]) { state[e.shiftKey ? "left" : "right"] = keys[n[1] - 1]; show(); }
  else if (e.key.toLowerCase() === "c") { state.capture = names[(names.indexOf(state.capture) + 1) % names.length]; photos(); show(); }
});
photos();
show();
</script>
</body>
</html>
"""


def packed(image, quality=97):
    """Values from 0 to 1 as a file inside the page."""
    from PIL import Image
    out = io.BytesIO()
    Image.fromarray((255 * np.clip(image, 0, 1) ** (1 / GAMMA) + 0.5).astype(np.uint8)).save(out, "WEBP", quality=quality, method=6)
    return "data:image/webp;base64," + base64.b64encode(out.getvalue()).decode()


def case(z):
    """One capture: every picture and every panorama relative to the brightest value among them, which `most` tells the page."""
    mask = z["mask"]
    middle, rows = np.nonzero(mask.any(1))[0][[0, -1]].mean(), round(mask.shape[1] * 9 / 16)
    top = int(np.clip(middle - rows / 2, 0, mask.shape[0] - rows))
    cut = slice(top, top + rows)
    exposure = min(0.3 / np.median(z["room"] @ LUMINANCE), 0.42 / np.mean(z["truth"] @ LUMINANCE))
    i, j = np.mgrid[:z["known_lost"].shape[0], :z["known_lost"].shape[1]]
    hatch = np.where((i + j) // 5 % 2, 0.62, 0.8)[..., None] ** GAMMA
    picture, seen = {}, {}
    for light in LIGHTS:
        if light == "between":
            continue
        picture[light], seen[light] = exposure * composed(z, light)[cut], exposure * z[f"{light}_seen"]
        if f"{light}_lost" in z.files:  # what no photo shows is hatched
            lost = np.clip(z[f"{light}_lost"], 0, 1)[..., None]
            seen[light] = np.clip(seen[light], 0, 1) * (1 - lost) + lost * hatch
    # Everything stays below white in the files, or a mixture would be too dark where the brightest picture clips.
    most = {"picture": float(np.clip(max(np.quantile(p[mask[cut]], 0.9995) for p in picture.values()), 1, 12)), "seen": float(np.clip(max(np.quantile(p, 0.995) for p in seen.values()), 1, 12))}
    return {"most": {k: round(v, 4) for k, v in most.items()}, "brightness": {k: round(float(z[k][:, 1].mean() / z["truth"][:, 1].mean()), 3) for k in LIGHTS if k != "between"},
            "picture": {k: packed(v / most["picture"]) for k, v in picture.items()}, "seen": {k: packed(v / most["seen"]) for k, v in seen.items()},
            "photos": [packed(exposure * p, 85) for p in z["photos"]]}


def main():
    from capture_rooms import OUT
    data = {}
    for (room, kind), name in CASES.items():
        f = OUT / room / "light_pictures" / f"{kind}.npz"
        if f.is_file():
            data[f"{room}_{kind}"] = {"name": name, **case(np.load(f))}
        else:
            print("without", name, "- benchmarks/light_pictures.py has not rendered it here")
    out = HERE / "supplement_images.html"
    out.write_text(PAGE.replace("/*DATA*/", json.dumps(data)).replace("/*LIGHTS*/", json.dumps(LIGHTS)).replace("/*GAMMA*/", str(GAMMA)))
    print(f"wrote {out}: {len(data)} captures, {out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
