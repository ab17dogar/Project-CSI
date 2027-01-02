#include "transport.h"

#include <algorithm>
#include <cmath>

#include "gaussian_field.h"
#include "integrator.h"
#include "lambertian.h"
#include "light.h"
#include "light_sampler.h"
#include "material.h"
#include "onb.h"
#include "sampling.h"
#include "world.h"

namespace {

constexpr double kOpaque = 0.5;

struct tracer {
  const world &scene;
  const unknown_light &u;
  light_row &row;
  double eps, t_min, clear = -1e30;
  std::vector<gaussian_field::term> terms;

  tracer(const world &w, const unknown_light &un, light_row &r)
      : scene(w), u(un), row(r), eps(w.rayEpsilon()), t_min(0.1 * w.rayEpsilon()) {}

  // From where on a ray meets captured surfaces (transport_settings::clear).
  double start(const ray &r) const {
    const double up = r.direction().y(), way = clear - r.origin().y();
    return up > 0.0 && way > 0.0 ? std::max(t_min, std::min(way / up, 0.5)) : t_min;
  }

  // One Gaussian's emission, reaching the receiver with throughput `beta`.
  void add_term(int i, const color &beta, const vec3 &d) {
    row.known += beta * scene.field->radiance_toward(i, d);
    if (!u.cluster.empty() && u.cluster[static_cast<size_t>(i)] >= 0)
      row.clipped[static_cast<size_t>(u.cluster[static_cast<size_t>(i)])] +=
          static_cast<double>(u.clipped_share[static_cast<size_t>(i)]) * beta;
  }

  // Unseen space along the segment: length of the way through it, per voxel.
  void add_space(const ray &r, double t_end, const color &beta) {
    if (u.unseen.empty())
      return;
    double t0 = 0.0, t1 = t_end;
    const double o[3] = {r.origin().x(), r.origin().y(), r.origin().z()};
    const double d[3] = {r.direction().x(), r.direction().y(), r.direction().z()};
    double size[3];
    const int m = u.refine, cells[3] = {u.n[0] * m, u.n[1] * m, u.n[2] * m};
    for (int a = 0; a < 3; ++a) {
      size[a] = (u.hi[a] - u.lo[a]) / cells[a];
      if (d[a] == 0.0) {
        if (o[a] < u.lo[a] || o[a] > u.hi[a])
          return;
        continue;
      }
      double ta = (u.lo[a] - o[a]) / d[a], tb = (u.hi[a] - o[a]) / d[a];
      if (ta > tb)
        std::swap(ta, tb);
      t0 = std::max(t0, ta);
      t1 = std::min(t1, tb);
    }
    if (!(t1 > t0))
      return;
    int c[3], step[3];
    double next[3], delta[3];
    for (int a = 0; a < 3; ++a) {
      const double x = (o[a] + d[a] * (t0 + 1e-9 * (t1 - t0)) - u.lo[a]) / size[a];
      c[a] = std::clamp(static_cast<int>(std::floor(x)), 0, cells[a] - 1);
      step[a] = d[a] > 0 ? 1 : -1;
      delta[a] = d[a] != 0.0 ? size[a] / std::abs(d[a]) : INF;
      next[a] = d[a] != 0.0 ? (u.lo[a] + (c[a] + (d[a] > 0 ? 1 : 0)) * size[a] - o[a]) / d[a] : INF;
    }
    double t = t0;
    while (t < t1) {
      const int a = next[0] < next[1] ? (next[0] < next[2] ? 0 : 2) : (next[1] < next[2] ? 1 : 2);
      const double te = std::min(next[a], t1);
      if (te > t && u.unseen[static_cast<size_t>((c[2] * cells[1] + c[1]) * cells[0] + c[0])])
        row.space[static_cast<size_t>((c[2] / m * u.n[1] + c[1] / m) * u.n[0] + c[0] / m)] += (te - t) * beta;
      t = te;
      c[a] += step[a];
      next[a] += delta[a];
      if (c[a] < 0 || c[a] >= cells[a])
        break;
    }
  }

