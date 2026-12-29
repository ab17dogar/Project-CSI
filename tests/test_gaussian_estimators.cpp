// Gaussian fields: which Gaussians light sampling covers (MIS compensation,
// thresholds), how the light tree is built, the cheaper evaluations of bounce
// and shadow rays, one MIS weight per Gaussian or per ray, the baseline
// lighting models and the receiver mode.
#include "test_framework.h"
#include "test_helpers.h"

#include "engine/gaussian_field.h"
#include "engine/lambertian.h"
#include "engine/light.h"
#include "engine/light_sampler.h"
#include "engine/point_light.h"
#include "engine/quad.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <functional>
#include <memory>
#include <sstream>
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
using unit = gaussian_field::mis_unit;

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

// Every evaluation, coverage, tree build and unit of the MIS weights must give
// the radiance of a quadrature of the field's own trace().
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
    unit u = unit::gaussian;
    int candidates = 1;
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
      {"rays, power", eval::exact, sel::power, tree::median, 0, 0, unit::ray},
      {"rays, compensated", eval::exact, sel::power, tree::cost, 1, 0, unit::ray},
      {"rays, compensated tree", eval::exact, sel::tree, tree::cost, 1, 0, unit::ray},
      {"rays, stochastic", eval::stochastic, sel::power, tree::cost, 1, 0, unit::ray},
      {"rays, hybrid", eval::hybrid, sel::tree, tree::cost, 0, 0, unit::ray},
      {"rays, single", eval::single, sel::power, tree::cost, 1, 0, unit::ray},
      {"rays, lamps only", eval::exact, sel::power, tree::median, 0, 5, unit::ray},
      {"rays, nothing covered", eval::exact, sel::tree, tree::median, 0, 1e6, unit::ray},
      {"resampled, power", eval::exact, sel::power, tree::median, 0, 0, unit::ray, 5},
      {"resampled, compensated", eval::exact, sel::power, tree::cost, 1, 0, unit::ray, 8},
      {"resampled, two", eval::exact, sel::power, tree::cost, 1, 0, unit::ray, 2},
      {"resampled, compensated tree", eval::exact, sel::tree, tree::cost, 1, 0, unit::ray, 4},
      {"resampled, stochastic", eval::stochastic, sel::power, tree::cost, 1, 0, unit::ray, 8},
      {"resampled, hybrid", eval::hybrid, sel::power, tree::cost, 1, 0, unit::ray, 8},
      {"resampled, lamps only", eval::exact, sel::power, tree::median, 0, 5, unit::ray, 8},
      {"resampled Gaussians, power", eval::exact, sel::power, tree::median, 0, 0, unit::gaussian, 16},
      {"resampled Gaussians, compensated", eval::exact, sel::power, tree::cost, 1, 0, unit::gaussian, 8},
      {"resampled Gaussians, compensated tree", eval::exact, sel::tree, tree::cost, 1, 0, unit::gaussian, 3},
      {"resampled Gaussians, stochastic", eval::stochastic, sel::power, tree::cost, 1, 0, unit::gaussian, 8},
      {"resampled Gaussians, single", eval::single, sel::power, tree::median, 0, 0, unit::gaussian, 8},
      {"resampled Gaussians, lamps only", eval::exact, sel::power, tree::median, 0, 5, unit::gaussian, 8},
  };
  for (const setting &c : settings) {
    f->set_evaluation(c.e);
    f->set_selection(c.s);
    f->set_tree_build(c.b);
    f->set_light_coverage(c.compensation, c.threshold);
    f->set_mis_unit(c.u);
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
      ps.field_candidates = c.candidates;
      const th::estimate e = th::estimate_radiance(*w, kDown, ps, 120000);
      for (int k = 0; k < 3; ++k)
        CHECK_NEAR(e.mean[k], expected[k], 4.5 * e.std_error[k] + 3e-4 * expected[k],
                   c.name << " [" << th::strategy_name(st) << "] channel " << k);
    }
  }
}

