// Itemized light transport inside a capture: known light and responses to
// clipped, unseen-surface and unseen-space light, for captured surfaces and for
// the pixels of inserted geometry. Used by benchmarks/light_bounds.py.
//
//   light_transport --field capture.xml --receivers r.f32 --hull LO HI --out P
//   light_transport --field capture.xml --scene with_objects.xml --rows rows.i32 ...
//
//   light_transport --reference room.xml --scene room_with_objects.xml --rows rows.i32 --spp N --out P
//
//   light_transport --photos cams.f32 --field field.xml --width W --height H --out P
//
// This one photographs a capture. cams: 12 floats per camera, its position,
// direction, and half extents of the image plane at distance 1 to the right
// and up. Writes P_photos.f32: r g b, distance, opacity per pixel.
//
// The --reference form writes what a perfect capture of the room would give for those
// pixels, or for --receivers (P_reference.f32, r g b per row).
//
// Inputs are raw little-endian arrays: receivers float32 (x y z nx ny nz),
// clusters int32 and shares float32 per Gaussian, unseen uint8 per cell
// (x fastest; K cells along each side of a voxel), rows int32 per pixel (top row first; -1: skip). With --through, the
// camera sees geometry that captured surfaces hide, such as an object that sinks into a thick table. With --clear Y, rays
// that go up from a receiver or from an object meet captured surfaces only above the height Y: it stands on one, among its
// bumps. Writes P_recv.f32 (per receiver: known r g b, lost, then one response per patch, voxel, cluster)
// and P_rows.f32 (per row: known r g b, lost, samples, then r g b per patch,
// voxel, cluster) and prints the sizes as JSON.
#include <atomic>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <string>
#include <thread>
#include <vector>

#include "engine/camera.h"
#include "engine/config.h"
#include "engine/factories/factory_methods.h"
#include "engine/gaussian_field.h"
#include "engine/transport.h"
#include "engine/world.h"
#include "util/logging.h"
#include "util/util.h"

namespace {

template <class T> std::vector<T> read_array(const std::string &path) {
  std::ifstream f(path, std::ios::binary | std::ios::ate);
  if (!f) {
    std::cerr << "cannot read " << path << "\n";
    std::exit(2);
  }
  std::vector<T> v(static_cast<size_t>(f.tellg()) / sizeof(T));
  f.seekg(0);
  f.read(reinterpret_cast<char *>(v.data()), static_cast<std::streamsize>(v.size() * sizeof(T)));
  return v;
}

void write_array(const std::string &path, const std::vector<float> &v) {
  std::ofstream f(path, std::ios::binary);
  f.write(reinterpret_cast<const char *>(v.data()), static_cast<std::streamsize>(v.size() * sizeof(float)));
}

template <class F> void parallel(size_t n, unsigned threads, F &&f) {
  std::atomic<size_t> next{0};
  std::vector<std::thread> pool;
  for (unsigned t = 0; t < threads; ++t)
    pool.emplace_back([&] {
      for (size_t i; (i = next.fetch_add(1)) < n;)
        f(i);
    });
  for (auto &t : pool)
    t.join();
}

} // namespace