  // Follows a BSDF-sampled ray to where its light comes from. MIS weights
  // against n_l light samples of the previous vertex (pdf p_b, n_b samples).
  // Returns true if it hit geometry in front of everything captured.
  bool follow(const ray &r, const color &beta, const point3 &prev, const vec3 &receiver_n,
              double p_b, bool delta, double n_b, double n_l, hit_record &rec) {
    const bool hit = scene.hit(r, t_min, INF, rec);
    const double t_max = hit ? rec.t : INF;
    const double opacity = scene.field->compose(r, start(r), t_max, terms);
    if (opacity > kOpaque) {
      double half = 0.0, seen_to = 0.0; // the surface: where half the opacity is reached
      for (const auto &t : terms) {
        if (half < 0.5 * opacity)
          seen_to = t.t;
        half += t.weight;
        double w = 1.0;
        if (!delta && n_l > 0.0) {
          const double p_l = scene.field->emission_pdf(t.index, prev, r.direction(), receiver_n);
          w = sampling::power_heuristic(n_b * p_b, n_l * p_l);
        }
        add_term(t.index, beta * (w * t.weight / opacity), r.direction());
      }
      add_space(r, seen_to, beta);
      return false;
    }
    if (hit) {
      add_space(r, rec.t, beta);
      return true;
    }
    double t_exit = 0.0;
    const int patch = u.exit_patch(r, t_exit);
    if (patch >= 0) {
      row.hull[static_cast<size_t>(patch)] += beta;
      add_space(r, t_exit, beta);
    } else {
      row.lost += luminance(beta);
    }
    return false;
  }

  // Light samples toward Gaussians.
  void light_samples(const hit_record &rec, const material *mat, const vec3 &wo, const color &beta,
                     const vec3 &receiver_n, int n_l, double n_b) {
    for (int k = 0; k < n_l; ++k) {
      const double us = random_double();
      const double v[4] = {random_double(), random_double(), random_double(), random_double()};
      light_sample ls;
      if (!scene.field->sample_emission(rec.p, receiver_n, us, v, ls))
        continue;
      const double cos_i = abs_dot(ls.wi, rec.normal);
      const color f = mat->eval(rec, wo, ls.wi) * cos_i;
      if (is_black(f))
        continue;
      const ray r(rec.p + (dot(ls.wi, rec.normal) > 0.0 ? eps : -eps) * rec.normal, ls.wi);
      hit_record block;
      const double t_max = scene.hit(r, t_min, INF, block) ? block.t : INF;
      const double opacity = scene.field->compose(r, start(r), t_max, terms);
      if (!(opacity > kOpaque))
        continue;
      for (const auto &t : terms)
        if (t.index == ls.field_index) {
          const double w = sampling::power_heuristic(n_l * ls.pdf, n_b * mat->pdf(rec, wo, ls.wi));
          add_term(t.index, beta * f * (w * t.weight / opacity / ls.pdf / n_l), ls.wi);
          break;
        }
    }
  }
};

} // namespace

void unknown_light::prepare() {
  for (int a = 0; a < 3; ++a)
    n[a] = std::max(1, static_cast<int>(std::lround((hi[a] - lo[a]) / cell)));
  patches = 0;
  for (int f = 0; f < 6; ++f) {
    const int a = f / 2;
    face_offset[f] = patches;
    patches += n[(a + 1) % 3] * n[(a + 2) % 3];
  }
  voxels = n[0] * n[1] * n[2];
}

int unknown_light::exit_patch(const ray &r, double &t_exit) const {
  double t0 = 0.0, t1 = INF;
  int face = -1;
  for (int a = 0; a < 3; ++a) {
    const double o = r.origin()[a], d = r.direction()[a];
    if (d == 0.0) {
      if (o < lo[a] || o > hi[a])
        return -1;
      continue;
    }
    double ta = (lo[a] - o) / d, tb = (hi[a] - o) / d;
    if (ta > tb)
      std::swap(ta, tb);
    t0 = std::max(t0, ta);
    if (tb < t1) {
      t1 = tb;
      face = 2 * a + (d > 0 ? 1 : 0);
    }
  }
  if (face < 0 || t0 > t1)
    return -1;
  t_exit = t1;
  const point3 p = r.at(t1);
  const int a = face / 2, b = (a + 1) % 3, c = (a + 2) % 3;
  const auto cell_of = [&](int k) {
    return std::clamp(static_cast<int>((p[k] - lo[k]) / (hi[k] - lo[k]) * n[k]), 0, n[k] - 1);
  };
  return face_offset[face] + cell_of(c) * n[b] + cell_of(b);
}

