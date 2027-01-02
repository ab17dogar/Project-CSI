// Itemized light transport: every ray is accounted for once, the known part
// equals the path tracer's radiance, and responses predict what a renderer
// shows when the unknown light is switched on.
#include "test_framework.h"
#include "test_helpers.h"

#include "engine/gaussian_field.h"
#include "engine/emissive.h"
#include "engine/lambertian.h"
#include "engine/metal.h"
#include "engine/pbr_material.h"
#include "engine/quad.h"
#include "engine/sphere.h"
#include "engine/transport.h"

#include <cmath>
#include <memory>
#include <vector>

namespace {

constexpr double kC0 = 0.28209479177387814;

std::vector<float> constant_sh(const color &c) {
  return {static_cast<float>((c.x() - 0.5) / kC0), static_cast<float>((c.y() - 0.5) / kC0),
          static_cast<float>((c.z() - 0.5) / kC0)};
}

// A captured wall: flat, overlapping Gaussians on the rectangle spanned from
// corner by a * i + b * j, facing `axis`. radiance(p) per Gaussian; none
// where it is negative.
template <class F>
void add_wall(gaussian_field &f, const point3 &corner, const vec3 &a, const vec3 &b, int axis,
              F &&radiance) {
  const double step = 0.1;
  const int na = static_cast<int>(std::lround(a.length() / step)), nb = static_cast<int>(std::lround(b.length() / step));
  vec3 s(0.07, 0.07, 0.07);
  s[axis] = 0.002;
  const double q[4] = {1, 0, 0, 0};
  for (int i = 0; i < na; ++i)
    for (int j = 0; j < nb; ++j) {
      const point3 p = corner + a * ((i + 0.5) / na) + b * ((j + 0.5) / nb);
      const color c = radiance(p);
      if (c.x() >= 0.0)
        f.add(p, s, q, 0.98, constant_sh(c).data(), 0);
    }
}

// A 4 x 3 x 4 room of which only the floor, one wall and a lamp patch on the
// ceiling were captured.
struct partial_room {
  std::shared_ptr<gaussian_field> f = std::make_shared<gaussian_field>();
  unknown_light u;
  size_t lamp_first = 0, lamp_count = 0;
  explicit partial_room(double lamp) {
    add_wall(*f, point3(-2, 0, -2), vec3(4, 0, 0), vec3(0, 0, 4), 1,
             [](const point3 &p) { return color(0.2 + 0.05 * p.x(), 0.2, 0.1); });
    add_wall(*f, point3(-2, 0, -2), vec3(4, 0, 0), vec3(0, 3, 0), 2,
             [](const point3 &) { return color(0.4, 0.5, 0.6); });
    lamp_first = f->size();
    add_wall(*f, point3(0.5, 3, 0.5), vec3(0.5, 0, 0), vec3(0, 0, 0.5), 1,
             [&](const point3 &) { return color(lamp, lamp, lamp); });
    lamp_count = f->size() - lamp_first;
    f->build();
    f->set_light_coverage(1.0, 0.0);
    u.lo = point3(-2.01, -0.01, -2.01);
    u.hi = point3(2.01, 3.01, 2.01);
    u.cell = 0.5;
    u.prepare();
  }
};

double total(const std::vector<color> &v) {
  double s = 0;
  for (const color &c : v)
    s += c[0];
  return s;
}

} // namespace

TEST(transport_hull_patches_are_consistent) {
  unknown_light u;
  u.lo = point3(-1, 0, -2);
  u.hi = point3(2, 2.5, 1);
  u.cell = 0.4;
  u.prepare();
  seed_thread_rng(5, 5);
  double area = 0.0;
  for (int j = 0; j < u.patches; ++j) {
    point3 c;
    vec3 n;
    double a;
    u.patch_geometry(j, c, n, a);
    area += a;
    double t;
    const point3 o(0.3, 1.1, -0.2);
    CHECK(u.exit_patch(ray(o, unit_vector(c - o)), t) == j, "a ray to a patch's center exits there");
    CHECK_NEAR(t, (c - o).length(), 1e-9, "at its distance");
    CHECK(dot(n, o - c) > 0, "patches face inward");
  }
  CHECK_NEAR(area, 2 * (3 * 2.5 + 3 * 3 + 2.5 * 3), 1e-9, "patches tile the box");
  double t;
  CHECK(u.exit_patch(ray(point3(5, 5, 5), vec3(1, 0, 0)), t) < 0, "rays that miss the box have no patch");
}

