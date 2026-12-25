// Gaussian fields: which Gaussians light sampling covers (MIS compensation,
// thresholds), how the light tree is built, the cheaper evaluations of bounce
// and shadow rays, the baseline lighting models and the receiver mode.
#include "test_framework.h"
#include "test_helpers.h"

#include "engine/gaussian_field.h"
#include "engine/lambertian.h"
#include "engine/light.h"
#include "engine/light_sampler.h"
#include "engine/point_light.h"
#include "engine/quad.h"

#include <cmath>
#include <memory>
#include <string>
#include <vector>

namespace {

constexpr double kC0 = 0.28209479177387814;
const double kIdentity[4] = {1, 0, 0, 0};
const LightStrategy kStrategies[] = {LightStrategy::MIS, LightStrategy::BSDF, LightStrategy::NEE};
const ray kDown(point3(0, 0.01, 0), vec3(0, -1, 0));
using eval = gaussian_field::evaluation;
using sel = gaussian_field::selection;
using tree = gaussian_field::tree_build;

std::vector<float> constant_sh(const color &c) {
  return {static_cast<float>((c.x() - 0.5) / kC0), static_cast<float>((c.y() - 0.5) / kC0),
          static_cast<float>((c.z() - 0.5) / kC0)};
}

std::shared_ptr<quad> floor_quad(double rho) {
  return std::make_shared<quad>(point3(-50, 0, -50), vec3(0, 0, 100), vec3(100, 0, 0),
                                std::make_shared<lambertian>(color(rho, rho, rho)));
}

// Overlapping, rotated, view-dependent Gaussians of radiance 0.2 to 3 above
// the origin, a small bright lamp, and a Gaussian whose view-independent
// radiance is 0 but whose SH lobe shines down.
std::shared_ptr<gaussian_field> mixed_field() {
  auto f = std::make_shared<gaussian_field>();
  for (int i = 0; i < 12; ++i) {
    const vec3 mean(random_double(-0.8, 0.8), random_double(0.5, 1.5), random_double(-0.8, 0.8));
    const vec3 scale(random_double(0.05, 0.25), random_double(0.05, 0.25), random_double(0.05, 0.25));
    const double q[4] = {random_double(-1, 1), random_double(-1, 1), random_double(-1, 1),
                         random_double(-1, 1)};
    float sh[12];
    const std::vector<float> c0 = constant_sh(
        color(random_double(0.2, 3), random_double(0.2, 3), random_double(0.2, 3)));
    for (int k = 0; k < 12; ++k)
      sh[k] = k < 3 ? c0[static_cast<size_t>(k)] : static_cast<float>(random_double(-0.3, 0.3));
    f->add(mean, scale, q, random_double(0.3, 0.95), sh, 1);
  }
  f->add(vec3(0.3, 1.2, 0.2), vec3(0.04, 0.04, 0.04), kIdentity, 0.95,
         constant_sh(color(40, 35, 30)).data(), 0);
  float lobe[12] = {};
  for (int k = 0; k < 3; ++k)
    lobe[k] = static_cast<float>(-0.5 / kC0);
  lobe[3 + 1] = -2.0f; // green, seen from below
  f->add(vec3(-0.3, 0.8, -0.2), vec3(0.2, 0.2, 0.2), kIdentity, 0.8, lobe, 1);
  f->build();
  return f;
}

// Integral over the upper hemisphere at x of L cos, from the field's trace().
color irradiance(const gaussian_field &f, const point3 &x) {
  const int nt = 900, np = 1800;
  color E(0, 0, 0);
  for (int it = 0; it < nt; ++it) {
    const double th = (PI / 2) * (it + 0.5) / nt;
    const double weight = std::cos(th) * std::sin(th) * (PI / 2 / nt) * (2 * PI / np);
    for (int ip = 0; ip < np; ++ip) {
      const double ph = 2 * PI * (ip + 0.5) / np;
      color L;
      double T;
      f.trace(ray(x, vec3(std::sin(th) * std::cos(ph), std::cos(th), std::sin(th) * std::sin(ph))),
              0.0, INF, L, T);
      E += weight * L;
    }
  }
  return E;
}

} // namespace

