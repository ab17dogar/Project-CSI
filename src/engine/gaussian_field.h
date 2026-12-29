#ifndef GAUSSIAN_FIELD_H
#define GAUSSIAN_FIELD_H

#include <cstdint>
#include <functional>
#include <memory>
#include <string>
#include <vector>

#include "aabb.h"
#include "light.h"
#include "sampling.h"
#include "util/ray.h"
#include "util/vec3.h"

/**
 * @brief A 3D Gaussian Splatting capture as an emitting, absorbing medium.
 *
 * Radiance model: the particle model of 3DGRT (Moenne-Loccoz et al. 2024).
 * Gaussian i meets a ray at its point of maximum response, t_i, with opacity
 * alpha_i = o_i exp(-d_i^2 / 2), d_i the Mahalanobis distance of the ray to
 * the mean there, and view-dependent radiance c_i(direction) from spherical
 * harmonics. Along a segment the field contributes
 *
 *     L = sum_i T_i alpha_i c_i,   T_i = prod_{j: t_j < t_i} (1 - alpha_j)
 *
 * and lets through T = prod_i (1 - alpha_i) of the light behind it. This is
 * what a trained 3DGS scene shows when ray traced; it is evaluated exactly
 * (no early termination), so estimators built on it are unbiased for this
 * model. The field emits and absorbs; it does not scatter.
 *
 * Conventions follow the reference implementation: opacity is stored as a
 * logit, scales as logs, rotation as a quaternion (w, x, y, z); radiance is
 * SH + 0.5, clamped at 0; opacities are clamped to 0.99 and Gaussians whose
 * response cannot reach 1/255 are dropped.
 */
class gaussian_field {
public:
  struct gaussian {
    float mean[3];
    float whiten[9]; // row-major M = S^-1 R^T: local = M (x - mean)
    float opacity;   // activated, <= 0.99
    float sh[48];    // [coefficient][channel], coefficients 0..15
  };

  static constexpr double kMaxOpacity = 0.99;
  static constexpr double kMinAlpha = 1.0 / 255.0;

  // Reads a binary little-endian 3DGS .ply. Returns false and sets *error on
  // failure.
  bool load_ply(const std::string &path, std::string *error = nullptr);

  // Adds one Gaussian from activated parameters (scales, unit or non-unit
  // quaternion w, x, y, z, opacity in [0, 1]). sh holds (degree + 1)^2 RGB
  // triples, coefficient-major. Returns false if it can never contribute.
  bool add(const vec3 &mean, const vec3 &scale, const double quat[4],
           double opacity, const float *sh, int degree);

  // Places the field in the scene: x_world = position + scale * R x_local,
  // R = Rx Ry Rz (degrees), the composition meshes use.
  void set_transform(const vec3 &position, double scale,
                     const vec3 &rotation_degrees);

  /**
   * What the stored colours mean. 3DGS trained on ordinary photographs
   * learns display values, so SH + 0.5 is sRGB-encoded; as light it must be
   * linear. srgb decodes each Gaussian's colour (values above 1, where a
   * photo clips, continue the curve). Trainers composite encoded colours,
   * we composite decoded ones: the two agree where one surface dominates a
   * ray and differ where Gaussians of different brightness blend. Captures
   * trained on linear HDR images need no decoding (the default). gain
   * scales the radiance, e.g. to undo an exposure. Call before build().
   */
  enum class transfer { linear, srgb };
  void set_radiance_transfer(transfer t, double gain) {
    transfer_ = t;
    gain_ = gain;
  }

  // Builds the acceleration structure and the light selection; call after
  // the last add / load.
  void build();