// White furnace, itemized: a receiver's responses to a unit of everything sum
// to 1, whatever the split between known, clipped and unseen.
TEST(transport_accounts_for_every_direction) {
  partial_room room(5.0);
  auto w = th::make_world(1);
  w->field = room.f;
  w->prepare();
  room.u.cluster.assign(room.f->size(), -1);
  room.u.clipped_share.assign(room.f->size(), 0.0f);
  room.u.clusters = 1;
  for (size_t i = 0; i < room.f->size(); ++i) { // every Gaussian "clips": counts the known directions
    room.u.cluster[i] = 0;
    room.u.clipped_share[i] = 1.0f;
  }
  transport_settings s;
  s.bsdf_samples = 4096;
  s.light_samples = 256;
  const point3 points[] = {point3(0, 0.02, 0), point3(1.3, 0.02, -1.2), point3(-1, 1.2, -1.98)};
  const vec3 normals[] = {vec3(0, 1, 0), vec3(0, 1, 0), vec3(0, 0, 1)};
  for (int k = 0; k < 3; ++k) {
    seed_thread_rng(static_cast<uint64_t>(k), 3);
    light_row row;
    row.resize(room.u);
    gather_receiver(*w, room.u, points[k], normals[k], s, row);
    CHECK_NEAR(row.clipped[0][0] + total(row.hull) + row.lost, 1.0, 0.02, "known + unseen directions");
    CHECK(row.lost < 1e-9, "nothing leaves without meeting the hull");
    CHECK(total(row.hull) > 0.2 && row.clipped[0][0] > 0.05, "both kinds matter here");
  }
}

// The response to a patch is its form factor.
TEST(transport_response_matches_form_factors) {
  partial_room room(0.3);
  auto w = th::make_world(1);
  w->field = room.f;
  w->prepare();
  transport_settings s;
  s.bsdf_samples = 65536;
  s.light_samples = 16;
  const point3 x(0.2, 0.02, 0.4);
  seed_thread_rng(9, 1);
  light_row row;
  row.resize(room.u);
  gather_receiver(*w, room.u, x, vec3(0, 1, 0), s, row);
  int checked = 0;
  for (int j = 0; j < room.u.patches; ++j) {
    point3 c;
    vec3 n;
    double area;
    room.u.patch_geometry(j, c, n, area);
    if (n.y() != -1.0 || (std::abs(c.x() - 0.75) < 0.6 && std::abs(c.z() - 0.75) < 0.6))
      continue; // ceiling patches away from the captured lamp
    // Integral of cos cos / (pi r^2) over the patch, by midpoints.
    double F = 0;
    const int m = 20;
    for (int a = 0; a < m; ++a)
      for (int b = 0; b < m; ++b) {
        const vec3 d = c + vec3(((a + 0.5) / m - 0.5) * 4.02 / room.u.n[0], 0, ((b + 0.5) / m - 0.5) * 4.02 / room.u.n[2]) - x;
        F += d.y() * d.y() / (PI * d.length_squared() * d.length_squared()) * area / (m * m);
      }
    CHECK_NEAR(row.hull[static_cast<size_t>(j)][0], F, 0.12 * F + 2e-4, "form factor of patch " << j);
    ++checked;
  }
  CHECK(checked > 30, "patches checked: " << checked);
}

