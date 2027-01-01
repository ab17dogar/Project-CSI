"""Writes the findings in docs/LIGHT_AWARE_CAPTURE.md from benchmarks/results: python3 paper2/update_guide.py"""
import re
import make_figures as m
import numpy as np
s=m.load('light_subject'); e=m.load('light_elsewhere'); h=m.load('light_plan_hdr')+m.load('light_plan_hdr_b'); c=m.load('light_plan_clipped')+m.load('light_plan_clipped_b'); st=m.load('light_stress')
off=lambda q,k: f"{100*m.by_room(q,lambda g:m.off(g,k)):.0f}%"; rng=lambda q: f"{m.by_room(q,m.ratio):.1f}"
S=lambda n,k,p: m.pick(s,photos=n,input=k,paper=p)
rows="\n".join(f"| {lab} | {off(S(n,k,1),'known')} | **{off(S(n,k,1),'estimate')}** | {rng(S(n,k,0))} | **{rng(S(n,k,1))}** |" for lab,n,k in (("4 photos of the table, HDR",4,'hdr'),("4 photos, ordinary",4,'clipped'),("8 photos, ordinary",8,'clipped'),("24 photos, ordinary",24,'clipped')))
al=s+h+c+e+st; R=lambda r,k,n: f"{m.by_room(m.pick(r,strategy=k,added=n),m.ratio):.2f}"
plan="\n".join(f"| {lab} | "+" | ".join(R(r,k,n) for n in (0,1,2,4,6))+" |" for lab,r,k in (("HDR: most new surface (an oracle)",h,'surface'),("**HDR: ours**",h,'look ahead'),("Ordinary: the oracle, every photo bracketed",c,'bracket'),("**Ordinary: ours**",c,'look ahead')))
hold=f"{m.coverage(al)[0]:,} of {m.coverage(al)[1]:,}"
EL=lambda p: rng(m.pick(e,photos=4,input='hdr',paper=p))
P=lambda case,n: m.pick(st,case=case,photos=n)
trained, others = m.load_trained()[0], m.load_trained("light_trained_test")[0]
T = lambda rows, name: m.pick(rows, capture=name, paper=1)
cells = lambda q: f"{off(q,'known')} | **{off(q,'estimate')}** | {rng(q)}"
real = "\n".join(f"| {lab} | {cells(T(trained,k))} | {cells(T(others,k))} |" for lab, k in (
    ("80 photos of the table, HDR", "casual-hdr"), ("80 photos of the table, ordinary", "casual"), ("the whole room, ordinary", "complete"), ("the whole room, HDR", "complete-hdr")))
both = trained + others
photos = m.load("light_real"); sheet, missed = m.pick(photos, paper=1), [r for r in photos if not r["holds"]]
change = lambda room, kind, n=4: f"{off(m.pick(sheet, room=room, kind=kind, photos=n), 'known')} to {off(m.pick(sheet, room=room, kind=kind, photos=n), 'estimate')}"
alone = lambda kind, n: off(m.pick(sheet, kind=kind, photos=n), "one_light")
real_photos = "\n".join(f"| {n}, {label} | {cells(m.pick(sheet, photos=n, kind=kind))} |" for kind, label in (("clip", "ordinary"), ("hdr", "HDR")) for n in (4, 12))
folded, key = m.load("light_real_folded"), lambda r: tuple(r[k] for k in ("room", "place", "photos", "set", "kind"))
of_flat = {key(r): r for r in sheet}
fold = "" if not folded else "- **Fold the sheet** and stand it up like a roof, in two photos instead of one: with four photos of the place the range narrows from " + " and from ".join(
    f"{rng([of_flat[key(r)] for r in m.pick(folded, kind=kind, photos=4)])} to {rng(m.pick(folded, kind=kind, photos=4))} {label}" for kind, label in (("clip", "(ordinary)"), ("hdr", "(HDR)"))) + f". It holds the truth in {m.coverage(folded)[0]} of {len(folded)} cases.\n"