  /**
   * What light sampling covers. In a capture every surface emits its
   * captured radiance, so selection by power spends most shadow rays on dim
   * walls that BSDF rays find anyway.
   *
   *   compensation (kappa)  MIS compensation (Karlik et al. 2019) for a
   *     field: Gaussian i is selected as if its radiance L_i were
   *     max(0, L_i - kappa * Lbar), Lbar the field's mean radiance weighted
   *     by projected area. 0 disables it.
   *   threshold  only Gaussians with L_i >= threshold are light-sampled
   *     (explicit emitters, as methods that segment lamps do).
   *
   * A Gaussian that is never selected keeps MIS weight 1 on BSDF rays, so
   * any setting is unbiased; only the variance changes.
   */
  void set_light_coverage(double compensation, double threshold);
  // Multiplies each Gaussian's selection weight (empty: all 1). For lights
  // whose stored radiance understates them, such as clipped lamps. Steers
  // sampling only.
  void set_selection_boost(std::vector<float> boost);
  double mean_radiance() const { return mean_radiance_; }
  size_t sampled_gaussians() const { return light_order_.size(); }

  // How the light hierarchy is built: the acceleration structure's kind of
  // split (median of the centroids), or binned, minimizing the light-tree
  // cost sum of power times bounding area (Conty Estevez & Kulla 2018).
  enum class tree_build { median, cost };
  void set_tree_build(tree_build b);

  /**
   * How rays evaluate the field's emission and transmittance after the
   * first bounce (the integrator keeps camera rays exact).
   *   exact       every Gaussian on the ray: sorted, each MIS-weighted
   *   single      exact transmittance and compositing weights, but one
   *               Gaussian, drawn in proportion to its contribution, stands
   *               for the sum: one MIS weight per ray
   *   stochastic  stochastic transparency: each Gaussian the traversal meets
   *               stops the ray with probability alpha, the nearest one
   *               wins. No sort, no list, and traversal is cut short; the
   *               MIS weight applies to the one Gaussian that was hit
   *   hybrid      stochastic bounce rays, exact shadow rays (a 0 / 1
   *               visibility is noisy where lights overlap)
   * All have the same expected value.
   */
  enum class evaluation { exact, single, stochastic, hybrid };
  static bool parse_evaluation(const std::string &name, evaluation &out);
  void set_evaluation(evaluation e) { evaluation_ = e; }
  evaluation evaluation_mode() const { return evaluation_; }

  /**
   * MIS weights for the field's emission on a BSDF-sampled ray. Light
   * sampling treats every Gaussian as its own light (sample_emission), so
   * each Gaussian i along the ray is weighted against the BSDF density with
   * its own light density P_field * P_i * p_i(direction).
   */
  struct mis_context {
    point3 origin;           // the shading point the ray was sampled from
    double bsdf_pdf = 0.0;   // solid-angle density of the ray's direction
    double light_pmf = 0.0;  // probability of picking the field as the light
    bool nee_only = false;   // light sampling only: weight 0 where it covers
    vec3 normal{0, 0, 0};    // receiver normal used by light sampling (or zero)
    bool near_lights = false; // light sampling also draws from Gaussians nearer than t_min
  };

  /**
   * What one MIS weight stands for.
   *   gaussian  every Gaussian is its own light: a light sample brings back
   *             the light of the Gaussian it was drawn from, and on a BSDF
   *             ray each Gaussian i is weighted with its own P_i p_i(w).
   *             Fails where many Gaussians overlap, as in trained captures:
   *             with a small share of the light samples each of them looks
   *             badly covered, and BSDF rays keep nearly all of the weight,
   *             though the light samples cover the lamp as a whole.
   *   ray       the Gaussians that light sampling covers are one light: a
   *             light sample is a direction with the density of all Gaussians
   *             that could have produced it, sum_i P_i p_i(w), and brings back
   *             what they all emit along it. On a BSDF ray their light gets
   *             one weight with the same density. The others keep weight 1.
   * Both are unbiased.
   */
  enum class mis_unit { gaussian, ray };
  void set_mis_unit(mis_unit m) { mis_unit_ = m; }
  mis_unit mis_unit_mode() const { return mis_unit_; }
  // sum_i P_i p_i(w): the density of a light sample's direction w from x
  // (receiver normal n, or zero), over the Gaussians light sampling covers.
  // reach: distances to the nearest and the farthest of them. glow: the
  // luminance that they send to x along w if nothing else is in front of them,
  // each with its view-independent colour (what resampling picks by).
  double direction_pdf(const point3 &x, const vec3 &w, const vec3 &n = vec3(0, 0, 0),
                       double *reach = nullptr, double *glow = nullptr) const;
  // What the Gaussians that light sampling covers emit along the ray of such a
  // light sample, through everything in front of them: exact, or one stochastic
  // hit if bounce rays and shadow rays are stochastic.
  void trace_light_sample(const ray &r, double t_min, double t_max, color &radiance) const;