// Stochastic transparency: Gaussian i stops a ray with probability
// T_i alpha_i, the compositing weight; exclusion and segment limits hold.
TEST(field_stochastic_hits_follow_compositing_weights) {
  seed_thread_rng(3, 9);
  auto f = mixed_field();
  int rays = 0;
  for (int trial = 0; trial < 200 && rays < 12; ++trial) {
    const point3 o(random_double(-0.3, 0.3), 0.0, random_double(-0.3, 0.3));
    const point3 to(random_double(-0.6, 0.6), 1.0, random_double(-0.6, 0.6));
    const ray r(o, unit_vector(to - o));
    if (f->transmittance(r, 0.0, INF) > 0.7)
      continue;
    ++rays;
    const int n = 60000;
    std::vector<int> count(f->size(), 0);
    int pass = 0, pass_excluded = 0;
    for (int k = 0; k < n; ++k) {
      double t;
      const int i = f->sample_hit(r, 0.0, INF, t);
      i < 0 ? ++pass : ++count[static_cast<size_t>(i)];
      pass_excluded += f->sample_hit(r, 0.0, INF, t, 12) < 0;
    }
    const auto near = [&](double got, double p, const char *what) {
      CHECK_NEAR(got / n, p, 5.0 * std::sqrt(p * (1 - p) / n) + 5.0 / n, what);
    };
    near(pass, f->transmittance(r, 0.0, INF), "probability of passing");
    near(pass_excluded, f->transmittance(r, 0.0, INF, 12), "probability of passing, one excluded");
    // P(i) = transmittance up to i's hit times alpha_i, from the public API:
    // T just before minus T just after.
    for (size_t i = 0; i < f->size(); ++i) {
      double t = 0;
      if (count[i] == 0)
        continue;
      for (int k = 0; k < 4000; ++k)
        if (f->sample_hit(r, 0.0, INF, t) == static_cast<int>(i))
          break;
      const double p = f->transmittance(r, 0.0, t * (1 - 1e-9)) - f->transmittance(r, 0.0, t * (1 + 1e-9));
      if (p > 0.01)
        near(count[i], p, "probability of stopping at a Gaussian");
    }
  }
  CHECK(rays >= 8, "enough rays through the field");
}

// Every evaluation, coverage and tree build must give the radiance of a
// quadrature of the field's own trace().
TEST(field_estimators_are_unbiased) {
  seed_thread_rng(21, 5);
  auto f = mixed_field();
  const double rho = 0.6, I = 30.0;
  const point3 lamp(0.5, 2.5, -0.4);
  const double r2 = lamp.length_squared();
  const color expected =
      rho / PI * (irradiance(*f, point3(0, 0, 0)) +
                  color(1, 1, 1) * (I * lamp.y() / std::sqrt(r2) / r2 *
                                    f->transmittance(ray(point3(0, 0, 0), unit_vector(lamp)), 0.0,
                                                     std::sqrt(r2))));
  struct setting {
    const char *name;
    eval e;
    sel s;
    tree b;
    double compensation, threshold;
  };
  const setting settings[] = {
      {"single", eval::single, sel::tree, tree::median, 0, 0},
      {"stochastic", eval::stochastic, sel::tree, tree::median, 0, 0},
      {"stochastic, power", eval::stochastic, sel::power, tree::median, 0, 0},
      {"hybrid", eval::hybrid, sel::tree, tree::cost, 1, 0},
      {"cost tree", eval::exact, sel::tree, tree::cost, 0, 0},
      {"compensated", eval::exact, sel::tree, tree::cost, 1, 0},
      {"compensated, half", eval::exact, sel::power, tree::cost, 0.5, 0},
      {"compensated, stochastic", eval::stochastic, sel::tree, tree::cost, 1, 0},
      {"compensated, single", eval::single, sel::tree, tree::cost, 1, 0},
      {"lamps only", eval::exact, sel::power, tree::median, 0, 5},
      {"nothing covered", eval::exact, sel::tree, tree::median, 0, 1e6},
  };
  for (const setting &c : settings) {
    f->set_evaluation(c.e);
    f->set_selection(c.s);
    f->set_tree_build(c.b);
    f->set_light_coverage(c.compensation, c.threshold);
    auto w = th::make_world(1);
    w->objects.push_back(floor_quad(rho));
    w->pointLights.push_back(std::make_shared<PointLight>(lamp, color(1, 1, 1), I));
    w->field = f;
    w->prepare();
    CHECK((w->fieldLight != nullptr) == (c.threshold < 1e5), c.name << ": the field is a light");
    for (LightStrategy st : kStrategies) {
      path_tracer_settings ps;
      ps.max_depth = 1;
      ps.strategy = st;
      const th::estimate e = th::estimate_radiance(*w, kDown, ps, 120000);
      for (int k = 0; k < 3; ++k)
        CHECK_NEAR(e.mean[k], expected[k], 4.5 * e.std_error[k] + 3e-4 * expected[k],
                   c.name << " [" << th::strategy_name(st) << "] channel " << k);
    }
  }
}