TEST(transport_receiver_among_the_bumps_it_stands_on) {
  // The same room with a smooth and with a rough floor around the receiver, half of a folded sheet that stands there.
  partial_room smooth(60.0), rough(60.0);
  add_wall(*rough.f, point3(-0.3, 0.05, 0.1), vec3(0.6, 0, 0), vec3(0, 0, 0.6), 1,
           [](const point3 &) { return color(0.2, 0.2, 0.1); });
  rough.f->build();
  rough.f->set_light_coverage(1.0, 0.0);
  const auto known = [](const partial_room &room, double clear) {
    auto w = th::make_world(1);
    w->field = room.f;
    w->prepare();
    transport_settings s;
    s.bsdf_samples = 16384;
    s.light_samples = 1024;
    s.clear = clear;
    seed_thread_rng(5, 1);
    light_row row;
    row.resize(room.u);
    gather_receiver(*w, room.u, point3(0.0, 0.03, 0.4), unit_vector(vec3(0, 1, -1)), s, row);
    return std::pair<double, double>(row.known[0], total(row.hull));
  };
  const auto truth = known(smooth, -1e30), blocked = known(rough, -1e30), clear = known(rough, 0.08);
  CHECK(blocked.first < 0.7 * truth.first, "the bumps hide the lamp: " << blocked.first << " of " << truth.first);
  CHECK_NEAR(clear.first, truth.first, 0.02 * truth.first, "known light of a receiver clear of the bumps");
  CHECK_NEAR(clear.second, truth.second, 0.02, "its response to unseen surfaces");
  const auto same = known(smooth, 0.0);
  CHECK(same.first == truth.first, "nothing changes for a receiver above the surface");
  // An object in the same place, seen through the bumps: a white piece of paper.
  const point3 p(0.0, 0.03, 0.4);
  const vec3 n = unit_vector(vec3(0, 1, -1)), side(0.02, 0, 0), rise = 0.02 * cross(n, vec3(1, 0, 0));
  auto w = th::make_world(4);
  w->field = rough.f;
  w->objects.push_back(std::make_shared<quad>(p - 0.5 * side - 0.5 * rise, side, rise, std::make_shared<lambertian>(color(1, 1, 1))));
  w->prepare();
  const auto seen = [&](double height) {
    transport_settings s;
    s.through = true;
    s.clear = height;
    light_row row;
    row.resize(rough.u);
    for (int i = 0; i < 40000; ++i) {
      seed_thread_rng(static_cast<uint64_t>(i), 6, 1);
      CHECK(gather_camera(*w, rough.u, ray(p + 0.5 * n, -n), s, row), "the camera sees the paper");
    }
    row.scale(1.0 / row.weight);
    return row.known[0];
  };
  CHECK_NEAR(seen(-1e30), blocked.first, 0.04 * truth.first, "the bumps hide the lamp from it, too");
  CHECK_NEAR(seen(0.08), truth.first, 0.03 * truth.first, "known light of an object clear of the bumps");
}

// Known light equals the path tracer's, for a diffuse, a glossy and a metal
// object in a capture; and the itemized model predicts the image after the
// unknown light is switched on.
TEST(transport_predicts_rendered_objects) {
  const std::shared_ptr<material> mats[] = {
      std::make_shared<lambertian>(color(0.6, 0.4, 0.2)),
      std::make_shared<pbr_material>(color(0.7, 0.7, 0.7), 0.0f, 0.35f),
      std::make_shared<pbr_material>(color(0.9, 0.7, 0.4), 1.0f, 0.25f)};
  const double lamp = 1.0, excess = 11.0, unseen = 0.8;
  int which = 0;
  for (const auto &m : mats) {
    partial_room dim(lamp), bright(lamp + excess);
    dim.u.cluster.assign(dim.f->size(), -1);
    dim.u.clipped_share.assign(dim.f->size(), 0.0f);
    dim.u.clusters = 1;
    for (size_t i = dim.lamp_first; i < dim.lamp_first + dim.lamp_count; ++i) {
      dim.u.cluster[i] = 0;
      dim.u.clipped_share[i] = 1.0f;
    }
    // The rest of the room, now captured too, with radiance `unseen`.
    const auto all = [&](const point3 &) { return color(unseen, unseen, unseen); };
    add_wall(*bright.f, point3(-2, 0, 2), vec3(4, 0, 0), vec3(0, 3, 0), 2, all);
    add_wall(*bright.f, point3(-2, 0, -2), vec3(0, 3, 0), vec3(0, 0, 4), 0, all);
    add_wall(*bright.f, point3(2, 0, -2), vec3(0, 3, 0), vec3(0, 0, 4), 0, all);
    add_wall(*bright.f, point3(-2, 3, -2), vec3(4, 0, 0), vec3(0, 0, 4), 1,
             [&](const point3 &p) { // around the lamp, which is there already
               const bool on = p.x() > 0.5 && p.x() < 1.0 && p.z() > 0.5 && p.z() < 1.0;
               return on ? color(-1, -1, -1) : color(unseen, unseen, unseen);
             });
    bright.f->build();
    bright.f->set_light_coverage(1.0, 0.0);
    const auto world_of = [&](std::shared_ptr<gaussian_field> f) {
      auto w = th::make_world(4);
      w->field = f;
      w->objects.push_back(std::make_shared<sphere>(point3(0, 0.6, 0), 0.4, m));
      w->prepare();
      return w;
    };
    const auto wd = world_of(dim.f), wb = world_of(bright.f);
    const ray r(point3(0.25, 1.4, 1.6), vec3(-0.16, -0.62, -1.6));
    transport_settings s;
    light_row row;
    row.resize(dim.u);
    const int n = 60000;
    for (int i = 0; i < n; ++i) {
      seed_thread_rng(static_cast<uint64_t>(i), 1, 7);
      CHECK(gather_camera(*wd, dim.u, r, s, row), "the ray sees the object");
      if (tf::current_test_failed())
        return;
    }
    row.scale(1.0 / row.weight);
    // Same geometry, the lamp unclipped: the prediction is exact but for noise.
    {
      partial_room lit(lamp + excess);
      const auto wl = world_of(lit.f);
      light_row truth;
      truth.resize(dim.u);
      for (int i = 0; i < n; ++i) {
        seed_thread_rng(static_cast<uint64_t>(i), 2, 7);
        gather_camera(*wl, lit.u, r, s, truth);
      }
      truth.scale(1.0 / truth.weight);
      for (int k = 0; k < 3; ++k)
        CHECK_NEAR(row.known[k] + excess * row.clipped[0][k], truth.known[k], 0.02 * truth.known[k],
                   "unclipped lamp, material " << which << " channel " << k);
    }
    path_tracer_settings ps;
    ps.max_depth = 4;
    const th::estimate before = th::estimate_radiance(*wd, r, ps, n), after = th::estimate_radiance(*wb, r, ps, n);
    for (int k = 0; k < 3; ++k) {
      // Gaussians leak a few percent, which the path tracer counts as black.
      CHECK_NEAR(row.known[k], before.mean[k], 0.05 * before.mean[k] + 4 * before.std_error[k],
                 "known light, material " << which << " channel " << k);
      const double predicted = row.known[k] + excess * row.clipped[0][k] +
                               unseen * [&] { double t = 0; for (const color &c : row.hull) t += c[k]; return t; }();
      // 8%: the leak, and the captured lamp's soft edge, which itemized
      // transport cuts at half opacity and the full room blends with its
      // surroundings.
      CHECK_NEAR(predicted, after.mean[k], 0.08 * after.mean[k] + 4 * after.std_error[k],
                 "with the unknown light on, material " << which << " channel " << k);
      CHECK(after.mean[k] > 1.5 * before.mean[k], "the unknown light matters");
    }
    ++which;
  }
}