void unknown_light::patch_geometry(int patch, point3 &center, vec3 &normal, double &area) const {
  int face = 5;
  while (patch < face_offset[face])
    --face;
  const int a = face / 2, b = (a + 1) % 3, c = (a + 2) % 3;
  const int k = patch - face_offset[face];
  const double sb = (hi[b] - lo[b]) / n[b], sc = (hi[c] - lo[c]) / n[c];
  center[a] = face % 2 ? hi[a] : lo[a];
  center[b] = lo[b] + (k % n[b] + 0.5) * sb;
  center[c] = lo[c] + (k / n[b] + 0.5) * sc;
  normal = vec3(0, 0, 0);
  normal[a] = face % 2 ? -1.0 : 1.0;
  area = sb * sc;
}

void light_row::resize(const unknown_light &u) {
  hull.assign(static_cast<size_t>(u.patches), color(0, 0, 0));
  space.assign(u.unseen.empty() ? 0 : static_cast<size_t>(u.voxels), color(0, 0, 0));
  clipped.assign(static_cast<size_t>(u.clusters), color(0, 0, 0));
}

void light_row::scale(double s) {
  known *= s;
  for (auto *v : {&hull, &space, &clipped})
    for (color &c : *v)
      c *= s;
  lost *= s;
}

void gather_receiver(const world &scene, const unknown_light &u, const point3 &p, const vec3 &n,
                     const transport_settings &s, light_row &row) {
  static const lambertian white(color(1, 1, 1));
  tracer t(scene, u, row);
  t.clear = s.clear;
  hit_record rec;
  rec.p = p;
  rec.normal = n;
  rec.mat_ptr = &white;
  const vec3 wo = n;
  onb frame;
  frame.build_from_w(n);
  const int nb = s.bsdf_samples;
  const double nl = s.light_samples;
  // A shifted Hammersley set, cosine-distributed: responses to patches and
  // voxels are areas on this set, where stratification helps most.
  const double s1 = random_double(), s2 = random_double();
  for (int k = 0; k < nb; ++k) {
    double a = (k + 0.5) / nb + s1, b = 0.0, f = 0.5;
    for (unsigned m = static_cast<unsigned>(k); m; m >>= 1, f *= 0.5)
      b += (m & 1u) * f;
    b += s2;
    a -= std::floor(a);
    b -= std::floor(b);
    const double r = std::sqrt(a), phi = 2.0 * PI * b, z = std::sqrt(std::max(0.0, 1.0 - a));
    if (!(z > 0.0))
      continue;
    const vec3 d = unit_vector(frame.local(r * std::cos(phi), r * std::sin(phi), z));
    hit_record next;
    t.follow(ray(p + t.eps * n, d), color(1, 1, 1) / nb, p, n, z / PI, false, nb, nl, next);
  }
  t.light_samples(rec, &white, wo, color(1, 1, 1), n, s.light_samples, nb);
  row.weight += 1.0;
}

bool gather_camera(const world &scene, const unknown_light &u, const ray &camera_ray,
                   const transport_settings &s, light_row &row) {
  tracer t(scene, u, row);
  t.clear = s.clear;
  ray r(camera_ray.origin(), unit_vector(camera_ray.direction()));
  hit_record rec;
  if (!scene.hit(r, t.t_min, INF, rec) ||
      (!s.through && scene.field->compose(r, t.t_min, rec.t, t.terms) > kOpaque))
    return false;
  color beta(1, 1, 1);
  for (int depth = 0; depth < s.max_depth; ++depth) {
    const material *mat = rec.mat_ptr;
    const vec3 wo = -r.direction();
    const vec3 receiver_n = mat->transmits() ? vec3(0, 0, 0) : rec.normal;
    const bool smooth = mat->has_smooth_lobes();
    if (smooth)
      t.light_samples(rec, mat, wo, beta, receiver_n, 1, 1.0);
    bsdf_sample bs;
    const double uc = random_double(), u1 = random_double(), u2 = random_double();
    if (!mat->sample(rec, wo, uc, u1, u2, bs) || is_black(bs.weight) || !is_finite(bs.weight))
      break;
    beta *= bs.weight;
    if (depth >= 2) {
      const double q = std::max(0.05, 1.0 - max_component(beta));
      if (random_double() < q)
        break;
      beta /= 1.0 - q;
    }
    const point3 from = rec.p;
    r = ray(rec.p + (dot(bs.wi, rec.normal) > 0.0 ? t.eps : -t.eps) * rec.normal, bs.wi);
    hit_record next;
    if (!t.follow(r, beta, from, receiver_n, bs.pdf, bs.is_delta, 1.0, smooth ? 1.0 : 0.0, next))
      break;
    rec = next;
  }
  row.weight += 1.0;
  return true;
}