  // Baselines: Gaussians dimmer than this emit nothing toward other
  // surfaces (bounce rays); they still block. 0 keeps every Gaussian.
  void set_bounce_emission_threshold(double t) { bounce_threshold_ = t; }

  // Emission and transmittance along r for t in (t_min, t_max). With mis,
  // each Gaussian's emission is MIS-weighted (transmittance is not).
  void trace(const ray &r, double t_min, double t_max, color &radiance,
             double &transmittance, const mis_context *mis = nullptr) const;
  // trace() in the evaluation mode set for bounce rays. If a Gaussian stopped
  // the ray, transmittance is 0.
  void trace_bounce(const ray &r, double t_min, double t_max, color &radiance,
                    double &transmittance, const mis_context *mis) const;
  // Visibility of a light sample in the same mode: exact transmittance, or
  // 0 / 1 with that mean.
  double visibility(const ray &r, double t_min, double t_max, int exclude) const;
  // Draws the Gaussian a ray stops at, with probability T_i alpha_i, or -1
  // if it passes through. t is in units of r's direction.
  int sample_hit(const ray &r, double t_min, double t_max, double &t, int exclude = -1) const;
  // World-space normal of a Gaussian (its shortest axis) and that axis'
  // standard deviation.
  vec3 surface_normal(int i, double *thickness = nullptr) const;
  // From now on that normal is the shortest axis of all Gaussians within
  // `radius` (world space) of it taken together. One by one, the Gaussians of
  // a trained surface face in nearly any direction.
  void smooth_normals(double radius);
  // A Gaussian's mean in world space, its radiance (view-independent part)
  // and its mean projected area: what a virtual point light needs.
  void as_point_light(int i, point3 &p, color &radiance, double &area) const;
  // The Gaussians a ray segment meets, near to far, with their compositing
  // weights T_i alpha_i. Returns the segment's opacity, 1 - T.
  struct term {
    int index;
    double weight;
    double t; // maximum response along r, in units of its direction
  };
  double compose(const ray &r, double t_min, double t_max, std::vector<term> &out) const;
  // Radiance of Gaussian i toward world direction d (decoded, with gain).
  color radiance_toward(int i, const vec3 &d) const;
  // Transmittance, optionally leaving out one Gaussian (the one a light
  // sample was drawn from: it emits the light, it does not block it).
  double transmittance(const ray &r, double t_min, double t_max,
                       int exclude = -1) const;

  /**
   * Light sampling: picks Gaussian i in proportion to its emitted power,
   * draws a point from its 3D distribution and connects x to it. The
   * direction density is the closed-form line integral
   * p_i(w) = integral over t > 0 of N(x + t w; mu_i, Sigma_i) t^2 dt.
   * Fills out.wi, dist (to the Gaussian's maximum response along wi), p,
   * li = alpha_i c_i (the term's radiance without the transmittance in
   * front of it), pdf = P_i p_i(wi) and field_index. False if the sampled
   * direction meets the Gaussian behind x or below the 1/255 cut-off.
   * With mis_unit::ray the sample is only the direction and whole_ray is
   * true: li is not set, and its density is direction_pdf(x, wi, n), which is
   * left to the caller, as many samples turn out not to count.
   */
  // n: the receiver's normal, for the light hierarchy's horizon bound (zero
  // if the receiver transmits or has none).
  bool sample_emission(const point3 &x, const vec3 &n, double u_select, const double u[4],
                       light_sample &out) const;
  // P_i p_i(w) for a unit world direction w from x.
  double emission_pdf(int i, const point3 &x, const vec3 &w,
                      const vec3 &n = vec3(0, 0, 0)) const;