// An object that sinks into a captured surface is hidden there, unless the
// camera may look through. Where nothing hides it, that changes nothing.
TEST(transport_camera_can_look_through) {
  const partial_room room(4.0);
  auto w = th::make_world(4);
  w->field = room.f;
  w->objects.push_back(std::make_shared<sphere>(point3(0, 0.3, 0), 0.4, std::make_shared<lambertian>(color(0.5, 0.5, 0.5))));
  w->prepare();
  const point3 eye(1.5, 0.3, 0.0);
  const ray below(eye, point3(0.194, -0.05, 0.0) - eye), above(eye, point3(0.3, 0.5, 0.0) - eye);
  transport_settings s, through;
  through.through = true;
  light_row row[4];
  for (light_row &r : row)
    r.resize(room.u);
  for (int i = 0; i < 200; ++i) {
    int k = 0;
    for (const ray *r : {&below, &above})
      for (const transport_settings *o : {&s, &through}) {
        seed_thread_rng(static_cast<uint64_t>(i), 3, 7);
        const bool seen = gather_camera(*w, room.u, *r, *o, row[k]);
        CHECK(seen == (k != 0), "ray " << k << " is " << (seen ? "seen" : "hidden"));
        ++k;
      }
  }
  CHECK(row[0].weight == 0.0 && row[1].weight == 200.0, "the hidden part counts only with the option");
  CHECK(row[1].known[1] + total(row[1].hull) > 0.0, "light reaches it");
  for (int k = 0; k < 3; ++k)
    CHECK_NEAR(row[2].known[k], row[3].known[k], 1e-12, "a visible part looks the same, channel " << k);
}