int main(int argc, char **argv) {
  std::string photos, reference_path, field_path, scene_path, receivers, clusters, shares, unseen, rows_path, out;
  unknown_light u;
  transport_settings s;
  s.bsdf_samples = 4096;
  s.light_samples = 256;
  int spp = 256, width = 160, height = 120;
  unsigned threads = std::thread::hardware_concurrency();
  uint64_t seed = 1;
  double boost = 100.0;
  const auto number = [&](int &i) { return std::atof(argv[++i]); };
  for (int i = 1; i < argc; ++i) {
    const std::string a = argv[i];
    const bool more = i + 1 < argc;
    if (a == "--field" && more) field_path = argv[++i];
    else if (a == "--reference" && more) reference_path = argv[++i];
    else if (a == "--scene" && more) scene_path = argv[++i];
    else if (a == "--photos" && more) photos = argv[++i];
    else if (a == "--width" && more) width = static_cast<int>(number(i));
    else if (a == "--height" && more) height = static_cast<int>(number(i));
    else if (a == "--receivers" && more) receivers = argv[++i];
    else if (a == "--clusters" && more) clusters = argv[++i];
    else if (a == "--shares" && more) shares = argv[++i];
    else if (a == "--unseen" && more) unseen = argv[++i];
    else if (a == "--refine" && more) u.refine = std::max(1, static_cast<int>(number(i)));
    else if (a == "--rows" && more) rows_path = argv[++i];
    else if (a == "--out" && more) out = argv[++i];
    else if (a == "--cell" && more) u.cell = number(i);
    else if (a == "--rays" && more) s.bsdf_samples = static_cast<int>(number(i));
    else if (a == "--light-samples" && more) s.light_samples = static_cast<int>(number(i));
    else if (a == "--spp" && more) spp = static_cast<int>(number(i));
    else if (a == "--max-depth" && more) s.max_depth = static_cast<int>(number(i));
    else if (a == "--through") s.through = true;
    else if (a == "--clear" && more) s.clear = number(i);
    else if (a == "--threads" && more) threads = static_cast<unsigned>(number(i));
    else if (a == "--seed" && more) seed = static_cast<uint64_t>(number(i));
    else if (a == "--boost" && more) boost = number(i);
    else if (a == "--hull" && i + 6 < argc) {
      for (int k = 0; k < 3; ++k) u.lo[k] = number(i);
      for (int k = 0; k < 3; ++k) u.hi[k] = number(i);
    } else {
      std::cerr << "unknown or incomplete option " << a << "\n";
      return 1;
    }
  }
  if (!photos.empty() && !field_path.empty() && !out.empty()) {
    g_quiet = true;
    const auto w = LoadScene(field_path);
    if (!w || !w->field)
      return 2;
    w->prepare();
    const std::vector<float> cams = read_array<float>(photos);
    const size_t W = static_cast<size_t>(width), H = static_cast<size_t>(height), n = cams.size() / 12;
    std::vector<float> result(n * W * H * 5);
    parallel(n * H, threads, [&](size_t line) {
      const float *c = &cams[line / H * 12];
      const auto v = [&](int k) { return vec3(c[k], c[k + 1], c[k + 2]); };
      const double y = 1.0 - 2.0 * (static_cast<double>(line % H) + 0.5) / static_cast<double>(H);
      for (size_t i = 0; i < W; ++i) {
        const double x = 2.0 * (static_cast<double>(i) + 0.5) / static_cast<double>(W) - 1.0;
        color L;
        double t = 0.0;
        const double opacity = photograph(*w, ray(v(0), v(3) + x * v(6) + y * v(9)), L, t);
        float *o = &result[(line * W + i) * 5];
        for (int k = 0; k < 3; ++k)
          o[k] = static_cast<float>(L[k]);
        o[3] = static_cast<float>(t);
        o[4] = static_cast<float>(opacity);
      }
    });
    write_array(out + "_photos.f32", result);
    return 0;
  }
  if (!reference_path.empty() && !receivers.empty() && !out.empty()) {
    g_quiet = true;
    const auto room = LoadScene(reference_path);
    if (!room)
      return 2;
    room->prepare();
    const std::vector<float> r = read_array<float>(receivers);
    std::vector<float> result(r.size() / 2);
    parallel(r.size() / 6, threads, [&](size_t i) {
      const float *q = &r[i * 6];
      color sum(0, 0, 0);
      for (int k = 0; k < spp; ++k) {
        seed_thread_rng(i, static_cast<uint64_t>(k), seed);
        reference_receiver(*room, point3(q[0], q[1], q[2]), unit_vector(vec3(q[3], q[4], q[5])), sum);
      }
      for (int k = 0; k < 3; ++k)
        result[i * 3 + static_cast<size_t>(k)] = static_cast<float>(sum[k] / spp);
    });
    write_array(out + "_reference.f32", result);
    return 0;
  }
  if (!reference_path.empty() && !scene_path.empty() && !rows_path.empty() && !out.empty()) {
    g_quiet = true;
    const auto with = LoadScene(scene_path), without = LoadScene(reference_path);
    if (!with || !without)
      return 2;
    with->prepare();
    without->prepare();
    const std::vector<int> map = read_array<int>(rows_path);
    const int W = with->GetImageWidth(), H = with->GetImageHeight();
    if (map.size() != static_cast<size_t>(W) * H) {
      std::cerr << "--rows needs " << W << " x " << H << " pixels\n";
      return 2;
    }
    int rows = 0;
    for (int m : map)
      rows = std::max(rows, m + 1);
    std::vector<color> pixel(map.size(), color(0, 0, 0));
    std::vector<double> count(map.size(), 0.0);
    parallel(map.size(), threads, [&](size_t i) {
      if (map[i] < 0)
        return;
      for (int k = 0; k < spp; ++k) {
        seed_thread_rng(i, static_cast<uint64_t>(k), seed);
        const double x = (static_cast<double>(i % static_cast<size_t>(W)) + random_double()) / W;
        const double y = 1.0 - (static_cast<double>(i / static_cast<size_t>(W)) + random_double()) / H;
        count[i] += reference_camera(*with, *without, with->pcamera->get_ray(x, y), 8, pixel[i]);
      }
    });
    std::vector<color> sum(static_cast<size_t>(rows), color(0, 0, 0));
    std::vector<double> n(static_cast<size_t>(rows), 0.0);
    for (size_t i = 0; i < map.size(); ++i)
      if (map[i] >= 0) {
        sum[static_cast<size_t>(map[i])] += pixel[i];
        n[static_cast<size_t>(map[i])] += count[i];
      }
    std::vector<float> result;
    for (int r = 0; r < rows; ++r)
      for (int k = 0; k < 3; ++k)
        result.push_back(static_cast<float>(sum[static_cast<size_t>(r)][k] / std::max(1.0, n[static_cast<size_t>(r)])));
    write_array(out + "_reference.f32", result);
    return 0;
  }
  if (field_path.empty() || out.empty() || !(u.hi[0] > u.lo[0])) {
    std::cerr << "usage: light_transport --field F.xml --hull X0 Y0 Z0 X1 Y1 Z1 --out PREFIX\n"
                 "  [--receivers R.f32] [--scene S.xml --rows ROWS.i32] [--clusters C.i32 --shares S.f32]\n"
                 "  [--unseen V.u8 --refine K] [--cell M] [--rays N] [--light-samples N] [--spp N] [--max-depth N]\n"
                 "  [--through] [--boost B] [--threads N] [--seed N]\n";
    return 1;
  }
  g_quiet = true;
  u.prepare();
  if (!clusters.empty()) {
    u.cluster = read_array<int>(clusters);
    u.clipped_share = read_array<float>(shares);
    for (int c : u.cluster)
      u.clusters = std::max(u.clusters, c + 1);
  }
  if (!unseen.empty()) {
    u.unseen = read_array<unsigned char>(unseen);
    const int m = u.refine;
    if (u.unseen.size() != static_cast<size_t>(u.voxels) * static_cast<size_t>(m * m * m)) {
      std::cerr << "--unseen needs " << u.n[0] * m << " x " << u.n[1] * m << " x " << u.n[2] * m << " cells, got "
                << u.unseen.size() << "\n";
      return 2;
    }
  }
  // The field lights both; clipped lamps are sampled as if they were bright.
  const auto load = [&](const std::string &path) {
    std::shared_ptr<world> w = LoadScene(path);
    if (!w || !w->field) {
      std::cerr << path << " has no Gaussian field\n";
      std::exit(2);
    }
    if (!u.cluster.empty() && u.cluster.size() != w->field->size()) {
      std::cerr << "--clusters has " << u.cluster.size() << " entries for " << w->field->size() << " Gaussians\n";
      std::exit(2);
    }
    w->field->set_light_coverage(1.0, 0.0);
    if (!u.cluster.empty()) {
      std::vector<float> b(u.cluster.size(), 1.0f);
      for (size_t i = 0; i < b.size(); ++i)
        if (u.cluster[i] >= 0)
          b[i] = static_cast<float>(1.0 + boost * u.clipped_share[i]);
      w->field->set_selection_boost(std::move(b));
    }
    w->prepare();
    return w;
  };
  const size_t extra = static_cast<size_t>(u.patches) + (u.unseen.empty() ? 0 : static_cast<size_t>(u.voxels)) +
                       static_cast<size_t>(u.clusters);
  size_t n_receivers = 0;
  int n_rows = 0;
  if (!receivers.empty()) {
    const std::vector<float> r = read_array<float>(receivers);
    n_receivers = r.size() / 6;
    const auto w = load(field_path);
    std::vector<float> result(n_receivers * (4 + extra));
    parallel(n_receivers, threads, [&](size_t i) {
      seed_thread_rng(i, 0, seed);
      light_row row;
      row.resize(u);
      const float *q = &r[i * 6];
      gather_receiver(*w, u, point3(q[0], q[1], q[2]), unit_vector(vec3(q[3], q[4], q[5])), s, row);
      float *o = &result[i * (4 + extra)];
      for (int k = 0; k < 3; ++k)
        *o++ = static_cast<float>(row.known[k]);
      *o++ = static_cast<float>(row.lost);
      for (const auto *v : {&row.hull, &row.space, &row.clipped})
        for (const color &c : *v)
          *o++ = static_cast<float>(c[0]);
    });
    write_array(out + "_recv.f32", result);
  }
  if (!rows_path.empty()) {
    const std::vector<int> map = read_array<int>(rows_path);
    const auto w = load(scene_path);
    const int W = w->GetImageWidth(), H = w->GetImageHeight();
    if (map.size() != static_cast<size_t>(W) * H) {
      std::cerr << "--rows needs " << W << " x " << H << " pixels\n";
      return 2;
    }
    std::vector<std::vector<int>> pixels;
    for (size_t i = 0; i < map.size(); ++i)
      if (map[i] >= 0) {
        n_rows = std::max(n_rows, map[i] + 1);
        pixels.resize(static_cast<size_t>(n_rows));
        pixels[static_cast<size_t>(map[i])].push_back(static_cast<int>(i));
      }
    // Work items: (row, chunk of samples), so few rows still use all threads.
    constexpr int kChunks = 16;
    std::vector<light_row> parts(static_cast<size_t>(n_rows) * kChunks);
    parallel(parts.size(), threads, [&](size_t item) {
      const size_t row_index = item / kChunks;
      const int chunk = static_cast<int>(item % kChunks);
      light_row &row = parts[item];
      row.resize(u);
      for (int px : pixels[row_index])
        for (int k = chunk; k < spp; k += kChunks) {
          seed_thread_rng(static_cast<uint64_t>(px), static_cast<uint64_t>(k), seed);
          const double x = (px % W + random_double()) / W;
          const double y = 1.0 - (px / W + random_double()) / H;
          gather_camera(*w, u, w->pcamera->get_ray(x, y), s, row);
        }
    });
    std::vector<float> result;
    result.reserve(static_cast<size_t>(n_rows) * (5 + 3 * extra));
    for (int i = 0; i < n_rows; ++i) {
      light_row sum;
      sum.resize(u);
      for (int c = 0; c < kChunks; ++c) {
        const light_row &p = parts[static_cast<size_t>(i) * kChunks + static_cast<size_t>(c)];
        sum.known += p.known;
        sum.weight += p.weight;
        sum.lost += p.lost;
        for (size_t k = 0; k < sum.hull.size(); ++k) sum.hull[k] += p.hull[k];
        for (size_t k = 0; k < sum.space.size(); ++k) sum.space[k] += p.space[k];
        for (size_t k = 0; k < sum.clipped.size(); ++k) sum.clipped[k] += p.clipped[k];
      }
      sum.scale(sum.weight > 0 ? 1.0 / sum.weight : 0.0);
      for (int k = 0; k < 3; ++k)
        result.push_back(static_cast<float>(sum.known[k]));
      result.push_back(static_cast<float>(sum.lost));
      result.push_back(static_cast<float>(sum.weight));
      for (const auto *v : {&sum.hull, &sum.space, &sum.clipped})
        for (const color &c : *v)
          for (int k = 0; k < 3; ++k)
            result.push_back(static_cast<float>(c[k]));
    }
    write_array(out + "_rows.f32", result);
  }
  std::cout << "{\"grid\": [" << u.n[0] << ", " << u.n[1] << ", " << u.n[2] << "], \"patches\": " << u.patches
            << ", \"voxels\": " << (u.unseen.empty() ? 0 : u.voxels) << ", \"clusters\": " << u.clusters
            << ", \"receivers\": " << n_receivers << ", \"rows\": " << n_rows << "}\n";
  return 0;
}