  /**
   * How light sampling picks a Gaussian.
   *   power          in proportion to emitted power, the same everywhere
   *   arrival        in proportion to the light that arrives from it at the
   *                  objects to be lit (set_targets): its projected area and
   *                  radiance toward them over squared distance, through the
   *                  Gaussians in front of it, all measured by rays from there.
   *                  The mean that compensation subtracts is that of the light
   *                  arriving there. The same everywhere too, so as cheap as
   *                  power, which counts every layer of a lamp though most of
   *                  them are hidden: 99% of the power in a real capture
   *   mixture        draws directions, not Gaussians: from a mixture of a few
   *                  hundred Gaussians in space, fitted to the points that the
   *                  light comes from which arrives at the objects (set_targets),
   *                  less its mean. A light sample is a direction with the
   *                  density of the mixture and brings back the light of all
   *                  covered Gaussians along it (one weight per ray). Where the
   *                  Gaussians of a lamp pile up, it shines evenly out to about
   *                  three of their standard deviations, where samples drawn
   *                  from them hardly ever go, and the sum of their densities
   *                  has hundreds of terms. The mixture has neither problem,
   *                  and it is so small that all of its Gaussians are weighed
   *                  anew at every point to be lit (set_mixture_weighing)
   *   map            a baseline that draws directions, not Gaussians: every
   *                  object has a map of the radiance that arrives there, less
   *                  the mean (set_guides), as if it came from infinity. A
   *                  light sample is a direction with the density of the map
   *                  and brings back all light along it. What path guiding
   *                  learns, measured beforehand
   *   tree_distance  light hierarchy on the acceleration structure: each
   *                  node weighted by power over squared distance (clamped
   *                  by its size) from the shading point
   *   tree_emitter   + the emitters' orientation and view-dependent colour:
   *                  each Gaussian by its exact projected area and SH
   *                  radiance toward the shading point; each node by a
   *                  Cauchy-Schwarz bound on its Gaussians' projected areas
   *                  and its power-weighted SH, evaluated toward the point
   *   tree           + the receiver: a conservative cosine bound from each
   *                  node's bounding sphere; nothing below the horizon of a
   *                  surface that does not transmit
   * Any choice is unbiased: MIS weights use the same probabilities, and a
   * Gaussian that is never picked keeps full weight on BSDF rays.
   */
  enum class selection { power, arrival, mixture, map, tree_distance, tree_emitter, tree };
  static bool parse_selection(const std::string &name, selection &out);
  void set_selection(selection s);
  // Points in or on the objects to be lit, in world space, for
  // selection::arrival and selection::mixture; without any they are the same
  // as power. Call last: it traces so many rays from them.
  void set_targets(std::vector<point3> targets, size_t rays = 1 << 16);
  // About how many Gaussians the mixture of selection::mixture gets.
  void set_mixture_size(size_t n);
  size_t mixture_size() const { return mixture_ ? mixture_->size() : 0; }
  // How each of them is weighed anew at every point to be lit: not at all, so
  // that it has the same share of the light samples everywhere, by the cosine
  // at the receiver, or also by its distance from there (the default).
  enum class weighing { none, cosine, both };
  void set_mixture_weighing(weighing w);
  // Writes it as a table: share of the light samples, mean and covariance of each Gaussian in world space.
  bool write_mixture(const std::string &path) const;
  // The maps of selection::map, each for the part of an object that is in its
  // box; a point in none uses the nearest. A map is measured by rays, per_texel
  // of them through each texel, from the points given on that surface, away from
  // it; blocked: whether an object stands in the way of a ray. Call last too; it
  // makes one weight per ray the unit of MIS.
  struct guide {
    aabb box;
    std::vector<point3> points;
    std::vector<vec3> normals;
  };
  void set_guides(const std::vector<guide> &guides, size_t rays, int per_texel, const std::function<bool(const ray &)> &blocked);
  // Light samples at the targets, whatever the selection.
  //   hidden   share of the light they were sent for that others hide, 1 - T_i
  //   per_ray  Gaussians covered by light sampling that the ray of one meets
  //   thin     share of the light from bright directions (ten times the mean
  //            radiance at the targets, or more) that comes from those where
  //            light samples are rarer than BSDF samples of a matte surface
  //            that faces them: a density below 1 / pi
  //   terms    Gaussians whose densities are added up for one: as per_ray, or those of the mixture
  struct light_report {
    double hidden, per_ray, thin, terms;
  };
  light_report look_at_lights(size_t rays) const;
  selection selection_mode() const { return selection_; }
  // Whether light samples are directions of their own, not those of points drawn from the lights.
  bool own_directions() const { return selection_ == selection::map || mixture_; }
  // Picks a Gaussian for light sampling at world point x (receiver normal
  // n, or zero); pmf = P_i(x, n). Returns -1 if nothing emits.
  int select_gaussian(const point3 &x, double u, double &pmf,
                      const vec3 &n = vec3(0, 0, 0)) const;
  // P_i(x, n) of that choice.
  double select_pmf(int i, const point3 &x, const vec3 &n = vec3(0, 0, 0)) const;
  // Luminance of the total emitted power (light::power units).
  double power() const { return total_power_; }