// One weight per ray: the density of a light sample's direction is the sum
// over all Gaussians that could have produced it. Directions of samples,
// counted in bins over the sphere, follow direction_pdf.
TEST(field_direction_pdf_is_the_density_of_light_samples) {
  seed_thread_rng(5, 17);
  auto f = mixed_field();
  f->set_mis_unit(unit::ray);
  const point3 x(0.1, 0, -0.1);
  const vec3 n(0, 1, 0);
  const int nt = 45, np = 90, sub = 10, samples = 400000;
  f->set_targets({point3(0, 0.1, 0), point3(0.2, 0.3, 0)}); // for arrival and mixture only
  using weighing = gaussian_field::weighing;
  for (const auto &[s, weighed] : {std::pair<sel, weighing>{sel::power, weighing::none}, {sel::arrival, weighing::none}, {sel::mixture, weighing::none}, {sel::mixture, weighing::cosine}, {sel::mixture, weighing::both}, {sel::tree, weighing::none}, {sel::map, weighing::none}})
    for (double kappa : {0.0, 1.0}) {
      f->set_mixture_weighing(weighed);
      f->set_selection(s);
      f->set_light_coverage(kappa, 0);
      if (s == sel::map)
        f->set_guides({{aabb(point3(-0.2, -0.1, -0.2), point3(0.2, 0.1, 0.2)), {point3(-0.2, 0, 0), point3(0.2, 0, 0)}, {n, n}}, {aabb(point3(1, 1, 1), point3(2, 2, 2)), {point3(1, 2, 1)}, {n}}}, 20000, 4, nullptr);
      std::vector<double> observed(static_cast<size_t>(nt * np), 0.0), expected(observed);
      double kept = 0;
      for (int k = 0; k < samples; ++k) {
        light_sample ls;
        const double u[4] = {random_double(), random_double(), random_double(), random_double()};
        if (!f->sample_emission(x, n, random_double(), u, ls))
          continue;
        CHECK(ls.whole_ray, "the sample stands for a whole ray");
        double reach[2];
        const double all = f->direction_pdf(x, ls.wi, n, reach), one = f->emission_pdf(ls.field_index, x, ls.wi, n);
        CHECK(all >= one * (1 - 1e-9), "all Gaussians on the ray count: " << all << " against " << one << " of Gaussian " << ls.field_index);
        CHECK(reach[0] <= ls.dist * (1 + 1e-9) && ls.dist <= reach[1] * (1 + 1e-9), "the sampled one is within reach");
        if (tf::current_test_failed())
          return;
        const int a = std::min(nt - 1, static_cast<int>(std::acos(std::min(1.0, std::max(-1.0, ls.wi.y()))) / PI * nt));
        const int b = std::min(np - 1, static_cast<int>((std::atan2(ls.wi.z(), ls.wi.x()) / (2 * PI) + 0.5) * np));
        observed[static_cast<size_t>(a * np + b)] += 1;
        ++kept;
      }
      double total = 0;
      for (int i = 0; i < nt * sub; ++i)
        for (int j = 0; j < np * sub; ++j) {
          const double th = PI * (i + 0.5) / (nt * sub), ph = 2 * PI * ((j + 0.5) / (np * sub) - 0.5);
          const vec3 w(std::sin(th) * std::cos(ph), std::cos(th), std::sin(th) * std::sin(ph));
          const double m = f->direction_pdf(x, w, n) * std::sin(th) * (PI / (nt * sub)) * (2 * PI / (np * sub));
          expected[static_cast<size_t>((i / sub) * np + j / sub)] += samples * m;
          total += m;
        }
      CHECK_NEAR(total, kept / samples, 0.005, "the density integrates to the share of valid samples");
      double stat = 0;
      int bins = 0;
      for (size_t k = 0; k < observed.size(); ++k)
        if (expected[k] >= 10.0) {
          stat += (observed[k] - expected[k]) * (observed[k] - expected[k]) / expected[k];
          ++bins;
        }
      const double z = (stat - bins) / std::sqrt(2.0 * bins);
      CHECK(bins > 200, "enough populated bins: " << bins);
      CHECK(z < 6.0, "chi-square z = " << z << " over " << bins << " bins");
    }
}

