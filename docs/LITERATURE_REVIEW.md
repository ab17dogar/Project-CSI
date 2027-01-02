# Literature review: captured Gaussian scenes, inserted objects, light transport

## Sixth check, 2 January 2027: every reference again, and the last two weeks

A script compared every entry of both bibliographies with Crossref, DataCite, OpenAlex and arXiv, and two with the pages of their journals: title, authors, year, volume, number, pages. All works exist and are cited correctly. Three have been published or accepted
since they were added, and are cited that way now: PTIR-GS ([ACM TOG 45(6)](https://doi.org/10.1145/3842545), without its acronym in the title), DiffusionLight-Turbo ([IEEE TPAMI 48(6)](https://doi.org/10.1109/tpami.2026.3660066))
and AEGIR (accepted at ICLR 2027). Open: the exact title of the IBM report RC23053 (Kalaiah, Rushmeier and Bernardini 2004), since its PDF could not be loaded.

Twelve searches on arXiv for 18 to 31 December 2026 (light sampling, path tracing and ray tracing with Gaussians, inserted objects, light probes, light estimation, inverse rendering of rooms, path guiding, many lights, photos planned for
light, HDR) and the neighbours of the references in OpenAlex brought these:

| Work | What it does | Relation |
|---|---|---|
| [Unified Gaussian Primitives](https://doi.org/10.1145/3829352), Zhou, Wu and Yan (ACM TOG 46(1), 2026; first on arXiv in 2024) | Gaussians with materials, path traced with next event estimation and MIS. One scene is lit by a logo, neon tubes and candles that were modeled as more than 10,000 emissive Gaussians. Read in part | near to paper 1, which cites it now. Its lamps are modeled, so one knows what emits, and it does not say how they are sampled |
| [Compositional Inverse Rendering](https://arxiv.org/abs/2612.27394), Barranger, Kawahara and Nishino (16 December 2026) | light and reflectance from one to five objects of known shape in one photo, each of them "a light probe, albeit a lossy one", put together by how much each can tell. Introduction read | the same view of objects as paper 2 has of walls; one answer, no range; cited in paper 2 |
| [PanDORA](https://arxiv.org/abs/2407.06150), Karimi Dastjerdi et al. (ICCP 2026) | two panoramic cameras on one stick, one of them exposed a hundred times shorter, record all light of a room on a walk. Introduction read | the other way out: record everything. Cited in paper 2 |
| [GaIR-Agent](https://arxiv.org/abs/2612.48566) (30 December), [Dr.Agent](https://arxiv.org/abs/2612.14084) (8 December), [Reason2Relight](https://arxiv.org/abs/2612.02417) (1 December 2026) | language models that steer or replace inverse rendering. Abstracts only | one answer each, no light sampling; not cited |

## Fifth check, 1 January 2027: new work on the light around a capture

For the light-aware capture paper again, before its text is finished. Six searches for work since November 2026 and for the sheet of paper. Still not found: a range of
possible light or appearance for an inserted object, photos or exposures planned for the light at a place, a sheet of paper that settles the scale of paint and
light in a captured room. Repeat shortly before the submission.

| Work | What it does | Relation |
|---|---|---|
| [HoliLight](https://arxiv.org/abs/2612.02776), Zhang et al. (1 December 2026) | from one ordinary photo: a set of anisotropic spherical Gaussian lights and an HDR environment map, also for lamps outside the photo. Read (first half) | learned, one answer per photo, no range; cited with the chrome balls |
| [AEGIR](https://arxiv.org/abs/2606.28635), Sabae, Langsteiner, Dihlmann and Lensch (version 3, 25 December 2026) | area emitters with a learned shape and number inside a 2D Gaussian capture, from ordinary photos, with a diffusion prior for the materials. Read | one answer; lamps that no photo shows may be missed, as its appendix says; cited with the other fitted emitters |
| [AutoLight](https://arxiv.org/abs/2612.12511), Zeng et al. (8 December 2026) | point and spot lights for a game scene whose geometry and materials are known, to match a target image. Read (first third) | lights a known scene by wish; not cited |

The advice to hold out whole blocks of data instead of single ones, where neighbours are alike, is that of [Roberts et al. 2017](https://doi.org/10.1111/ecog.02881)
(Ecography 40, 913-929); the test in the real rooms follows it.

The same day, for a sheet of paper that is folded and stands like a roof, six more searches. Not found: folded paper as a light probe, or a matte probe that only has to narrow what walls
leave open. Matte probes with several faces are not new, and the paper says so:

| Work | What it does | Relation |
|---|---|---|
| [View-in-Context](https://dominoweb.draco.res.ibm.com/reports/rc23053.pdf), Kalaiah, Rushmeier and Bernardini (IBM Research Report RC23053, January 2004) | the light at a place from six photos of a cube that one makes of copier paper, and from the shadows it casts, instead of a mirror ball. **Search summaries only**: the server refuses the file from here; the title is that of its running header and has to be checked | the nearest to the folded sheet; cited |
| [The Shading Probe](https://doi.org/10.1145/2542355.2542380), Calian, Mitchell, Nowrouzezahrai and Kautz (SIGGRAPH Asia Technical Briefs 2013) | a printed matte probe with many faces measures shading instead of light, without high dynamic range | the same reason to like matte paper; cited |
| [An Efficient Representation for Irradiance Environment Maps](https://cseweb.ucsd.edu/~ravir/papers/envmap/), Ramamoorthi and Hanrahan (SIGGRAPH 2001) | nine numbers describe the light on matte surfaces | why four directions tell most of it; cited |

## Fourth check, 25 December 2026: bounding and planning the light of a capture

For the light-aware capture paper ([../paper2](../paper2)). Seven targeted searches, again
**search summaries only, no full papers**. Not found: bounds on an inserted object's appearance from visible
surfaces, a guaranteed range of consistent illumination for a room, planning of photos or exposures for the light at a place,
a reference sheet used to settle the paint / light scale of a captured room. Closest:

| Work | What it does, from its summary | Relation |
|---|---|---|
| [Inverse Global Illumination](https://www.pauldebevec.com/Research/IGI/igi-siggraph99-proc.pdf), Yu, Debevec et al. (1999) | recovers reflectance of a room whose light sources are photographed | same equation, lights known and paint unknown; we have both unknown and ask for all solutions |
| [Inverse Light Design for High-Occlusion Environments](https://graphics.cs.aueb.gr/graphics/docs/papers/LightDesign.pdf) | places lights to reach a desired illumination, by optimization over radiosity | linear programs over light transport, for design |
| [Illumination cone](https://www.cs.columbia.edu/%7Ebelhumeur/journal/illuminationcone-ijcv.pdf), Belhumeur and Kriegman (1998); [guaranteed models](https://ar5iv.labs.arxiv.org/html/1307.1437), Zhang et al. (2013) | the images of an object under all possible lights form a convex cone; approximations with worst-case guarantees | the nearest theory: same convexity, for recognition of one object under distant light |
| [Accidental Light Probes](https://arxiv.org/abs/2301.05211), Yu et al. (CVPR 2023); [A Planar Light Probe](https://vision.ucsd.edu/sites/default/files/publications/pdfs/A%20Planar%20Light%20Probe.pdf), Alldrin and Kriegman (2006) | light from shiny objects that happen to be in a photo; from a printed flat pattern | probes; ours are the walls and a blank sheet |
| [Diffusion Posterior Illumination](https://arxiv.org/abs/2310.00362), Lyu et al. (2023) | samples many plausible environment maps for an object of unknown material | shows the ambiguity, with a learned prior and without a guarantee |
| [Manifold Sampling](https://dl.acm.org/doi/fullHtml/10.1145/3680528.3687655), Lyu et al. (2024) | uncertainty of radiance fields; next best view and next best illumination | plans for the image of the captured object, not for light arriving somewhere |
| [IRIS](https://arxiv.org/abs/2401.12977), [RoomLight](https://arxiv.org/abs/2609.28300), [AIR](https://arxiv.org/abs/2612.08726) (December 2026) | materials and lights of rooms from photos | each returns one answer. AIR, read: takes the reflected light from the photos (which fixes the scale), assumes one paint per region that an agent marks, treats clipped surfaces as lower bounds, reports surfaces brighter than white paint could be. It fits the lamps that the agent places, with standard errors; no range over all possible light |
| [Physically-Based Editing of Indoor Scene Lighting](https://cseweb.ucsd.edu/~mkchandraker/pdf/eccv22_indoorlights.pdf), Li et al. (2022) | predicts visible lamps and one invisible lamp and window from an image | the same unknowns, learned |

AIR, Manifold Sampling and Zhang et al. 2013 were read on 26 December 2026 ([what came out](#checked-in-the-full-texts-26-december-2026)).

## Third check, 25 December 2026: what changed

Same limits as before: web searches, abstracts and search summaries, **no full
papers** (arXiv is unreachable from the machine this was written on). The second
check below (18 October) is kept; this section overrides it where they differ.

| Work | What it does, from its summary | Effect on this project |
|---|---|---|
| [GraftRay](https://arxiv.org/abs/2610.37036), Ai and Nießner (Oct 2026) | Path traces meshes and 2D / 3D Gaussians together with stochastic transparency; windows and lamps as analytic area emitters whose radiance is recovered from LDR views; next event estimation toward those emitters with MIS (power heuristic); diffusion priors for materials; differential compositing. Evaluated against path-traced ground truth (FIPT, Physicl) | **Takes C2 and C3 as headlines**, and light sampling of *segmented emitters*. Our remaining difference in sampling: no segmentation, every Gaussian is a potential light, and what is sampled is decided by compensation. A `--field-nee-threshold` baseline imitates its emitter sampling |
| [LiveRelight](https://arxiv.org/abs/2611.34226), Rothenberger, Verbin, Belongie, Kerbl (Nov 2026) | Sub-second relighting edits in Gaussian interiors: visibility-aware sampling of one-sided emitters, sparse radiosity on a triangle proxy | Another emitter-segmentation method; competitor for interactive editing, which we do not target. Read: it picks Gaussians of masked fixtures by radiance times area times opacity and draws a point from each, our "selection by power", for diffuse receivers and without MIS |
| [3DIS](https://arxiv.org/abs/2612.34372), You et al. (Dec 2026) | Approximates a 3DGS scene's illumination by optimized virtual point lights; real-time insertion with shadow maps | Closest to C1's goal, by a biased approximation. `--field-lighting points` is a rough stand-in (power-drawn lights, one energy factor; 3DIS optimizes its lights) |
| [EAG-PT](https://dl.acm.org/doi/full/10.1145/3799902.3811054) (SIGGRAPH 2026) | Names emitter importance sampling with MIS as a way to reduce variance, as future work | Clears one **verify** item in our favour, confirmed in the full text |
| [PTIR-GS](https://arxiv.org/abs/2606.09606) | MIS between BRDF and a spherical-Gaussian *environment* | Clears another, confirmed in the full text |
| [AEGIR](https://arxiv.org/abs/2606.28635) | Explicit area emitters, balance heuristic | As before |
| [Blender 5.3](https://digitalproduction.com/2026/11/11/blender-5-3-splat-happens-and-everything-else-gets-better/) (Nov 2026) | Native splats in Cycles with an emission shader; reported to affect reflections and indirect light. Nothing found on whether the light tree samples them | A baseline reviewers can ask for |

Still not found, after targeted searches: MIS compensation applied to a radiance
field; a light hierarchy over view-dependent Gaussians.

### Planning a capture for its light: no prior work found

Searched for: next-best-view for lighting or relighting; exposure selection for HDR
radiance fields; task-driven view planning for insertion; bounds on an inserted
object's appearance under partly known light.

- Next-best-view for radiance fields is an active field, and optimizes novel views,
  geometry or semantics:
  [FisherRF and LiTe-GS](https://arxiv.org/abs/2609.30393),
  [POp-GS](https://openaccess.thecvf.com/content/CVPR2025/papers/Wilson_POp-GS_Next_Best_View_in_3D-Gaussian_Splatting_with_P-Optimality_CVPR_2025_paper.pdf),
  [AGILE-GS](https://arxiv.org/abs/2609.34176),
  [object-centric NBV](https://arxiv.org/abs/2602.08266),
  [InfoField3D](https://arxiv.org/abs/2611.29230). The nearest in spirit is
  [Manifold Sampling](https://dl.acm.org/doi/fullHtml/10.1145/3680528.3687655)
  (SIGGRAPH Asia 2024), which also picks the next *illumination* to capture a
  relightable object under. None plans for light arriving at an inserted object.
- HDR Gaussian splatting ([HDR-GS](https://arxiv.org/abs/2405.15125),
  [SEHDR](https://arxiv.org/abs/2509.20400)) takes the exposures as given.
- Methods that cope with unseen light *fill it in*: LightHarmony3D fits off-camera
  lights to their traces in shading, GaSLight lights only from what is visible.
  None reports how much of the answer is a guess.

This is the opening described in [NEW_DIRECTION.md](NEW_DIRECTION.md). "Not found"
is not "does not exist": before writing, search Google Scholar for forward citations
of FisherRF, GaSLight and LightHarmony3D, and the robotics venues (ICRA, IROS, RSS).

---

Second check, 18 October 2026. It supports
[RESEARCH_DIRECTION.md](RESEARCH_DIRECTION.md) and replaces the first, shorter
check made there.

**Method and limits.** Web searches over 2024-2026 work: arXiv, CVPR, ICCV,
EGSR, SIGGRAPH and SIGGRAPH Asia listings, vendor documentation. Each entry is
summarized from its abstract, project page or documentation, **not from the
full paper**: arXiv and the paper databases were unreachable from the machine
this was written on. Entries marked **verify** make or break a claim in the
research direction and must be checked in the full text before any
implementation is committed to.

## 1. Inserting objects into captured radiance fields

| Work | How the inserted object is lit | Object's effect on the captured scene | Ground truth |
|---|---|---|---|
| [LightHarmony3D](https://arxiv.org/abs/2603.29209) (2026) | one generated 360° HDR environment map per insertion point | shadow ratio map from a PBR render of a proxy mesh, multiplied onto the 3DGS render | **LH3D-Bench**: synthetic scenes path traced with and without the object, 3DGS trained from Blender renders via a Blender-to-COLMAP export; PSNR / SSIM / LPIPS. Version 2 (4 December 2026, benchmark renamed LightBench), read: the generated map is **calibrated against the photographed shading** near the insertion point, with one unknown albedo scale per material group, and lamps outside all photos are searched for. Its key observation, "the captured scene itself constrains the missing light", is where paper 2 starts; it returns one estimate, no range, and plans no photos |
| [DOT3D](https://arxiv.org/abs/2606.22481), Violante, Kopanas, Franke, Philip, Drettakis (EGSR 2026) | diffusion model harmonizes each rendered view, then distilled into the 3DGS object | via the diffusion model | 30 synthetic Blender scenes (Cycles, 128 spp, LDR sRGB) |
| [D3DR](https://arxiv.org/abs/2503.06740) (2025) | object Gaussians optimized with a diffusion (score distillation) objective | via the diffusion model | relighting PSNR / SSIM |
| [GaSLight](https://arxiv.org/abs/2504.10809) (ICCV 2025) | HDR Gaussians imported into Blender Cycles; Gaussians above intensity 1 become emitters, the rest diffuse surfaces | cast shadows through Cycles | authors: "precludes ... interreflections or scattering" |
| [Ye et al.](https://arxiv.org/abs/2310.05837) (TVCG 2024), NeRF | NeRF as near-field light plus an estimated distant environment | soft shadows from a precomputed spherical SDF | physical 3D-printed objects in real photos |
| [3DGRT / 3DGRUT](https://github.com/nv-tlabs/3dgrut) (SIGGRAPH Asia 2024, CVPR 2025) | secondary rays from mesh into the particles (BSDF sampling only) | hard shadows, described elsewhere as dimming the Gaussians, a heuristic | none for insertion |
| [Omniverse RTX particle fields](https://docs.omniverse.nvidia.com/materials-and-rendering/latest/particle-fields.html) | scene lights (dome, manual); docs do not say splats light meshes | splats can receive mesh shadows; proxy-mesh matte for NuRec volumes | none |
| [Arnold 7.5.2](https://www.cgchannel.com/2026/06/autodesk-releases-arnold-7-5-2-with-support-for-gaussian-splatting/) (June 2026) | splat shader has emission (captured color) and diffuse (relit) lobes | path-traced relighting of the splats | none |
| [TRON](https://arxiv.org/abs/2606.11314), [ComGS](https://arxiv.org/abs/2510.07729) (2025-26) | ray tracer as guidance for a neural renderer; surface octahedral probes | harmonized insertion; probe-based shadows | per paper |

**Consequence.** A path-traced paired benchmark for mesh insertion into 3DGS
exists (LH3D-Bench). A new benchmark on its own is not a contribution.
What none of the summaries mention: spatially varying near-field lighting
from the capture itself, interreflection between object and capture (object
color on the captured floor), HDR error metrics, or attribution of error to
its source.

## 2. Inverse rendering and path tracing inside Gaussian scenes

| Work | What it recovers | Light transport | Relevance |
|---|---|---|---|
| [PTIR-GS](https://arxiv.org/abs/2606.09606) (2026, [code](https://github.com/junkzhu/PTIR-GS)) | materials + spherical-Gaussian environment | forward and backward pass through one ray tracer, global illumination; Gaussians coexisting with meshes, environment and analytic lights | Read: MIS between BRDF and environment light; captured radiance is never light-sampled |
| [EAG-PT](https://arxiv.org/abs/2601.23065) (SIGGRAPH 2026) | emitters separated by 2D emission masks; emitter radiance and diffuse reflectance | 2D Gaussians as transport proxy; single bounce for reconstruction, multi-bounce path tracing after edits, no mesh conversion | Read: it does **not** light-sample. "Our current implementation only uses cosine-weighted sampling for secondary rays", and light sampling "should substantially reduce variance when emitters are tiny". Drops the captured radiance of everything but emitters |
| [AEGIR](https://arxiv.org/abs/2606.28635) (2026) | local area emitters inside a Gaussian scene | MIS with area emitters | better insertion lighting from explicit emitters |
| [Gaussian surfels radiosity](https://arxiv.org/abs/2509.18497), Jiang et al. (TOG 2025) | relightable 2D surfels | finite-element radiosity between surfels with a hybrid solver; NEE over surfel kernels with weighted reservoir sampling, lightcuts-inspired; its light sources are point lights | closest many-light-over-Gaussians prior work; surfaces, no volumetric transmittance |
| [R3DG](https://arxiv.org/abs/2311.16043) (2023), [IRGS](https://openaccess.thecvf.com/content/CVPR2025/papers/Gu_IRGS_Inter-Reflective_Gaussian_Splatting_with_2D_Gaussian_Ray_Tracing_CVPR_2025_paper.pdf) (CVPR 2025), [GI-GS](https://arxiv.org/abs/2410.02619) | BRDF per Gaussian, environment light | ray-traced visibility, inter-reflection | composition with shadows; global inverse rendering by optimization |

**Consequence.** Full inverse rendering of Gaussian scenes is crowded. A
local, forward Monte Carlo reflectance estimate restricted to the region an
insertion changes (no optimization) is not described in these summaries, but
it is the same idea as Debevec's local-scene reflectance estimation (1998),
moved into a radiance field. Claim it as an enabling component, not a
headline.

## 3. Gaussians as volumetric primitives in a path tracer

- [Don't Splat your Gaussians](https://arxiv.org/abs/2405.15425), Condor et
  al. (TOG 2025): kernel primitives with emission, cross-section and phase
  function in a volumetric path tracer; closed-form transmittance and
  free-flight sampling. Read: next event estimation through primitives toward
  other lights; emissive primitives are not sampled as lights.
- [EVER](https://arxiv.org/abs/2410.01804) (ICCV 2025),
  [stochastic ray tracing of transparent Gaussians](https://arxiv.org/abs/2504.06598)
  (EGSR 2025), [stochastic ray tracing for 3DGS reconstruction](https://arxiv.org/abs/2603.23637)
  (2026), [GRay](https://arxiv.org/abs/2606.30869) (2026): exact or stochastic
  volumetric rendering of Gaussians; speed and fidelity, not light sampling.
- [Celarek et al.](https://onlinelibrary.wiley.com/doi/10.1111/cgf.70032) (CGF 2025),
  [Volumetrically consistent 3DGS](https://chinmay0301.github.io/vol3dgs/)
  (CVPR 2025): error of the alpha-blending approximation, needed to state
  which radiance model the estimator is unbiased for.

## 4. Gaussians as a light-transport representation (not as emitters)

- [Real-time global illumination for dynamic 3D Gaussian scenes](https://arxiv.org/abs/2503.17897), Hu, Gai, Wang and Li (2025, accepted by IEEE TVCG): explicit
  lights in a light grid, one of them picked per pixel by its contribution, and screen-space probes for indirect light. The captured radiance is not a light there.
- [GSCache](https://arxiv.org/abs/2507.19718) (2025): Gaussians as a path-space radiance cache.
- [LightFuse](https://arxiv.org/abs/2608.29269) (August 2026) and [GHPT](https://nwu-vislab.github.io/GHPT) (CVPR 2026) path trace reconstructed scenes to recover materials and relight them, under environment maps. LightFuse takes one light sample of the environment per vertex, with MIS. No Gaussians as lights, no inserted objects (looked up on 29 December 2026; of GHPT only the project page).
- [Gaussian Light Transport](https://arxiv.org/abs/2609.11430), Attimont,
  Subr, Soler (SIGGRAPH Asia 2026): global illumination as a 13D Gaussian
  mixture fitted to the rendering-equation residual. A cache for synthetic
  scenes, not captured radiance used as a light.

## 5. Sampling many lights and emissive volumes

- Conty Estevez & Kulla, [light tree with adaptive splitting](https://dl.acm.org/doi/abs/10.1145/3233305) (HPG 2018).
- Tokuyoshi et al., [hierarchical light sampling with accurate spherical Gaussian lighting](https://dl.acm.org/doi/10.1145/3680528.3687647)
  (SIGGRAPH Asia 2024): spherical-Gaussian node importance. The nearest tool
  for bounding view-dependent emission per node.
- Simon, Hanika, Zirr, Dachsbacher, [line integration for heterogeneous emissive volumes](https://cg.ivd.kit.edu/fnee.php)
  (EGSR 2017), forward NEE.
- Villemin & Hery, [MIS for emissive effects](https://graphics.pixar.com/library/MISEmissive/paper.pdf) (2013),
  published as [Practical Illumination from Flames](https://jcgt.org/published/0002/02/10/paper.pdf).
- Huang, Kutz, Li, Chiang, [emission and scattering importance sampling for heterogeneous volumes](https://www.yiningkarlli.com/projects/emissionscattervolumes/emissionscattervolumes.pdf)
  (SIGGRAPH 2021 Talks): the density of a light sample is integrated along its ray, through a coarse
  grid of the emission.

  Read in full. **Simon et al. have one MIS weight per ray** (`--field-mis ray`): forward next event
  estimation discards the sampled point, keeps its direction, collects the emission along the ray and
  weighs it with the integral of the point density times t^2 along the ray (their Eq. 15), marched
  through a low-resolution grid. Villemin and Hery weigh single points. Ours is the same estimator for
  Gaussians: closed-form density, and only the covered Gaussians count as the light.
- Lin, Wyman, Yuksel, [volumetric ReSTIR](https://graphics.cs.utah.edu/research/projects/volumetric-restir/volumetric_restir.pdf) (2021).
- Karlík et al., MIS compensation (SIGGRAPH Asia 2019): reshape a light
  pdf for the case where it is combined with BSDF sampling.

- Vévoda, Kondapaneni, Křivánek, [Bayesian online regression for adaptive direct illumination sampling](https://cgg.mff.cuni.cz/~jaroslav/papers/2018-bayesianlighting)
  (SIGGRAPH 2018): learns while rendering which light clusters matter in which region.

No work found builds a light hierarchy over volumetric, view-dependent
(spherical-harmonic) emitters.

### Guiding by the place that light comes from (29 December 2026)

Found after the third step of paper 1 was built, and closer to it than anything else. **The mixture in space, the density of its directions and weights by the cosine are known.**
New in paper 1 is that such a mixture takes the place of the lights in a capture where everything emits, fitted in advance and only to the light that MIS compensation leaves to light samples.

- Lelyakin, Schüßler, Dachsbacher, [Sampling of anisotropic spatial Gaussians for path guiding](https://doi.org/10.2312/egp.20251017) (Eurographics 2025, poster). Read in full.
  A 3D Gaussian mixture for the next path vertex, a direction by drawing a point from it, its density in closed form (their Eq. 2 is our appendix), components reweighted by the cosine toward their means.
  Fitted while rendering, in ordinary scenes. Cited in paper 1 and in the poster.
- Huang, Tanaka, Komura, Kitamura, [Online photon guiding with 3D Gaussians for caustics rendering](https://arxiv.org/abs/2403.03641) (2024): the same density for isotropic Gaussians, one mixture per light
  source for the directions in which it emits photons.
- Lu, Chang, Hedstrom, Li, [Real-time path guiding using bounding voxel sampling](https://doi.org/10.1145/3658203) (SIGGRAPH 2024). Read in part. Voxels store the light that leaves their surfaces, for all shading points together; a voxel is
  chosen per point like one of many lights, clustered and with visibility, then a direction in the solid angle of the box around its geometry.
- Schüßler, Hanika, Jung, Dachsbacher, [Path guiding with vertex triplet distributions](https://doi.org/10.1111/cgf.14582) (EGSR 2022): 9D Gaussian mixtures over three path vertices, sampled as a 3D distribution of the next one.
- Dittebrandt et al., [Markov chain mixture models for real-time direct illumination](https://doi.org/10.1111/cgf.14881) (EGSR 2023): mixtures of directions per pixel for direct light, without a list of lights. Abstract only.

## 6. Light probes obtained by inserting a known object

- Debevec, *Rendering synthetic objects into real scenes* (SIGGRAPH 1998):
  light probe, local-scene reflectance estimate, differential rendering.
  The template for contributions C2 and C3.
- [DiffusionLight](https://openaccess.thecvf.com/content/CVPR2024/html/Phongthawee_DiffusionLight_Light_Probes_for_Free_by_Painting_a_Chrome_Ball_CVPR_2024_paper.html)
  (CVPR 2024) and follow-ups: a diffusion model paints a chrome ball into a
  single image to estimate lighting. Hallucinated, single view.

## Checked in the full texts (26 December 2026)

Every sentence in the two papers about the works above was compared with their full texts.

1. PTIR-GS and EAG-PT: captured radiance is not light-sampled. EAG-PT names light sampling as future work.
2. Condor et al. 2025: emissive primitives are not light-sampled.
3. Simon et al. 2017 had the estimator behind one MIS weight per ray, for voxels.
4. GaSLight: Gaussians with intensity above 1 become emitters in Blender's Cycles, the rest diffuse surfaces.
5. LightHarmony3D (version 2) and AIR read the walls as paper 2 does, and return one estimate each.

Forward citations on Semantic Scholar, by title: none of the 21 papers citing MIS compensation and of the 22 citing Simon
et al. is about Gaussians or radiance fields, and none of the 538 citing Inverse Global Illumination is about bounding or
planning light.

Bibliography (27 December 2026): title, authors, venue, volume and pages of every reference of both papers were compared with
arXiv, Crossref, DataCite and the publishers' pages. EAG-PT and FisherRF were published under other titles than their first
preprints; both papers now use the published ones.

Still to do, right before submission: the same search again, the SIGGRAPH Asia 2026 program and arXiv cs.GR. The closest
works are a few weeks old, so more will come.