  // Radiance of one Gaussian toward a direction in the field's frame:
  // SH + 0.5, clamped at 0.
  static color eval_sh(int degree, const float *sh, const vec3 &dir);
  // The 16 real SH basis functions (3DGS conventions) at a unit direction.
  static void sh_basis(const vec3 &dir, double Y[16]);

  size_t size() const { return g_.size(); }
  int sh_degree() const { return degree_; }
  const std::vector<gaussian> &gaussians() const { return g_; }
  // Bounds in world space (valid after build()).
  aabb world_bounds() const;

private:
  struct hit {
    double t;
    double alpha;
    int index;
  };
  struct node {
    float lo[3], hi[3];
    int first; // child index for inner nodes, first primitive for leaves
    int count; // 0 for inner nodes
  };

  // What a ray needs of a Gaussian to find it, in one cache line. Kept in the
  // order of a tree's leaves.
  struct alignas(64) slim {
    float mean[3];
    float whiten[9];
    float opacity;
    float cut; // squared distance beyond which alpha < 1/255 (rounded up)
    int index;
  };
  std::vector<slim> slim_copies(const std::vector<int> &order) const;

  void to_local(const ray &r, point3 &o, vec3 &d) const;
  point3 point_to_local(const point3 &x) const;
  vec3 normal_to_local(const vec3 &n) const;
  // Selection in the field's frame (tree importances use local distances).
  // memo: reuse branch probabilities computed since the last memo_begin()
  // (same x and n), as MIS does for every Gaussian along one ray.
  int select_local(const point3 &x, const vec3 &n, double u, double &pmf) const;
  double select_pmf_local(int i, const point3 &x, const vec3 &n, bool memo = false) const;
  void memo_begin() const;
  double node_importance(int node, const point3 &x, const vec3 &n) const;
  double leaf_weight(int g, const point3 &x, const vec3 &n) const;
  // p_i for a local origin and unit local direction.
  double direction_pdf_local(const gaussian &g, const point3 &o, const vec3 &w) const;
  // Every Gaussian whose maximum response along the local ray lies in
  // (t_min, t_max) with alpha >= kMinAlpha, in no particular order.
  void collect(const point3 &o, const vec3 &d, double t_min, double t_max,
               std::vector<hit> &out) const;
  // The same for any tree over Gaussians: found(t, alpha, |M d|^2, index).
  template <class F>
  void visit(const std::vector<node> &nodes, const std::vector<slim> &leaves, const point3 &o,
             const vec3 &d, double t_min, double t_max, F &&found) const;
  // Builds a tree over `order` into `nodes`. weight: per-Gaussian cost weight
  // of the binned build (null: every Gaussian counts 1).
  static int build_node(std::vector<node> &nodes, std::vector<int> &order,
                        const std::vector<float> &lo, const std::vector<float> &hi,
                        const std::vector<double> *weight, bool median, int first, int count,
                        int depth);
  void build_lights();
  void build_light_tables(); // for the lights and probabilities of selection::power
  // Rays from the targets: the mean radiance they see over all directions, and
  // if light is given what arrives from each of the lights, T_i alpha_i L_i
  // over the sphere of directions (less the mean, up to a constant factor).
  // thin: as in light_report, for directions brighter than what it holds.
  double look_from_targets(size_t rays, uint64_t round, std::vector<double> *light, double *thin = nullptr) const;
  bool same_everywhere() const {
    return selection_ == selection::power || selection_ == selection::arrival || selection_ == selection::mixture;
  }
  bool one_weight_per_ray() const { return mis_unit_ == mis_unit::ray || own_directions(); }
  // Light that arrives at the targets, less the mean, and a point it comes from (local frame), from so many rays.
  struct arrival_point {
    double light;
    double at[3];
  };
  std::vector<arrival_point> look_for_light(size_t rays, uint64_t round) const;
  // Splits the points into groups with the same light each, about as many as the mixture is to have Gaussians, and
  // puts a Gaussian in the place of each.
  void fit_mixture(std::vector<arrival_point> points);
  void add_white(const double mean[3], const double covariance[6]); // xx xy xz yy yz zz
  // The weights of a mixture's Gaussians at a point (local frame): how much of the light of each arrives there, by its
  // distance and the cosine at a receiver with normal n (or zero), both softened by its size. before: the sums of all
  // blocks before each block. Kept until the next point: the light sample at a point and the BSDF ray from there need
  // the same.
  struct weights {
    uint64_t id = 0;
    double at[6] = {0, 0, 0, 0, 0, 0};
    std::vector<float> weight;
    std::vector<double> before;
  };
  static constexpr size_t kBlock = 16;
  const weights &weigh(const point3 &x, const vec3 &n) const;
  // The guide of a point, and its density for the direction w (selection::map).
  const sampling::distribution1d *guide_of(const point3 &x) const;
  double guide_pdf(const point3 &x, const vec3 &w) const;
  double to_radiance(double stored) const; // one channel, >= 0
  color to_radiance(const color &stored) const {
    return color(to_radiance(stored.x()), to_radiance(stored.y()), to_radiance(stored.z()));
  }
  // Radiance of Gaussian g toward local direction d.
  color radiance_of(const gaussian &g, const vec3 &d) const {
    const color stored = eval_sh(degree_, g.sh, d);
    return transfer_ == transfer::linear && gain_ == 1.0 ? stored : to_radiance(stored);
  }
  double nee_radiance(double lum) const;
  bool covered(int i) const { return selection_ == selection::map || g_power_[static_cast<size_t>(i)] > 0.0; }
  // The weight of the covered Gaussians' light on a BSDF ray (mis_unit::ray),
  // direction_pdf given.
  static double ray_weight(const mis_context &mis, double direction_pdf);