// A lamp made of many overlapping Gaussians, as training makes them, cut
// through by a dark plate, so that rays end on it with lights before and
// behind; the plate hides 200 more. With one weight per Gaussian, light
// sampling barely helps; with one per ray it does. All agree on the light.
TEST(field_ray_weights_survive_overlapping_lamps) {
  seed_thread_rng(9, 4);
  auto f = std::make_shared<gaussian_field>();
  for (int i = 0; i < 600; ++i) {
    const bool hidden = i % 3 == 0;
    f->add(vec3((hidden ? 1.2 : 0.3) + random_double(-0.02, 0.02), 1.6 + random_double(-0.02, 0.02), random_double(-0.02, 0.02)),
           vec3(random_double(0.03, 0.05), random_double(0.03, 0.05), random_double(0.03, 0.05)), kIdentity,
           random_double(0.3, 0.95), constant_sh(color(50, 40, 30)).data(), 0);
  }
  f->add(vec3(0, 3, 0), vec3(4, 0.05, 4), kIdentity, 0.95, constant_sh(color(0.3, 0.3, 0.3)).data(), 0);
  f->build();
  f->set_light_coverage(1, 0);
  auto dark = std::make_shared<lambertian>(color(0, 0, 0));
  auto w = th::make_world(1);
  w->objects.push_back(floor_quad(0.6));
  w->objects.push_back(std::make_shared<quad>(point3(0.29, 1.59, -1), vec3(0, 0, 2), vec3(2, 0, 0), dark));
  w->field = f;
  w->prepare();
  path_tracer_settings ps;
  ps.max_depth = 1;
  auto run = [&](unit u, LightStrategy s, eval e, int n) {
    f->set_mis_unit(u);
    f->set_evaluation(e);
    ps.strategy = s;
    return th::estimate_radiance(*w, kDown, ps, n);
  };
  const th::estimate bsdf = run(unit::gaussian, LightStrategy::BSDF, eval::exact, 400000);
  const th::estimate each = run(unit::gaussian, LightStrategy::MIS, eval::exact, 100000);
  const auto agrees = [&](const th::estimate &e, const char *what) {
    CHECK_NEAR(e.mean.x(), bsdf.mean.x(), 4.5 * std::hypot(e.std_error.x(), bsdf.std_error.x()), what);
  };
  agrees(each, "one weight per Gaussian");
  for (eval e : {eval::exact, eval::stochastic, eval::hybrid}) {
    const th::estimate whole = run(unit::ray, LightStrategy::MIS, e, 100000);
    agrees(whole, "one weight per ray");
    CHECK(whole.std_error.x() * 2 < each.std_error.x(),
          "noise per ray " << whole.std_error.x() << " against per Gaussian " << each.std_error.x());
  }
  // BSDF sampling had four times the samples.
  CHECK(each.std_error.x() > 0.7 * 2 * bsdf.std_error.x(), "per Gaussian, light sampling barely helps here");
}