// Coverage: selection probabilities sum to 1 over the covered Gaussians, are
// 0 for the rest, and follow L - kappa Lbar.
TEST(field_light_coverage_selects_bright_gaussians) {
  seed_thread_rng(8, 2);
  gaussian_field f;
  const int n = 300;
  for (int i = 0; i < n; ++i) {
    const double L = i % 10 == 0 ? 20.0 : random_double(0.1, 0.4);
    f.add(vec3(random_double(-2, 2), random_double(1, 3), random_double(-2, 2)),
          vec3(0.05, 0.05, 0.05), kIdentity, 0.9, constant_sh(color(L, L, L)).data(), 0);
  }
  f.build();
  const double Lbar = f.mean_radiance(); // equal areas: the plain mean
  CHECK(Lbar > 2.0 && Lbar < 2.5, "mean radiance " << Lbar);
  CHECK(f.sampled_gaussians() == static_cast<size_t>(n), "everything covered by default");
  for (tree b : {tree::median, tree::cost})
    for (sel s : {sel::power, sel::tree_distance, sel::tree_emitter, sel::tree}) {
      f.set_tree_build(b);
      f.set_selection(s);
      for (int mode = 0; mode < 2; ++mode) {
        f.set_light_coverage(mode == 0 ? 1.0 : 0.0, mode == 0 ? 0.0 : 5.0);
        CHECK(f.sampled_gaussians() == static_cast<size_t>(n / 10), "only the lamps are covered");
        double sum = 0;
        for (int i = 0; i < n; ++i) {
          const double p = f.select_pmf(i, point3(0.3, 0, 0.1));
          CHECK((p > 0.0) == (i % 10 == 0), "a Gaussian is covered iff it is bright");
          sum += p;
        }
        CHECK_NEAR(sum, 1.0, 1e-9, "probabilities sum to 1");
      }
    }
  // Two lamps of equal size, L = 4 and 8 with Lbar known: power selection
  // must follow the compensated radiance.
  gaussian_field g;
  for (double L : {4.0, 8.0, 0.0})
    g.add(vec3(L, 2, 0), vec3(0.1, 0.1, 0.1), kIdentity, 0.9, constant_sh(color(L, L, L)).data(), 0);
  g.build();
  g.set_light_coverage(0.5, 0.0); // Lbar = 4, subtract 2
  CHECK_NEAR(g.mean_radiance(), 4.0, 1e-5, "mean radiance");
  CHECK_NEAR(g.select_pmf(0, point3(0, 0, 0)), 0.25, 1e-6, "2 : 6");
  CHECK_NEAR(g.select_pmf(1, point3(0, 0, 0)), 0.75, 1e-6, "2 : 6");
}

// The baselines agree with the field where their assumption holds, and
// differ where it does not.
TEST(field_baseline_lighting_models) {
  const double rho = 0.5;
  auto radiance = [&](const gaussian_field &src, FieldLighting m, double probe_y, int points,
                      double threshold) {
    auto w = th::make_world(1);
    w->field = std::make_shared<gaussian_field>(src);
    w->objects.push_back(floor_quad(rho));
    w->pconfig->fieldLighting = m;
    w->pconfig->hasFieldProbe = true;
    w->pconfig->fieldProbe[1] = probe_y;
    w->pconfig->fieldPointLights = points;
    w->pconfig->fieldThreshold = threshold;
    w->prepare();
    path_tracer_settings ps;
    ps.max_depth = 1;
    return th::estimate_radiance(*w, kDown, ps, 150000);
  };
  gaussian_field f;
  f.add(vec3(0.4, 2.0, 0), vec3(0.15, 0.15, 0.15), kIdentity, 0.9,
        constant_sh(color(5, 5, 5)).data(), 0);
  f.add(vec3(-0.5, 2.0, 0.3), vec3(0.2, 0.2, 0.2), kIdentity, 0.9,
        constant_sh(color(0.4, 0.4, 0.4)).data(), 0);
  f.build();
  const double truth = radiance(f, FieldLighting::FIELD, 0, 1, 1).mean.x();
  CHECK_NEAR(truth, rho / PI * irradiance(f, point3(0, 0, 0)).x(), 0.01 * truth, "field");
  // At the probe itself an environment map is right (to its resolution) ...
  CHECK_NEAR(radiance(f, FieldLighting::ENVMAP, 0, 1, 1).mean.x(), truth, 0.015 * truth,
             "environment map at the shading point");
  // ... one unit closer to the lights it is not.
  CHECK(radiance(f, FieldLighting::ENVMAP, 1.0, 1, 1).mean.x() > 1.5 * truth,
        "environment map has no parallax");
  // Bright only: the dim Gaussian's light goes missing.
  gaussian_field lamp;
  lamp.add(vec3(0.4, 2.0, 0), vec3(0.15, 0.15, 0.15), kIdentity, 0.9,
           constant_sh(color(5, 5, 5)).data(), 0);
  lamp.build();
  const double lamp_only = radiance(lamp, FieldLighting::FIELD, 0, 1, 1).mean.x();
  CHECK_NEAR(radiance(f, FieldLighting::BRIGHT, 0, 1, 1).mean.x(), lamp_only, 0.01 * truth,
             "bright Gaussians only");
  CHECK_NEAR(radiance(f, FieldLighting::BRIGHT, 0, 1, 0.1).mean.x(), truth, 0.01 * truth,
             "threshold below every Gaussian");
  // Point lights: exact up to the lights' size, which is small here (the
  // 1/255 cut-off removes 0.4% of a Gaussian's flux).
  CHECK_NEAR(radiance(f, FieldLighting::POINTS, 0, 512, 1).mean.x(), truth, 0.03 * truth,
             "512 point lights");
}