// Unseen space: a small lamp hanging in a voxel, predicted from the voxel's
// response, for receivers around it.
TEST(transport_unseen_space_predicts_a_hanging_lamp) {
  partial_room room(0.3);
  auto w = th::make_world(1);
  w->field = room.f;
  w->prepare();
  room.u.unseen.assign(static_cast<size_t>(room.u.voxels), 1);
  transport_settings s;
  s.bsdf_samples = 65536;
  s.light_samples = 16;
  // Voxel (4, 4, 5): its center, and a sphere of radius 0.1 with radiance 50.
  const int c[3] = {4, 4, 5};
  point3 p;
  for (int a = 0; a < 3; ++a)
    p[a] = room.u.lo[a] + (c[a] + 0.5) * (room.u.hi[a] - room.u.lo[a]) / room.u.n[a];
  const size_t v = static_cast<size_t>((c[2] * room.u.n[1] + c[1]) * room.u.n[0] + c[0]);
  double size = 1.0;
  for (int a = 0; a < 3; ++a)
    size *= (room.u.hi[a] - room.u.lo[a]) / room.u.n[a];
  // Same intensity: sphere pi r^2 L; emitting volume, epsilon * V.
  const double L = 50.0, radius = 0.1, epsilon = PI * radius * radius * L / size;
  const point3 points[] = {point3(0, 0.02, 0), point3(-1.4, 0.02, 1.0), point3(-0.8, 1.2, -1.98)};
  const vec3 normals[] = {vec3(0, 1, 0), vec3(0, 1, 0), vec3(0, 0, 1)};
  for (int k = 0; k < 3; ++k) {
    seed_thread_rng(static_cast<uint64_t>(k), 11);
    light_row row;
    row.resize(room.u);
    gather_receiver(*w, room.u, points[k], normals[k], s, row);
    const vec3 d = p - points[k];
    const double exact = radius * radius * L * dot(unit_vector(d), normals[k]) / d.length_squared();
    CHECK_NEAR(row.space[v][0] * epsilon, exact, 0.06 * exact, "a hanging lamp seen from receiver " << k);
  }
}

// The reference: with an object too small to change the room it equals path
// tracing; with a large one, only the object's effect on the room is missing.
TEST(transport_reference_is_first_order_insertion) {
  const auto white = std::make_shared<lambertian>(color(0.7, 0.7, 0.7));
  const auto lamp = std::make_shared<emissive>(color(12, 10, 8), 1.0);
  const auto room = [&](std::shared_ptr<hittable> object) {
    auto w = th::make_world(12);
    const auto wall = [&](point3 q, vec3 a, vec3 b, std::shared_ptr<material> m) {
      w->objects.push_back(std::make_shared<quad>(q, a, b, m));
    };
    wall(point3(-1, 0, -1), vec3(0, 0, 2), vec3(2, 0, 0), white);
    wall(point3(-1, 2, -1), vec3(2, 0, 0), vec3(0, 0, 2), white);
    wall(point3(-1, 0, -1), vec3(2, 0, 0), vec3(0, 2, 0), white);
    wall(point3(-1, 0, -1), vec3(0, 2, 0), vec3(0, 0, 2), white);
    wall(point3(1, 0, -1), vec3(0, 0, 2), vec3(0, 2, 0), white);
    wall(point3(-0.3, 1.98, -0.3), vec3(0.6, 0, 0), vec3(0, 0, 0.6), lamp);
    if (object)
      w->objects.push_back(object);
    w->prepare();
    return w;
  };
  const auto plastic = std::make_shared<pbr_material>(color(0.6, 0.5, 0.4), 0.0f, 0.3f);
  const auto empty = room(nullptr);
  for (const double radius : {0.01, 0.45}) {
    const auto with = room(std::make_shared<sphere>(point3(0, 0.5, 0), radius, plastic));
    // The large sphere is seen low, where it faces the floor it shadows.
    const ray r(point3(0.1 * radius, 0.5 + (radius < 0.1 ? 0.2 : -0.8) * radius, 2.5), vec3(0, 0, -1));
    const int n = 120000;
    double m = 0, m2 = 0;
    for (int i = 0; i < n; ++i) {
      seed_thread_rng(static_cast<uint64_t>(i), 3, 1);
      color L(0, 0, 0);
      CHECK(reference_camera(*with, *empty, r, 8, L), "the ray meets the object");
      if (tf::current_test_failed())
        return;
      const double d = L[1] - m;
      m += d / (i + 1);
      m2 += d * (L[1] - m);
    }
    const double se = std::sqrt(m2 / (n - 1.0) / n);
    path_tracer_settings ps;
    ps.max_depth = 12;
    const th::estimate full = th::estimate_radiance(*with, r, ps, n);
    if (radius < 0.1)
      CHECK_NEAR(m, full.mean[1], 4.5 * std::hypot(se, full.std_error[1]) + 0.004 * m, "a tiny object");
    else
      CHECK(m > full.mean[1] + 5 * std::hypot(se, full.std_error[1]),
            "a large object darkens the floor below it (" << m << " against " << full.mean[1] << ")");
  }
}