// Two lamps at the same distance, one of 300 Gaussians on top of each other
// and one of 3, and a third that others hide. Power counts every Gaussian;
// arrival what gets out of the pile and to the target.
TEST(field_arrival_counts_the_light_that_gets_out) {
  seed_thread_rng(3, 21);
  auto f = std::make_shared<gaussian_field>();
  std::vector<int> pile, few, hidden;
  auto lamp = [&](std::vector<int> &group, int n, double x, double z) {
    for (int i = 0; i < n; ++i) {
      group.push_back(static_cast<int>(f->size()));
      f->add(vec3(x + random_double(-0.005, 0.005), 1.5 + random_double(-0.005, 0.005), z + random_double(-0.005, 0.005)), vec3(0.05, 0.05, 0.05), kIdentity, 0.95,
             constant_sh(color(40, 40, 40)).data(), 0);
    }
  };
  lamp(pile, 300, 0.8, 0);
  lamp(few, 3, -0.8, 0);
  lamp(hidden, 30, 0, 1.2);
  for (int i = 0; i < 4; ++i)
    f->add(vec3(0, 0.75, 0.6), vec3(0.12, 0.12, 0.12), kIdentity, 0.99, constant_sh(color(0.1, 0.1, 0.1)).data(), 0);
  f->add(vec3(0, 3, 0), vec3(4, 0.05, 4), kIdentity, 0.95, constant_sh(color(0.3, 0.3, 0.3)).data(), 0);
  f->build();
  f->set_light_coverage(1, 0);
  f->set_mis_unit(unit::ray);
  const point3 x(0, 0.02, 0);
  auto share = [&](const std::vector<int> &group) {
    double sum = 0;
    for (int i : group)
      sum += f->select_pmf(i, x);
    return sum;
  };
  const double by_power = share(few), field_mean = f->mean_radiance();
  CHECK(share(pile) > 60 * by_power, "power counts the hidden layers: " << share(pile) << " against " << by_power);

  f->set_selection(sel::arrival);
  CHECK(share(few) == by_power && f->mean_radiance() == field_mean, "without targets it is power");
  f->set_targets({x});
  double total = 0;
  for (size_t i = 0; i < f->size(); ++i)
    total += f->select_pmf(static_cast<int>(i), x);
  CHECK_NEAR(total, 1.0, 1e-9, "probabilities");
  // What arrives from each lamp, by quadrature over the sphere.
  double mean = 0, all = 0;
  std::vector<double> light(f->size(), 0.0);
  std::vector<gaussian_field::term> terms;
  const int n = 500;
  for (int i = 0; i < n; ++i)
    for (int j = 0; j < 2 * n; ++j) {
      const double y = 1 - 2 * (i + 0.5) / n, r = std::sqrt(1 - y * y), ph = PI * (j + 0.5) / n;
      f->compose(ray(x, vec3(r * std::cos(ph), y, r * std::sin(ph))), 0, INF, terms);
      for (const auto &t : terms) {
        light[static_cast<size_t>(t.index)] += t.weight / (2.0 * n * n);
        mean += t.weight * f->radiance_toward(t.index, vec3(0, 1, 0)).x() / (2.0 * n * n);
      }
    }
  CHECK_NEAR(f->mean_radiance(), mean, 0.05 * mean, "the mean radiance that arrives");
  for (size_t i = 0; i < light.size(); ++i)
    all += light[i] *= std::max(0.0, f->radiance_toward(static_cast<int>(i), vec3(0, 1, 0)).x() - mean);
  for (const auto *group : {&pile, &few}) {
    double from = 0;
    for (int i : *group)
      from += light[static_cast<size_t>(i)];
    CHECK_NEAR(share(*group), 0.9 * from / all + 0.1 * group->size() / 333.0, 0.03, "the share of a lamp of " << group->size());
  }
  CHECK(share(hidden) < 0.02, "the hidden lamp keeps only its part of a tenth: " << share(hidden));
  std::vector<double> before(f->size());
  for (size_t i = 0; i < before.size(); ++i)
    before[i] = f->select_pmf(static_cast<int>(i), x);
  f->set_targets({x});
  for (size_t i = 0; i < before.size(); ++i)
    CHECK(before[i] == f->select_pmf(static_cast<int>(i), x), "the same again");

  // The same light as BSDF sampling, with less noise than by power.
  auto w = th::make_world(1);
  w->objects.push_back(floor_quad(0.6));
  w->field = f;
  w->prepare();
  path_tracer_settings ps;
  ps.max_depth = 1;
  auto run = [&](sel s, LightStrategy st, int count) {
    f->set_selection(s);
    ps.strategy = st;
    return th::estimate_radiance(*w, kDown, ps, count);
  };
  const th::estimate bsdf = run(sel::power, LightStrategy::BSDF, 1000000), power = run(sel::power, LightStrategy::MIS, 100000), arrival = run(sel::arrival, LightStrategy::MIS, 100000);
  f->set_selection(sel::map); // directions from a map of the light at that very point
  f->set_guides({{aabb(point3(-0.6, 0, -0.6), point3(0.6, 0, 0.6)), {point3(0, 0, 0)}, {vec3(0, 1, 0)}}}, 1 << 17, 4, nullptr);
  const th::estimate map = run(sel::map, LightStrategy::MIS, 100000);
  CHECK(map.std_error.x() < 1.2 * arrival.std_error.x(), "noise with a map " << map.std_error.x() << " against " << arrival.std_error.x());
  // Directions from a mixture fitted to where the light comes from: the pile shines evenly out to several standard
  // deviations of its Gaussians, where samples of these hardly ever go.
  const th::estimate mixture = run(sel::mixture, LightStrategy::MIS, 100000);
  CHECK(mixture.std_error.x() < 0.8 * arrival.std_error.x(), "noise with a mixture " << mixture.std_error.x() << " against " << arrival.std_error.x());
  for (const th::estimate &e : {power, arrival, map, mixture})
    CHECK_NEAR(e.mean.x(), bsdf.mean.x(), 4.5 * std::hypot(e.std_error.x(), bsdf.std_error.x()), "the light on the floor");
  CHECK(arrival.std_error.x() * 1.2 < power.std_error.x(), "noise " << arrival.std_error.x() << " against by power " << power.std_error.x());
}

// Two objects on either side of a dark wall, each with a lamp of its own: light
// sampling has to go to both lamps.
TEST(field_arrival_looks_from_every_object) {
  gaussian_field f;
  for (double side : {-1.0, 1.0})
    f.add(vec3(side, 1, 0), vec3(0.05, 0.05, 0.05), kIdentity, 0.95, constant_sh(color(50, 50, 50)).data(), 0);
  for (int i = 0; i < 4; ++i)
    f.add(vec3(0.02 * i, 0.5, 0), vec3(0.01, 5, 5), kIdentity, 0.99, constant_sh(color(0.1, 0.1, 0.1)).data(), 0);
  f.build();
  f.set_light_coverage(1, 0);
  f.set_selection(sel::arrival);
  f.set_targets({point3(-1, 0, 0), point3(1, 0, 0)});
  for (int lamp : {0, 1})
    CHECK_NEAR(f.select_pmf(lamp, point3(-1, 0, 0)), 0.5, 0.03, "the share of lamp " << lamp);
}