// Receiver mode: the captured surface as a white diffuse receiver.
TEST(field_receivers_measure_irradiance) {
  auto make = [&](bool blocker) {
    auto w = th::make_world(1);
    auto f = std::make_shared<gaussian_field>();
    // A dense flat Gaussian "floor", brighter than nothing but dark.
    f->add(vec3(0, 0, 0), vec3(3, 0.001, 3), kIdentity, 0.99,
           constant_sh(color(0, 0, 0)).data(), 0);
    f->build();
    w->field = f;
    w->pointLights.push_back(std::make_shared<PointLight>(point3(0.5, 2, 0), color(1, 1, 1), 3.0));
    if (blocker) // between floor and light, and in front of the camera
      w->objects.push_back(std::make_shared<quad>(point3(-1, 1, -1), vec3(0, 0, 2), vec3(2, 0, 0),
                                                  std::make_shared<lambertian>(color(0, 0, 0))));
    w->prepare();
    return w;
  };
  path_tracer_settings ps;
  ps.max_depth = 1;
  ps.field_receivers = true;
  const ray r(point3(0, 1.5, 0), vec3(0, -1, 0));
  const double h = 2.0 - 6.0 * 0.001, d2 = 0.25 + h * h;
  // The ray stops at the surface with probability 0.99.
  const double expected = 0.99 / PI * 3.0 * h / std::sqrt(d2) / d2;
  const th::estimate open = th::estimate_radiance(*make(false), r, ps, 40000);
  CHECK_NEAR(open.mean.x(), expected, 4.5 * open.std_error.x() + 1e-3 * expected,
             "irradiance of a captured floor");
  const th::estimate shadow = th::estimate_radiance(*make(true), r, ps, 2000);
  CHECK(shadow.mean.x() == 0.0, "an inserted object shadows it, though it hides the floor");
}

// Captures trained on photographs store sRGB values: decoded, they light a
// scene exactly like a field that stores the linear radiance.
TEST(field_srgb_transfer_decodes_stored_colours) {
  const color stored(0.8, 0.5, 0.03); // the last below the linear toe's end
  const auto decode = [](double v) {
    return v <= 0.04045 ? v / 12.92 : std::pow((v + 0.055) / 1.055, 2.4);
  };
  const color linear(decode(stored.x()), decode(stored.y()), decode(stored.z()));
  auto make = [&](const color &c, gaussian_field::transfer t, double gain) {
    auto f = std::make_shared<gaussian_field>();
    f->add(vec3(0.2, 1, 0), vec3(0.3, 0.2, 0.1), kIdentity, 0.9, constant_sh(c).data(), 0);
    f->add(vec3(-0.4, 1.4, 0), vec3(0.2, 0.2, 0.2), kIdentity, 0.7, constant_sh(c * 0.0).data(), 0);
    f->set_radiance_transfer(t, gain);
    f->build();
    f->set_selection(sel::tree);
    return f;
  };
  auto a = make(stored, gaussian_field::transfer::srgb, 2.0);
  auto b = make(2.0 * linear, gaussian_field::transfer::linear, 1.0);
  CHECK_NEAR(a->power(), b->power(), 1e-5 * b->power(), "emitted power");
  CHECK_NEAR(a->mean_radiance(), b->mean_radiance(), 1e-5 * b->mean_radiance(), "mean radiance");
  color la, lb;
  double ta, tb;
  const ray r(point3(0, 0, 0), unit_vector(vec3(0.15, 1, 0.05)));
  a->trace(r, 0, INF, la, ta);
  b->trace(r, 0, INF, lb, tb);
  for (int k = 0; k < 3; ++k)
    CHECK_NEAR(la[k], lb[k], 1e-5, "radiance along a ray, channel " << k);
  color est[2];
  int i = 0;
  for (const auto &f : {a, b}) {
    auto w = th::make_world(1);
    w->objects.push_back(floor_quad(0.5));
    w->field = f;
    w->prepare();
    path_tracer_settings ps;
    ps.max_depth = 1;
    est[i++] = th::estimate_radiance(*w, kDown, ps, 4000).mean;
  }
  for (int k = 0; k < 3; ++k)
    CHECK_NEAR(est[0][k], est[1][k], 1e-4 * est[1][k] + 1e-7, "same samples, same light, channel " << k);
}