// Unseen space on a grid finer than the voxels: the same response if all of a
// voxel is unseen, and only the unseen part of it otherwise.
TEST(transport_unseen_space_on_a_finer_grid) {
  partial_room room(1.0);
  auto w = th::make_world(1);
  w->field = room.f;
  w->prepare();
  transport_settings s;
  s.bsdf_samples = 8192;
  s.light_samples = 0;
  const auto response = [&](int refine, const auto &hidden) {
    unknown_light u = room.u;
    u.refine = refine;
    const int c[3] = {u.n[0] * refine, u.n[1] * refine, u.n[2] * refine};
    for (int z = 0; z < c[2]; ++z)
      for (int y = 0; y < c[1]; ++y)
        for (int x = 0; x < c[0]; ++x)
          u.unseen.push_back(hidden((y + 0.5) / refine));
    light_row row;
    row.resize(u);
    seed_thread_rng(5, 5);
    gather_receiver(*w, u, point3(0.1, 0.02, 0.2), vec3(0, 1, 0), s, row);
    return row.space;
  };
  const auto whole = response(1, [](double) { return 1; });
  const auto same = response(4, [](double) { return 1; });
  // Upper and lower halves of each voxel.
  const auto top = response(4, [](double y) { return y - std::floor(y) > 0.5; });
  const auto bottom = response(4, [](double y) { return y - std::floor(y) < 0.5; });
  double sum = 0;
  for (size_t v = 0; v < whole.size(); ++v) {
    CHECK_NEAR(same[v][0], whole[v][0], 1e-9 + 1e-6 * whole[v][0], "refining changes nothing by itself");
    CHECK_NEAR(top[v][0] + bottom[v][0], whole[v][0], 1e-9 + 1e-6 * whole[v][0], "two halves make a whole");
    CHECK(top[v][0] <= whole[v][0] + 1e-9, "a part answers less than the whole");
    sum += whole[v][0];
  }
  CHECK(sum > 0.5, "the space above the floor is crossed");
}

// The reference for a receiver: a white diffuse sphere, tiny, seen from above.
TEST(transport_reference_receiver_matches_a_white_object) {
  const auto room = [&](std::shared_ptr<hittable> object) {
    auto w = th::make_world(12);
    const auto grey = std::make_shared<lambertian>(color(0.6, 0.6, 0.6));
    w->objects.push_back(std::make_shared<quad>(point3(-2, 0, -2), vec3(0, 0, 4), vec3(4, 0, 0), grey));
    w->objects.push_back(std::make_shared<quad>(point3(-2, 0, -2), vec3(4, 0, 0), vec3(0, 3, 0), grey));
    w->objects.push_back(std::make_shared<quad>(point3(0.4, 2.0, 0.4), vec3(0.5, 0, 0), vec3(0, 0, 0.5),
                                                std::make_shared<emissive>(color(9, 9, 9), 1.0)));
    if (object)
      w->objects.push_back(object);
    w->prepare();
    return w;
  };
  const point3 c(0.1, 0.6, -0.2);
  const auto empty = room(nullptr);
  const auto with = room(std::make_shared<sphere>(c, 1e-3, std::make_shared<lambertian>(color(1, 1, 1))));
  const int n = 60000;
  color a(0, 0, 0), b(0, 0, 0);
  for (int i = 0; i < n; ++i) {
    seed_thread_rng(static_cast<uint64_t>(i), 4, 1);
    reference_receiver(*empty, c + vec3(0, 1e-3, 0), vec3(0, 1, 0), a);
    CHECK(reference_camera(*with, *empty, ray(c + vec3(0, 1, 0), vec3(0, -1, 0)), 8, b), "the ray meets the sphere");
  }
  CHECK(a[0] > 0.0, "some light arrives");
  CHECK_NEAR(a[0] / n, b[0] / n, 0.02 * a[0] / n, "the same light");
}

// A photo of the capture: the right wall, at the right distance, or nothing.
TEST(transport_photographs_the_capture) {
  partial_room room(3.0);
  auto w = th::make_world(1);
  w->field = room.f;
  w->prepare();
  color L;
  double t = 0;
  CHECK(photograph(*w, ray(point3(0.2, 1.0, 0.3), vec3(0, -2, 0)), L, t) > 0.9, "the floor is opaque");
  CHECK_NEAR(t, 1.0, 0.02, "distance along the unit direction, whatever the length given");
  CHECK(L[0] > 0.0 && L[0] < 1.0, "the floor's radiance, not the lamp's");
  CHECK(photograph(*w, ray(point3(0, 1.0, 0), vec3(1, 0, 0)), L, t) < 0.1, "no wall was captured there");
}