// A large glowing cloud with a plate through its middle: rays that end on the
// plate have met half of the Gaussians that light samples in the same
// direction are drawn from. The others count in the weight all the same.
TEST(field_ray_weights_count_lights_behind_a_surface) {
  seed_thread_rng(12, 8);
  auto f = std::make_shared<gaussian_field>();
  for (int i = 0; i < 12; ++i)
    f->add(vec3(random_double(-0.2, 0.2), 1.0 + random_double(-0.15, 0.15), random_double(-0.2, 0.2)),
           vec3(random_double(0.25, 0.4), random_double(0.25, 0.4), random_double(0.25, 0.4)), kIdentity,
           random_double(0.2, 0.5), constant_sh(color(2, 3, 4)).data(), 0);
  // Below the horizon: light samples that bring nothing, but count
  for (int i = 0; i < 6; ++i)
    f->add(vec3(random_double(-0.5, 0.5), -1.0, random_double(-0.5, 0.5)), vec3(0.3, 0.2, 0.3), kIdentity, 0.5,
           constant_sh(color(2, 3, 4)).data(), 0);
  f->build();
  auto w = th::make_world(1);
  w->objects.push_back(floor_quad(0.6));
  w->objects.push_back(std::make_shared<quad>(point3(-0.2, 1.0, -3), vec3(0, 0, 6), vec3(6, 0, 0),
                                              std::make_shared<lambertian>(color(0, 0, 0))));
  w->field = f;
  w->prepare();
  path_tracer_settings ps;
  ps.max_depth = 1;
  ps.strategy = LightStrategy::BSDF;
  const th::estimate bsdf = th::estimate_radiance(*w, kDown, ps, 300000);
  f->set_mis_unit(unit::ray);
  for (sel by : {sel::power, sel::map})
    for (LightStrategy st : {LightStrategy::MIS, LightStrategy::NEE})
      for (eval e : {eval::exact, eval::stochastic}) {
        f->set_selection(by);
        if (by == sel::map)
          f->set_guides(w->objectGuides(2), 4096, 4, [&](const ray &r) { return w->hit_any(r, 0.0, INF); });
        f->set_evaluation(e);
        ps.strategy = st;
        const th::estimate whole = th::estimate_radiance(*w, kDown, ps, 300000);
        CHECK_NEAR(whole.mean.x(), bsdf.mean.x(), 4.5 * std::hypot(whole.std_error.x(), bsdf.std_error.x()),
                   (by == sel::map ? "a map" : "one weight per ray") << " [" << th::strategy_name(st) << "]");
        if (by == sel::map)
          continue;
        ps.field_candidates = 6;
        const th::estimate picked = th::estimate_radiance(*w, kDown, ps, 300000);
        ps.field_candidates = 1;
        CHECK_NEAR(picked.mean.x(), bsdf.mean.x(), 4.5 * std::hypot(picked.std_error.x(), bsdf.std_error.x()),
                   "one of six [" << th::strategy_name(st) << "]");
        if (e == eval::exact && st == LightStrategy::NEE)
          CHECK(picked.std_error.x() < 0.9 * whole.std_error.x(),
                "resampling lowers the noise: " << picked.std_error.x() << " against " << whole.std_error.x());
      }
}