double photograph(const world &scene, const ray &camera_ray, color &radiance, double &distance) {
  const ray r(camera_ray.origin(), unit_vector(camera_ray.direction()));
  static thread_local std::vector<gaussian_field::term> terms;
  const double opacity = scene.field->compose(r, 1e-4, INF, terms);
  radiance = color(0, 0, 0);
  distance = 0.0;
  double before = 0.0;
  for (const auto &t : terms) {
    radiance += t.weight * scene.field->radiance_toward(t.index, r.direction());
    if (before < 0.5 * opacity)
      distance = t.t;
    before += t.weight;
  }
  if (opacity > 0.0)
    radiance /= opacity;
  return opacity;
}

namespace {

// An object, if the room alone has nothing as close.
bool is_object(const world &without, const ray &r, const hit_record &h, double t_min) {
  hit_record behind;
  return !without.hit(r, t_min, INF, behind) || h.t < behind.t * (1.0 - 1e-7);
}

// Light leaving `rec` on an object against the direction of r.
void reference_light(const world &with, const world &without, ray r, hit_record rec, int max_depth, color &sum) {
  const double eps = with.rayEpsilon(), t_min = 0.1 * eps;
  color beta(1, 1, 1);
  for (int depth = 0; depth < max_depth; ++depth) {
    const material *mat = rec.mat_ptr;
    const vec3 wo = -r.direction();
    if (with.lightSampler && mat->has_smooth_lobes()) {
      double pmf = 0.0;
      const light *l = with.lightSampler->sample(rec.p, rec.normal, random_double(), pmf);
      const double u1 = random_double(), u2 = random_double();
      light_sample ls;
      if (l && pmf > 0.0 && l->sample_li(rec.p, u1, u2, ls) && !is_black(ls.li)) {
        const color f = mat->eval(rec, wo, ls.wi) * abs_dot(ls.wi, rec.normal);
        const point3 o = rec.p + (dot(ls.wi, rec.normal) > 0.0 ? eps : -eps) * rec.normal;
        const ray s(o, ls.wi);
        const double t_max = std::isinf(ls.dist) ? INF : ls.dist * (1.0 - 1e-6);
        if (!is_black(f) && !with.hit_any(s, t_min, t_max)) {
          const double w = ls.is_delta ? 1.0 : sampling::power_heuristic(pmf * ls.pdf, mat->pdf(rec, wo, ls.wi));
          sum += beta * f * ls.li * (w / (pmf * ls.pdf));
        }
      }
    }
    bsdf_sample bs;
    const double uc = random_double(), u1 = random_double(), u2 = random_double();
    if (!mat->sample(rec, wo, uc, u1, u2, bs) || is_black(bs.weight) || !is_finite(bs.weight))
      break;
    beta *= bs.weight;
    const point3 from = rec.p;
    const vec3 n = rec.normal;
    r = ray(rec.p + (dot(bs.wi, rec.normal) > 0.0 ? eps : -eps) * rec.normal, bs.wi);
    hit_record next;
    if (!with.hit(r, t_min, INF, next))
      break;
    if (is_object(without, r, next, t_min)) {
      rec = next;
      continue;
    }
    // The room, as if the objects were not there: emission, weighted against
    // light sampling at the previous vertex, and everything it reflects.
    if (next.mat_ptr->is_emissive()) {
      double w = 1.0;
      if (!bs.is_delta && next.area_light)
        w = sampling::power_heuristic(bs.pdf, with.lightSampler->pmf(from, n, next.area_light) *
                                                  next.area_light->pdf_li(from, r.direction(), &next));
      sum += beta * next.mat_ptr->emitted(next, -r.direction()) * w;
    }
    path_tracer_settings ps;
    ps.max_depth = 12;
    ps.skip_first_emission = true;
    sum += beta * trace_path(r, without, ps);
    break;
  }
}

} // namespace

bool reference_camera(const world &with, const world &without, const ray &camera_ray, int max_depth,
                      color &sum) {
  const double t_min = 0.1 * with.rayEpsilon();
  const ray r(camera_ray.origin(), unit_vector(camera_ray.direction()));
  hit_record rec;
  if (!with.hit(r, t_min, INF, rec) || !is_object(without, r, rec, t_min))
    return false;
  reference_light(with, without, r, rec, max_depth, sum);
  return true;
}

void reference_receiver(const world &room, const point3 &p, const vec3 &n, color &sum) {
  static const lambertian white(color(1, 1, 1));
  hit_record rec;
  rec.p = p;
  rec.normal = n;
  rec.mat_ptr = &white;
  reference_light(room, room, ray(p + n, -n), rec, 1, sum);
}