  std::vector<gaussian> g_;
  std::vector<float> box_lo_, box_hi_; // per Gaussian, local frame
  std::vector<node> nodes_;
  std::vector<int> order_;
  std::vector<slim> leaves_; // in the order of order_
  int degree_ = 0;
  evaluation evaluation_ = evaluation::exact;
  mis_unit mis_unit_ = mis_unit::gaussian;
  transfer transfer_ = transfer::linear;
  double gain_ = 1.0;
  double bounce_threshold_ = 0.0;
  std::vector<float> normals_; // smooth_normals(): 3 per Gaussian, local frame

  // Light selection, built with the acceleration structure.
  // The hierarchy holds only the Gaussians light sampling covers.
  sampling::distribution1d select_;
  std::vector<node> light_nodes_;
  std::vector<int> light_order_;
  std::vector<slim> light_leaves_; // in the order of light_order_
  tree_build tree_build_ = tree_build::median;
  double compensation_ = 0.0, threshold_ = 0.0, mean_radiance_ = 0.0;
  std::vector<float> g_keep_; // max(0, L - kappa Lbar) / L, 0 below the threshold
  std::vector<float> boost_;
  double total_power_ = 0.0, power_sum_ = 0.0; // in world and in local units
  double light_mean_ = 0.0; // the mean radiance to subtract if not the field's own
  selection selection_ = selection::power;
  std::vector<point3> targets_;
  size_t target_rays_ = 1 << 16;
  std::vector<aabb> guide_boxes_;
  std::vector<sampling::distribution1d> guides_; // guide_side_^2 texels of the equal-area octahedral map each
  int guide_side_ = 0;
  std::shared_ptr<gaussian_field> mixture_; // selection::mixture: white Gaussians, picked with their share of the light
  size_t mixture_size_ = 512;
  weighing mixture_weighing_ = weighing::both;
  // For weigh(), of each Gaussian of a mixture: its mean, the trace of its covariance (spread), how far it reaches below a
  // horizon through its mean (margin), and its light at the targets over what a source of strength 1 would send there
  // (strength; just its light if the distance does not count). In arrays of their own, filled up to whole blocks. id: 0 if
  // they are not weighed.
  struct {
    uint64_t id = 0;
    bool distance = true;
    std::vector<float> x, y, z, spread, margin, strength;
  } scales_;
  std::vector<double> g_power_;    // per Gaussian, local units
  std::vector<double> node_power_; // per node: sum over its Gaussians
  std::vector<int> parent_;        // per node (-1 for the root)
  std::vector<int> leaf_of_;       // per Gaussian: its leaf node
  // Stage 2c bounds. Per Gaussian: luminance of the view-independent
  // colour and |det M| = 1 / (s1 s2 s3). Per node, with w_i = o_i L_i:
  // W = sum w_i, Q = sum w_i (2 pi / |det M_i|)^2 M_i^T M_i (6 entries; the
  // projected area of Gaussian i toward w is sqrt(w^T Q_i w)), and the
  // luminance SH coefficients summed with weights o_i * mean projected area.
  std::vector<float> g_lum_dc_;
  std::vector<double> g_det_;
  std::vector<float> g_lum_sh_; // luminance of each SH coefficient, (degree + 1)^2 per Gaussian
  std::vector<float> node_w_, node_q_, node_sh_, node_shw_;

  // World -> local: x_local = rot_ (x - position_) / scale_.
  double rot_[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1}; // R^T, row-major
  vec3 position_{0, 0, 0};
  double scale_ = 1.0;
};

/**
 * @brief The field as a light for next event estimation. Not hittable and
 * not infinite: the integrator weights its emission on BSDF rays itself
 * (gaussian_field::mis_context), so pdf_li is never used.
 */
class gaussian_field_light : public light {
public:
  explicit gaussian_field_light(const gaussian_field *field)
      : light(kind::area), field_(field) {}
  bool sample_li(const point3 &ref, double u1, double u2,
                 light_sample &out) const override;
  bool sample_li_at(const point3 &ref, const vec3 &n, double u1, double u2,
                    light_sample &out) const override;
  double pdf_li(const point3 &, const vec3 &, const hit_record *) const override {
    return 0.0;
  }
  double power() const override { return field_->power(); }

private:
  const gaussian_field *field_;
};

#endif