sheets, misses = m.pick(s, paper=1), [r for r in al if not r["holds"]]
worse = [r for r in sheets if abs(r["estimate"] - 1) > abs(r["known"] - 1)]
ablation = m.load('light_ablation')
sheet_only = lambda kind: off(m.pick(ablation, method='unseen = what the sheet asks for', input=kind), 'estimate')
text=f'''## What we found

![A real conference room, and three objects on its table: as captured, as estimated, at both ends of the range, and in truth](../paper2/figures/teaser.png)

*Four ordinary photos of a table in a real room. Above the objects: all that they see (hatched: what no photo shows). Numbers: brightness relative to the
truth, for which all 190 photos of the room stand in. Photographs: EAG-PT data set, CC BY 4.0.*

Six synthetic rooms with different lights, 84 photos each, path-traced truth. Error of an inserted object's brightness, and
the range of what the walls still allow (brightest over darkest):

| Capture | Error as captured | Error of the estimate | Range | Range with a sheet of paper |
|---|---:|---:|---:|---:|
{rows}

- **The range is honest.** Over all experiments it holds the truth in {hold} cases. In the {m.word(len(misses))} exceptions the light the capture *already shows* is too bright; missing light never escaped the range.
  For this the captured lamps have to be right: before they were scaled to send the light of the photos, 120 ranges began above the truth.
- **A sheet of paper is worth more than twenty photos of the subject.** Four photos of the table and the paper leave less doubt than
  24 without it. It also helps objects elsewhere in the room, {min(m.col(e,'distance')):.1f} to {max(m.col(e,'distance')):.1f} m from where it lay: with four HDR photos the range narrows
  from {EL(0)} to {EL(1)}.
- **Broken assumptions widen the range instead of making it wrong.** With striped walls, posters and planks the capture reports
  {100*np.mean(m.col(P('patterned',4),'accuracy')):.0f}% error of its own instead of {100*np.mean(m.col(P('as assumed',4),'accuracy')):.0f}%, and the range grows from {rng(P('as assumed',4))} to {rng(P('patterned',4))}. It holds the truth in {m.coverage(st)[0]} of {len(st)} such cases.
- **The estimate hardly ever does harm.** With the sheet of paper it is farther from the truth than the capture as it is in {len(worse)} of {len(sheets)} cases.
- **The sheet alone is not enough.** If everything unseen sends the same light, as much as the sheet asks for, the objects are off by {sheet_only('hdr')} (HDR) and {sheet_only('clipped')} (ordinary photos). The sheet tells how much light is missing,
  the walls tell where it is.
- **The planner knows where to look.** Range after adding shots to four photos of the table and one of the paper:

| Shots added | 0 | 1 | 2 | 4 | 6 |
|---|---:|---:|---:|---:|---:|
{plan}

**Trained captures.** Five of the rooms, trained with 3D Gaussian Splatting on a GPU from rendered photos. The settings were chosen on the rooms with lamps and
with a window ([results](../benchmarks/results/light_trained)), then fixed for the rooms with ceiling panels, a partition and a glowing ceiling
([results](../benchmarks/results/light_trained_test)). The range holds in {m.coverage(both)[0]} of {len(both)} cases. Average over a white cube at three places, with a sheet of
paper:

| Capture | Lamps, window: as captured | estimate | range | Other three: as captured | estimate | range |
|---|---:|---:|---:|---:|---:|---:|
{real}

Clipped windows and lamps, and walls that are uneven by centimetres, make these harder than the exact captures above. HDR photos of the table alone help only
if the lights are in them: photos of a table show half of the ceiling. Photograph the ceiling, too, and give the training distances if you can
([why](CAPTURES.md#walls-need-distances)).

**Real photos.** Three rooms that others photographed with exposure series (`benchmarks/real_light.py`, [results](../benchmarks/results/light_real)): a classroom, a conference room and a lecture room of 16 x 11 m.
A white cube at {len({(r["room"], r["place"]) for r in photos})} places, 4 or 12 photos that show the place, and all photos of the room (99 to 278) as the truth. The range holds in {m.coverage(photos)[0]} of {len(photos)} cases, with a sheet of paper in {m.coverage(sheet)[0]} of {len(sheet)}. Average over the rooms, with a sheet of paper:

| Photos of the place | As captured | estimate | range |
|---|---:|---:|---:|
{real_photos}

- The estimate helps in every room, with ordinary photos ({", ".join(change(k, "clip") for k in m.REAL)} with four) and with HDR photos ({", ".join(change(k, "hdr") for k in m.REAL)}). Only where the photos already show nearly all of the light, as twelve HDR photos
  of the lecture room do, it adds a little that is not there ({change("lectureroom", "hdr", 12)}).
- The sheet alone, with the same light from everything unseen, is off by {alone("clip", 4)} with four ordinary photos and by {alone("hdr", 4)} with four HDR photos. With twelve HDR photos it does as well as the walls ({alone("hdr", 12)}).
- The ranges are wide, because these captures explain their own walls to within {100*m.by_room(photos,lambda g:m.col(g,'accuracy').mean()):.0f}% only ({100*np.mean(m.col(P('as assumed',4),'accuracy')):.0f}% in the synthetic rooms).{f" Without a sheet of paper {m.word(len(missed))} of them start above the truth." if missed and all(r["lo"] > 1 and not r["paper"] for r in missed) else ""}
{fold}- The sheet did not really lie there: its color is computed from the truth. Distances come from a capture of all photos.

What did *not* work, so that nobody has to try again: the light that fits the walls best (it fits noise); errors
measured in logarithms (local optima make the range too narrow without warning); a hard error limit for every tile (it can exclude the truth);
rays aimed at every unseen patch (no gain); other notions of simple light, such as the least power of the hidden lamps among
surfaces that reflect (as accurate, and it looks no more like the room). Two limits to keep in mind: the range assumes hidden light spread over patches of at least 0.6 m,
and with smaller patches it gets wider; and for single pixels, above all on mirrors, it is less reliable than for whole objects.

'''
p = m.ROOT / 'docs' / 'LIGHT_AWARE_CAPTURE.md'
d = p.read_text()
i=d.find('## What we found'); j=d.index('## Use it on your own capture')
d=(d[:i] if i>=0 else d[:j])+text+d[j:]
q4=(rng(S(4,'hdr',0)),rng(S(4,'hdr',1)),rng(S(24,'hdr',0)))
d=re.sub(r'narrows the range \(brightest over darkest\) from [\d.]+ to [\d.]+; twenty more photos of the subject narrow it to [\d.]+\.',f'narrows the range (brightest over darkest) from {q4[0]} to {q4[1]}; twenty more photos of the subject narrow it to {q4[2]}.',d)
p.write_text(d)