// Directions from a mixture of few or many Gaussians, fitted to the light that arrives from two lamps of overlapping
// Gaussians and a bright wall, in a field that is placed, scaled and turned.
TEST(field_mixture_of_any_size_is_unbiased) {
  seed_thread_rng(3, 5);
  auto f = std::make_shared<gaussian_field>();
  for (int i = 0; i < 300; ++i) {
    const double side = i % 2 ? 0.7 : -0.7;
    f->add(vec3(side + random_double(-0.08, 0.08), 1.2 + random_double(-0.05, 0.05), random_double(-0.08, 0.08)),
           vec3(random_double(0.02, 0.05), random_double(0.004, 0.05), random_double(0.02, 0.05)), kIdentity,
           random_double(0.05, 0.6), constant_sh(color(random_double(10, 30), 20, 10)).data(), 0);
  }
  for (int i = 0; i < 40; ++i)
    f->add(vec3(random_double(-1, 1), random_double(0.2, 1.8), -1.2), vec3(0.2, 0.2, 0.01), kIdentity, 0.8, constant_sh(color(0.6, 0.6, 0.7)).data(), 0);
  f->set_transform(vec3(0.05, 0.1, 0), 0.9, vec3(8, 25, -5));
  f->build();
  auto w = th::make_world(1);
  w->objects.push_back(floor_quad(0.6));
  w->field = f;
  w->prepare();
  auto object = th::make_world(1); // points all over a square to aim at
  object->objects.push_back(std::make_shared<quad>(point3(-0.2, 0, -0.2), vec3(0, 0, 0.4), vec3(0.4, 0, 0), std::make_shared<lambertian>(color(0, 0, 0))));
  const std::vector<point3> square = object->objectPoints(64);
  CHECK(square.size() == 64, "points on the square: " << square.size());
  double corners[4] = {0, 0, 0, 0};
  for (const point3 &p : square) {
    CHECK(std::abs(p.y()) < 1e-9 && std::abs(p.x()) <= 0.2 && std::abs(p.z()) <= 0.2, "on the square: " << p.x() << " " << p.y() << " " << p.z());
    corners[(p.x() > 0) + 2 * (p.z() > 0)] += 1;
  }
  for (double c : corners)
    CHECK(c > 5, "all over it: " << c << " of 64 in a quarter");
  path_tracer_settings ps;
  ps.max_depth = 1;
  ps.strategy = LightStrategy::BSDF;
  const th::estimate bsdf = th::estimate_radiance(*w, kDown, ps, 1000000);
  f->set_selection(sel::mixture);
  CHECK(f->mixture_size() == 0 && !f->own_directions(), "without targets it is power");
  f->set_targets(square);
  const point3 x(0, 0, 0);
  const vec3 up(0, 1, 0);
  using weighing = gaussian_field::weighing;
  for (const auto &[compensation, weighed] : {std::pair<double, weighing>{0.0, weighing::none}, {1.0, weighing::none}, {1.0, weighing::cosine}, {1.0, weighing::both}}) {
    f->set_light_coverage(compensation, 0);
    f->set_mixture_weighing(weighed);
    for (size_t size : {size_t(1), size_t(10), size_t(500)}) {
      f->set_mixture_size(size);
      CHECK(f->mixture_size() * 3 >= size * 2 && f->mixture_size() * 3 <= size * 4, "about " << size << " Gaussians: " << f->mixture_size());
      // The density of light samples over the sphere: 1 less the few that do not count.
      double total = 0.0, before[20];
      const int n = 200000;
      for (int k = 0; k < n; ++k) {
        const double z = random_double(-1, 1), a = random_double(0, 2 * PI), r = std::sqrt(1 - z * z), p = f->direction_pdf(x, vec3(r * std::cos(a), z, r * std::sin(a)), up);
        total += p * 4 * PI / n;
      }
      CHECK_NEAR(total, 0.99, 0.05, "the integral of the density of " << size);
      for (int k = 0; k < 20; ++k)
        before[k] = f->direction_pdf(x, unit_vector(vec3(0.1 * k - 1, 1.2, 0)));
      f->set_targets(square);
      for (int k = 0; k < 20; ++k)
        CHECK(before[k] == f->direction_pdf(x, unit_vector(vec3(0.1 * k - 1, 1.2, 0))), "the same again");
      for (eval e : {eval::exact, eval::stochastic, eval::single})
        for (LightStrategy st : {LightStrategy::MIS, LightStrategy::NEE}) {
          f->set_evaluation(e);
          ps.strategy = st;
          const th::estimate m = th::estimate_radiance(*w, kDown, ps, 100000);
          for (int c = 0; c < 3; ++c)
            CHECK_NEAR(m.mean[c], bsdf.mean[c], 4.5 * std::hypot(m.std_error[c], bsdf.std_error[c]),
                       size << " Gaussians, compensation " << compensation << ", weighed by " << (weighed == weighing::none ? "nothing" : weighed == weighing::cosine ? "the cosine" : "both") << " [" << th::strategy_name(st) << "]");
        }
      f->set_evaluation(eval::exact);
    }
  }
  // Weighed at every point, it follows the point and its normal: more samples to the lamp above it, more to the one that the
  // surface faces, and none to those behind it.
  const vec3 lamp_a(0.7, 1.2, 0), lamp_b(-0.7, 1.2, 0);
  const auto share_of = [&](const point3 &from, const vec3 &n) { // of the samples toward the lamp on the right
    int right = 0, all = 0;
    for (int k = 0; k < 20000; ++k) {
      light_sample ls;
      const double u[4] = {random_double(), random_double(), random_double(), random_double()};
      if (!f->sample_emission(from, n, random_double(), u, ls) || ls.wi.y() < 0.3)
        continue;
      ++all;
      right += dot(ls.wi, unit_vector(lamp_a - from)) > dot(ls.wi, unit_vector(lamp_b - from));
    }
    return static_cast<double>(right) / std::max(all, 1);
  };
  const double middle = share_of(x, up), below = share_of(point3(0.7, 0, 0), up), turned = share_of(x, unit_vector(vec3(1, 0.3, 0)));
  CHECK(below > middle + 0.15, "more to the lamp above: " << below << " against " << middle);
  CHECK(turned > middle + 0.3, "more to the lamp that the surface faces: " << turned << " against " << middle);
  CHECK(f->direction_pdf(x, unit_vector(lamp_a), up) > 0.0 && f->direction_pdf(x, unit_vector(lamp_a), -up) == 0.0, "none from behind the surface");
  f->set_mixture_weighing(weighing::cosine);
  const double angle = share_of(point3(0.7, 0, 0), up);
  CHECK(angle > middle + 0.04 && angle < below - 0.08, "by the cosine alone, less to the near lamp than with the distance: " << angle << " between " << middle << " and " << below);
  f->set_mixture_weighing(weighing::none);
  CHECK_NEAR(share_of(point3(0.7, 0, 0), up), share_of(x, up), 0.03, "the same everywhere if not weighed");
  // Written out in world space, the mixture has the same density: that of a direction from x is the integral over the points
  // on its ray, here by quadrature.
  const std::string path = std::filesystem::temp_directory_path() / "mixture_test.csv";
  CHECK(f->write_mixture(path), "written");
  std::ifstream table(path);
  std::string line;
  std::getline(table, line);
  std::vector<std::array<double, 10>> rows;
  double sum = 0.0;
  while (std::getline(table, line)) {
    std::replace(line.begin(), line.end(), ',', ' ');
    std::istringstream numbers(line);
    rows.emplace_back();
    for (double &v : rows.back())
      numbers >> v;
    sum += rows.back()[0];
  }
  CHECK(rows.size() == f->mixture_size(), "a line for each: " << rows.size());
  CHECK_NEAR(sum, 1.0, 1e-4, "the shares");
  for (double side : {-0.7, 0.7}) {
    const vec3 w = unit_vector(vec3(side, 1.2, 0.1));
    double density = 0.0;
    for (const auto &r : rows) {
      const double a = r[4], b = r[5], c = r[6], d = r[7], e = r[8], g = r[9], det = a * (d * g - e * e) - b * (b * g - c * e) + c * (b * e - c * d);
      const double inv[6] = {(d * g - e * e) / det, (c * e - b * g) / det, (b * e - c * d) / det, (a * g - c * c) / det, (b * c - a * e) / det, (a * d - b * b) / det};
      for (int k = 0; k < 6000; ++k) {
        const double t = (k + 0.5) * 0.0005, X = t * w.x() - r[1], Y = t * w.y() - r[2], Z = t * w.z() - r[3];
        const double m = inv[0] * X * X + 2 * inv[1] * X * Y + 2 * inv[2] * X * Z + inv[3] * Y * Y + 2 * inv[4] * Y * Z + inv[5] * Z * Z;
        density += r[0] * std::exp(-0.5 * m) / std::sqrt(8 * PI * PI * PI * det) * t * t * 0.0005;
      }
    }
    CHECK_NEAR(density, f->direction_pdf(x, w), 0.03 * density, "the density from the table");
  }
  std::filesystem::remove(path);
  f->set_selection(sel::power);
  CHECK(f->mixture_size() == 0 && !f->own_directions(), "and by power again");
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

// Receivers in a trained surface: within the clear distance the field neither
// blocks nor lights them, although light sampling still draws from Gaussians
// there. Every estimator must then find what an uncovered receiver gets.
TEST(field_receivers_see_past_their_own_surface) {
  auto make = [&](bool covered, unit u, eval e, double ceiling_y) {
    auto w = th::make_world(1);
    auto f = std::make_shared<gaussian_field>();
    f->add(vec3(0, 0, 0), vec3(3, 0.001, 3), kIdentity, 0.99, constant_sh(color(0, 0, 0)).data(), 0);
    f->add(vec3(1, 1.2, 0), vec3(0.4, 0.4, 0.3), kIdentity, 0.95, constant_sh(color(6, 6, 6)).data(), 0);
    if (covered) // in front of the lamp, beside the camera ray, and drawn as often by light sampling
      for (const double z : {-0.03, 0.0, 0.03})
        f->add(vec3(0.06, 0.06, z), vec3(0.012, 0.012, 0.012), kIdentity, 0.95,
               constant_sh(color(2000, 2000, 2000)).data(), 0);
    f->build();
    f->set_mis_unit(u);
    f->set_evaluation(e);
    w->field = f;
    if (ceiling_y > 0) // geometry counts at any distance
      w->objects.push_back(std::make_shared<quad>(point3(-1, ceiling_y, -1), vec3(0, 0, 2), vec3(2, 0, 0),
                                                  std::make_shared<lambertian>(color(0, 0, 0))));
    w->prepare();
    return w;
  };
  path_tracer_settings ps;
  ps.max_depth = 1;
  ps.field_receivers = true;
  ps.receiver_offset = 0.0;
  const ray r(point3(0, 1.0, 0), vec3(0, -1, 0));
  const double open = th::estimate_radiance(*make(false, unit::ray, eval::exact, 0), r, ps, 400000).mean.x();
  CHECK(open > 0.05, "the lamp lights an uncovered receiver");
  const double hidden = th::estimate_radiance(*make(true, unit::ray, eval::exact, 0), r, ps, 40000).mean.x();
  CHECK(std::abs(hidden - open) > 0.1 * open, "without a clear distance its own surface changes the light");
  ps.receiver_clear = 0.15;
  for (const unit u : {unit::gaussian, unit::ray})
    for (const eval e : {eval::exact, eval::stochastic, eval::hybrid})
      for (const LightStrategy s : kStrategies) {
        ps.strategy = s;
        const th::estimate x = th::estimate_radiance(*make(true, u, e, 0), r, ps, 150000);
        CHECK_NEAR(x.mean.x(), open, 4.5 * x.std_error.x() + 4e-3 * open,
                   "strategy " << static_cast<int>(s) << ", unit " << static_cast<int>(u) << ", evaluation " << static_cast<int>(e));
      }
  ps.strategy = LightStrategy::MIS;
  const th::estimate shadow = th::estimate_radiance(*make(true, unit::ray, eval::exact, 0.02), r, ps, 2000);
  CHECK(shadow.mean.x() == 0.0, "an object within the clear distance still blocks");
}

// A trained surface: Gaussians around a plane, each facing somewhere else.
// Taken together with their neighbours they face as the plane does.
TEST(field_smooth_normals_follow_the_surface) {
  gaussian_field f;
  const auto white = constant_sh(color(1, 1, 1));
  std::vector<int> inside; // with neighbours on all sides
  for (int x = -10; x <= 10; ++x)
    for (int z = -10; z <= 10; ++z) {
      if (std::abs(x) <= 5 && std::abs(z) <= 5)
        inside.push_back(static_cast<int>(f.size()));
      const double tilt = random_double(-50, 50) * PI / 180, around = random_double(0, PI);
      const double q[4] = {std::cos(tilt / 2), std::sin(tilt / 2) * std::cos(around), 0,
                           std::sin(tilt / 2) * std::sin(around)};
      f.add(vec3(0.02 * x, random_double(-0.01, 0.01), 0.02 * z), vec3(0.02, 0.005, 0.03), q, 0.9,
            white.data(), 0);
    }
  const int alone = static_cast<int>(f.size());
  f.add(vec3(3, 0, 0), vec3(0.03, 0.03, 0.01), kIdentity, 0.9, white.data(), 0);
  f.set_transform(vec3(1, 2, 3), 2.0, vec3(0, 0, 90)); // the field's y is the world's -x
  f.build();
  const auto off = [&](int i) { return std::acos(std::min(1.0, std::abs(f.surface_normal(i).x()))) * 180 / PI; };
  double single = 0.0, worst = 0.0;
  for (const int i : inside)
    single += off(i) / static_cast<double>(inside.size());
  f.smooth_normals(0.2); // world units: 10 cm in the field's own
  for (const int i : inside)
    worst = std::max(worst, off(i));
  CHECK(single > 15.0, "the single Gaussians are tilted: " << single);
  CHECK(worst < 6.0, "none of the smoothed normals is far off: " << worst);
  CHECK_NEAR(std::abs(f.surface_normal(alone).z()), 1.0, 1e-6, "without neighbours it keeps its own");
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
