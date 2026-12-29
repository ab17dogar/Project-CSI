#include "gaussian_field.h"

#include <algorithm>
#include <atomic>
#include <bit>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <numeric>
#include <random>
#include <sstream>
#include <thread>
#include <unordered_map>

#include "util/util.h"

namespace {

// Real spherical-harmonics constants of the 3DGS reference implementation.
constexpr double kC0 = 0.28209479177387814;
constexpr double kC1 = 0.4886025119029199;
constexpr double kC2[5] = {1.0925484305920792, -1.0925484305920792,
                           0.31539156525252005, -1.0925484305920792,
                           0.5462742152960396};
constexpr double kC3[7] = {-0.5900435899266435, 2.890611442640554,
                           -0.4570457994644658, 0.3731763325901154,
                           -0.4570457994644658, 1.445305721320277,
                           -0.5900435899266435};

// Rotation matrix of a unit quaternion (w, x, y, z), row-major.
void quat_to_matrix(const double q[4], double R[9]) {
  const double n = std::sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]);
  const double w = q[0] / n, x = q[1] / n, y = q[2] / n, z = q[3] / n;
  R[0] = 1 - 2 * (y * y + z * z); R[1] = 2 * (x * y - w * z);     R[2] = 2 * (x * z + w * y);
  R[3] = 2 * (x * y + w * z);     R[4] = 1 - 2 * (x * x + z * z); R[5] = 2 * (y * z - w * x);
  R[6] = 2 * (x * z - w * y);     R[7] = 2 * (y * z + w * x);     R[8] = 1 - 2 * (x * x + y * y);
}

void mat_mul(const double A[9], const double B[9], double C[9]) {
  for (int i = 0; i < 3; ++i)
    for (int j = 0; j < 3; ++j)
      C[i * 3 + j] = A[i * 3] * B[j] + A[i * 3 + 1] * B[3 + j] + A[i * 3 + 2] * B[6 + j];
}

// Unit eigenvector of the smallest eigenvalue of the symmetric matrix A
// (row-major, overwritten), by Jacobi rotations.
void smallest_axis(double A[9], double axis[3]) {
  double V[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1}; // columns: eigenvectors
  for (int sweep = 0; sweep < 12; ++sweep)
    for (int p = 0; p < 2; ++p)
      for (int q = p + 1; q < 3; ++q) {
        const double apq = A[p * 3 + q];
        if (std::abs(apq) <= 1e-15 * std::sqrt(std::abs(A[p * 4] * A[q * 4])))
          continue;
        const double theta = 0.5 * (A[q * 4] - A[p * 4]) / apq;
        const double t = (theta < 0 ? -1.0 : 1.0) / (std::abs(theta) + std::sqrt(theta * theta + 1));
        const double c = 1.0 / std::sqrt(t * t + 1), s = t * c;
        for (int k = 0; k < 3; ++k) { // A J
          const double kp = A[k * 3 + p], kq = A[k * 3 + q];
          A[k * 3 + p] = c * kp - s * kq;
          A[k * 3 + q] = s * kp + c * kq;
        }
        for (int k = 0; k < 3; ++k) { // J^T A
          const double pk = A[p * 3 + k], qk = A[q * 3 + k];
          A[p * 3 + k] = c * pk - s * qk;
          A[q * 3 + k] = s * pk + c * qk;
        }
        for (int k = 0; k < 3; ++k) {
          const double kp = V[k * 3 + p], kq = V[k * 3 + q];
          V[k * 3 + p] = c * kp - s * kq;
          V[k * 3 + q] = s * kp + c * kq;
        }
      }
  const int m = A[0] < A[4] ? (A[0] < A[8] ? 0 : 2) : (A[4] < A[8] ? 1 : 2);
  for (int k = 0; k < 3; ++k)
    axis[k] = V[k * 3 + m];
}

struct ply_property {
  std::string name;
  int size = 0;
  int offset = 0;
  char kind = 'f'; // f: float, d: double, i: signed, u: unsigned
};

bool property_type(const std::string &t, int &size, char &kind) {
  if (t == "float" || t == "float32") { size = 4; kind = 'f'; }
  else if (t == "double" || t == "float64") { size = 8; kind = 'd'; }
  else if (t == "uchar" || t == "uint8") { size = 1; kind = 'u'; }
  else if (t == "char" || t == "int8") { size = 1; kind = 'i'; }
  else if (t == "ushort" || t == "uint16") { size = 2; kind = 'u'; }
  else if (t == "short" || t == "int16") { size = 2; kind = 'i'; }
  else if (t == "uint" || t == "uint32") { size = 4; kind = 'u'; }
  else if (t == "int" || t == "int32") { size = 4; kind = 'i'; }
  else return false;
  return true;
}

// Little-endian value of a property (the reader requires a little-endian
// file and checks the host).
double read_value(const unsigned char *p, const ply_property &prop) {
  switch (prop.kind) {
  case 'f': { float v; std::memcpy(&v, p, 4); return v; }
  case 'd': { double v; std::memcpy(&v, p, 8); return v; }
  case 'u': {
    uint32_t v = 0;
    std::memcpy(&v, p, static_cast<size_t>(prop.size));
    return static_cast<double>(v);
  }
  default:
    if (prop.size == 1) { int8_t v; std::memcpy(&v, p, 1); return v; }
    if (prop.size == 2) { int16_t v; std::memcpy(&v, p, 2); return v; }
    { int32_t v; std::memcpy(&v, p, 4); return v; }
  }
}

bool host_is_little_endian() {
  const uint16_t one = 1;
  unsigned char b;
  std::memcpy(&b, &one, 1);
  return b == 1;
}

thread_local std::vector<int> t_stack;

// f(0) to f(n - 1) on all cores, in no particular order.
template <class F> void parallel_for(size_t n, F &&f) {
  std::atomic<size_t> next{0};
  std::vector<std::thread> pool;
  for (unsigned t = 0; t < std::max(1u, std::thread::hardware_concurrency()); ++t)
    pool.emplace_back([&] {
      for (size_t i; (i = next.fetch_add(1)) < n;)
        f(i);
    });
  for (std::thread &t : pool)
    t.join();
}

} // namespace

void gaussian_field::sh_basis(const vec3 &dir, double Y[16]) {
  const double x = dir.x(), y = dir.y(), z = dir.z();
  const double xx = x * x, yy = y * y, zz = z * z, xy = x * y, yz = y * z, xz = x * z;
  Y[0] = kC0;
  Y[1] = -kC1 * y;
  Y[2] = kC1 * z;
  Y[3] = -kC1 * x;
  Y[4] = kC2[0] * xy;
  Y[5] = kC2[1] * yz;
  Y[6] = kC2[2] * (2 * zz - xx - yy);
  Y[7] = kC2[3] * xz;
  Y[8] = kC2[4] * (xx - yy);
  Y[9] = kC3[0] * y * (3 * xx - yy);
  Y[10] = kC3[1] * xy * z;
  Y[11] = kC3[2] * y * (4 * zz - xx - yy);
  Y[12] = kC3[3] * z * (2 * zz - 3 * xx - 3 * yy);
  Y[13] = kC3[4] * x * (4 * zz - xx - yy);
  Y[14] = kC3[5] * z * (xx - yy);
  Y[15] = kC3[6] * x * (xx - 3 * yy);
}

bool gaussian_field::parse_selection(const std::string &name, selection &out) {
  if (name == "power") out = selection::power;
  else if (name == "arrival") out = selection::arrival;
  else if (name == "mixture") out = selection::mixture;
  else if (name == "map") out = selection::map;
  else if (name == "tree") out = selection::tree;
  else if (name == "tree-distance") out = selection::tree_distance;
  else if (name == "tree-emitter") out = selection::tree_emitter;
  else return false;
  return true;
}

bool gaussian_field::parse_evaluation(const std::string &name, evaluation &out) {
  if (name == "exact") out = evaluation::exact;
  else if (name == "single") out = evaluation::single;
  else if (name == "stochastic") out = evaluation::stochastic;
  else if (name == "hybrid") out = evaluation::hybrid;
  else return false;
  return true;
}

color gaussian_field::eval_sh(int degree, const float *sh, const vec3 &dir_in) {
  const vec3 d = unit_vector(dir_in);
  const double x = d.x(), y = d.y(), z = d.z();
  double v[3];
  for (int c = 0; c < 3; ++c) {
    const auto s = [&](int k) { return static_cast<double>(sh[k * 3 + c]); };
    double r = kC0 * s(0);
    if (degree > 0) {
      r += -kC1 * y * s(1) + kC1 * z * s(2) - kC1 * x * s(3);
      if (degree > 1) {
        const double xx = x * x, yy = y * y, zz = z * z;
        const double xy = x * y, yz = y * z, xz = x * z;
        r += kC2[0] * xy * s(4) + kC2[1] * yz * s(5) +
             kC2[2] * (2 * zz - xx - yy) * s(6) + kC2[3] * xz * s(7) +
             kC2[4] * (xx - yy) * s(8);
        if (degree > 2) {
          r += kC3[0] * y * (3 * xx - yy) * s(9) + kC3[1] * xy * z * s(10) +
               kC3[2] * y * (4 * zz - xx - yy) * s(11) +
               kC3[3] * z * (2 * zz - 3 * xx - 3 * yy) * s(12) +
               kC3[4] * x * (4 * zz - xx - yy) * s(13) +
               kC3[5] * z * (xx - yy) * s(14) + kC3[6] * x * (xx - 3 * yy) * s(15);
        }
      }
    }
    v[c] = std::max(0.0, r + 0.5);
  }
  return color(v[0], v[1], v[2]);
}

bool gaussian_field::add(const vec3 &mean, const vec3 &scale, const double quat[4],
                         double opacity, const float *sh, int degree) {
  opacity = std::min(opacity, kMaxOpacity);
  if (!(opacity >= kMinAlpha) || degree < 0 || degree > 3)
    return false;
  double R[9];
  quat_to_matrix(quat, R);
  const double s[3] = {scale.x(), scale.y(), scale.z()};
  if (!(s[0] > 0 && s[1] > 0 && s[2] > 0))
    return false;

  gaussian g{};
  for (int i = 0; i < 3; ++i) {
    g.mean[i] = static_cast<float>(mean[i]);
    for (int j = 0; j < 3; ++j)
      g.whiten[i * 3 + j] = static_cast<float>(R[j * 3 + i] / s[i]); // S^-1 R^T
  }
  g.opacity = static_cast<float>(opacity);
  const int n = (degree + 1) * (degree + 1) * 3;
  std::copy(sh, sh + n, g.sh);
  degree_ = std::max(degree_, degree);

  // Support: alpha = o exp(-d^2 / 2) >= kMinAlpha  <=>  d^2 <= 2 ln(o / kMinAlpha).
  const double k = std::sqrt(2.0 * std::log(opacity / kMinAlpha));
  for (int j = 0; j < 3; ++j) {
    double var = 0.0; // Sigma_jj = sum_k R_jk^2 s_k^2
    for (int c = 0; c < 3; ++c)
      var += R[j * 3 + c] * R[j * 3 + c] * s[c] * s[c];
    const double h = k * std::sqrt(var);
    box_lo_.push_back(static_cast<float>(mean[j] - h));
    box_hi_.push_back(static_cast<float>(mean[j] + h));
  }
  g_.push_back(g);
  return true;
}

bool gaussian_field::load_ply(const std::string &path, std::string *error) {
  auto fail = [&](const std::string &msg) {
    if (error)
      *error = path + ": " + msg;
    return false;
  };
  std::ifstream f(path, std::ios::binary);
  if (!f)
    return fail("cannot open");
  std::string line;
  std::getline(f, line);
  if (line != "ply")
    return fail("not a PLY file");
  long long count = -1;
  bool in_vertex = false, little = false;
  std::vector<ply_property> props;
  int stride = 0;
  while (std::getline(f, line)) {
    if (!line.empty() && line.back() == '\r')
      line.pop_back();
    std::istringstream ls(line);
    std::string word;
    ls >> word;
    if (word == "format") {
      std::string fmt;
      ls >> fmt;
      little = fmt == "binary_little_endian";
    } else if (word == "element") {
      std::string name;
      long long n;
      ls >> name >> n;
      in_vertex = name == "vertex";
      if (in_vertex)
        count = n;
      else if (count >= 0 && n > 0)
        return fail("elements after 'vertex' are not supported");
    } else if (word == "property" && in_vertex) {
      std::string type, name;
      ls >> type >> name;
      if (type == "list")
        return fail("list properties are not supported");
      ply_property p;
      if (!property_type(type, p.size, p.kind))
        return fail("unknown property type '" + type + "'");
      p.name = name;
      p.offset = stride;
      stride += p.size;
      props.push_back(p);
    } else if (word == "end_header") {
      break;
    }
  }
  if (!little)
    return fail("only binary_little_endian PLY is supported");
  if (!host_is_little_endian())
    return fail("big-endian hosts are not supported");
  if (count < 0)
    return fail("no vertex element");

  auto find = [&](const std::string &name) -> const ply_property * {
    for (const auto &p : props)
      if (p.name == name)
        return &p;
    return nullptr;
  };
  const char *required[] = {"x", "y", "z", "f_dc_0", "f_dc_1", "f_dc_2", "opacity",
                            "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"};
  for (const char *name : required)
    if (!find(name))
      return fail(std::string("missing property '") + name + "'");
  int n_rest = 0;
  while (find("f_rest_" + std::to_string(n_rest)))
    ++n_rest;
  int degree = 0;
  while ((degree + 1) * (degree + 1) - 1 < n_rest / 3)
    ++degree;
  if (n_rest % 3 != 0 || (degree + 1) * (degree + 1) - 1 != n_rest / 3 || degree > 3)
    return fail("unsupported number of SH coefficients (" + std::to_string(n_rest) + " f_rest)");
  const int per_channel = n_rest / 3;

  std::vector<const ply_property *> rest(static_cast<size_t>(n_rest));
  for (int k = 0; k < n_rest; ++k)
    rest[static_cast<size_t>(k)] = find("f_rest_" + std::to_string(k));
  const ply_property *px = find("x"), *py = find("y"), *pz = find("z");
  const ply_property *dc[3] = {find("f_dc_0"), find("f_dc_1"), find("f_dc_2")};
  const ply_property *op = find("opacity");
  const ply_property *sc[3] = {find("scale_0"), find("scale_1"), find("scale_2")};
  const ply_property *rot[4] = {find("rot_0"), find("rot_1"), find("rot_2"), find("rot_3")};

  std::vector<unsigned char> rec(static_cast<size_t>(stride));
  std::vector<float> sh(48);
  g_.reserve(g_.size() + static_cast<size_t>(count));
  for (long long i = 0; i < count; ++i) {
    if (!f.read(reinterpret_cast<char *>(rec.data()), stride))
      return fail("truncated vertex data");
    const unsigned char *p = rec.data();
    const vec3 mean(read_value(p + px->offset, *px), read_value(p + py->offset, *py),
                    read_value(p + pz->offset, *pz));
    const vec3 scale(std::exp(read_value(p + sc[0]->offset, *sc[0])),
                     std::exp(read_value(p + sc[1]->offset, *sc[1])),
                     std::exp(read_value(p + sc[2]->offset, *sc[2])));
    double q[4];
    for (int k = 0; k < 4; ++k)
      q[k] = read_value(p + rot[k]->offset, *rot[k]);
    const double opacity = 1.0 / (1.0 + std::exp(-read_value(p + op->offset, *op)));
    for (int c = 0; c < 3; ++c) {
      sh[static_cast<size_t>(c)] = static_cast<float>(read_value(p + dc[c]->offset, *dc[c]));
      // f_rest is channel-major: coefficient k of channel c is f_rest_{c * per_channel + k}.
      for (int k = 0; k < per_channel; ++k) {
        const ply_property *pr = rest[static_cast<size_t>(c * per_channel + k)];
        sh[static_cast<size_t>((k + 1) * 3 + c)] = static_cast<float>(read_value(p + pr->offset, *pr));
      }
    }
    add(mean, scale, q, opacity, sh.data(), degree); // drops invisible Gaussians
  }
  degree_ = std::max(degree_, degree);
  return true;
}

void gaussian_field::set_transform(const vec3 &position, double scale,
                                   const vec3 &rotation_degrees) {
  const double ax = degrees_to_radians(rotation_degrees.x());
  const double ay = degrees_to_radians(rotation_degrees.y());
  const double az = degrees_to_radians(rotation_degrees.z());
  const double Rx[9] = {1, 0, 0, 0, std::cos(ax), -std::sin(ax), 0, std::sin(ax), std::cos(ax)};
  const double Ry[9] = {std::cos(ay), 0, std::sin(ay), 0, 1, 0, -std::sin(ay), 0, std::cos(ay)};
  const double Rz[9] = {std::cos(az), -std::sin(az), 0, std::sin(az), std::cos(az), 0, 0, 0, 1};
  double Rxy[9], R[9];
  mat_mul(Rx, Ry, Rxy);
  mat_mul(Rxy, Rz, R);
  for (int i = 0; i < 3; ++i)
    for (int j = 0; j < 3; ++j)
      rot_[i * 3 + j] = R[j * 3 + i]; // R^T
  position_ = position;
  scale_ = scale;
}

void gaussian_field::to_local(const ray &r, point3 &o, vec3 &d) const {
  const vec3 a = (r.origin() - position_) / scale_;
  const vec3 b = r.direction() / scale_;
  o = point3(rot_[0] * a[0] + rot_[1] * a[1] + rot_[2] * a[2],
             rot_[3] * a[0] + rot_[4] * a[1] + rot_[5] * a[2],
             rot_[6] * a[0] + rot_[7] * a[1] + rot_[8] * a[2]);
  d = vec3(rot_[0] * b[0] + rot_[1] * b[1] + rot_[2] * b[2],
           rot_[3] * b[0] + rot_[4] * b[1] + rot_[5] * b[2],
           rot_[6] * b[0] + rot_[7] * b[1] + rot_[8] * b[2]);
}

void gaussian_field::build() {
  nodes_.clear();
  order_.resize(g_.size());
  std::iota(order_.begin(), order_.end(), 0);
  if (!g_.empty())
    build_node(nodes_, order_, box_lo_, box_hi_, nullptr, false, 0,
               static_cast<int>(g_.size()), 0);
  leaves_ = slim_copies(order_);
  build_lights();
}

std::vector<gaussian_field::slim> gaussian_field::slim_copies(const std::vector<int> &order) const {
  std::vector<slim> out(order.size());
  for (size_t k = 0; k < order.size(); ++k) {
    const gaussian &g = g_[static_cast<size_t>(order[k])];
    slim &s = out[k];
    std::copy(g.mean, g.mean + 3, s.mean);
    std::copy(g.whiten, g.whiten + 9, s.whiten);
    s.opacity = g.opacity;
    s.cut = static_cast<float>(2.0 * std::log(g.opacity / kMinAlpha) * (1.0 + 1e-6) + 1e-6);
    s.index = order[k];
  }
  return out;
}

void gaussian_field::set_light_coverage(double compensation, double threshold) {
  compensation_ = compensation;
  threshold_ = threshold;
  build_lights();
}

void gaussian_field::set_selection_boost(std::vector<float> boost) {
  boost_ = std::move(boost);
  build_lights();
}

void gaussian_field::set_tree_build(tree_build b) {
  tree_build_ = b;
  build_lights();
}

void gaussian_field::set_selection(selection s) {
  const auto aimed = [](selection a) { return a == selection::arrival || a == selection::mixture; };
  const bool rebuild = !targets_.empty() && s != selection_ && (aimed(s) || aimed(selection_));
  selection_ = s;
  if (rebuild)
    build_lights();
}

void gaussian_field::set_targets(std::vector<point3> targets, size_t rays) {
  targets_ = std::move(targets);
  target_rays_ = std::max<size_t>(rays, 64);
  if (selection_ == selection::arrival || selection_ == selection::mixture)
    build_lights();
}

void gaussian_field::set_mixture_size(size_t n) {
  mixture_size_ = std::max<size_t>(n, 1);
  if (selection_ == selection::mixture)
    build_lights();
}

void gaussian_field::set_mixture_weighing(weighing w) {
  mixture_weighing_ = w;
  if (selection_ == selection::mixture)
    build_lights();
}

double gaussian_field::to_radiance(double v) const {
  if (transfer_ == transfer::srgb)
    v = v <= 0.04045 ? v / 12.92 : std::pow((v + 0.055) / 1.055, 2.4);
  return gain_ * v;
}

// The radiance light sampling attributes to a Gaussian of luminance lum.
double gaussian_field::nee_radiance(double lum) const {
  if (lum < threshold_)
    return 0.0;
  return std::max(0.0, lum - compensation_ * mean_radiance_);
}

namespace {

// splitmix64: the same in every run, and the render's own random numbers stay as they are.
struct own_random {
  uint64_t state;
  double operator()() {
    uint64_t z = (state += 0x9e3779b97f4a7c15ull);
    z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ull;
    z = (z ^ (z >> 27)) * 0x94d049bb133111ebull;
    return static_cast<double>((z ^ (z >> 31)) >> 11) * 0x1.0p-53;
  }
};

// The equal-area octahedral map between the unit square and the sphere (Clarberg 2008).
vec3 square_to_sphere(double s, double t) {
  const double u = 2.0 * s - 1.0, v = 2.0 * t - 1.0, a = std::abs(u), b = std::abs(v);
  const double side = 1.0 - (a + b), r = 1.0 - std::abs(side);
  const double phi = (r == 0.0 ? 1.0 : (b - a) / r + 1.0) * PI / 4.0, h = r * std::sqrt(2.0 - r * r);
  return vec3(std::copysign(std::cos(phi), u) * h, std::copysign(std::sin(phi), v) * h, std::copysign(1.0 - r * r, side));
}

void sphere_to_square(const vec3 &w, double &s, double &t) {
  const double a = std::abs(w.x()), b = std::abs(w.y()), r = std::sqrt(std::max(0.0, 1.0 - std::abs(w.z())));
  double v = a == 0.0 && b == 0.0 ? 0.0 : std::atan2(b, a) * 2.0 / PI * r, u = r - v;
  if (w.z() < 0.0) {
    std::swap(u, v);
    u = 1.0 - u;
    v = 1.0 - v;
  }
  s = 0.5 * (std::copysign(u, w.x()) + 1.0);
  t = 0.5 * (std::copysign(v, w.y()) + 1.0);
}

} // namespace

namespace {

// The k-th of the rays that look for light from the targets. Half of them are light samples as of now, the others go
// anywhere; density: that of both together. False for the few light samples that do not count: they bring nothing, and the
// density is that of those that do.
struct look {
  point3 x;
  vec3 w;
  double light_density, density;
};
bool look_out(const gaussian_field &f, const std::vector<point3> &targets, size_t k, own_random &uniform, look &out) {
  out.x = targets[k % targets.size()];
  const double u[4] = {uniform(), uniform(), uniform(), uniform()};
  if (k / targets.size() % 2 == 0) {
    light_sample s;
    if (!f.sample_emission(out.x, vec3(0, 0, 0), uniform(), u, s))
      return false;
    out.w = s.wi;
  } else {
    const double z = 1.0 - 2.0 * u[0], r = std::sqrt(std::max(0.0, 1.0 - z * z));
    out.w = vec3(r * std::cos(2.0 * PI * u[1]), z, r * std::sin(2.0 * PI * u[1]));
  }
  out.light_density = f.direction_pdf(out.x, out.w);
  out.density = 0.5 * out.light_density + 0.5 * (1.0 / (4.0 * PI));
  return true;
}

} // namespace

void gaussian_field::set_guides(const std::vector<guide> &guides, size_t rays, int per_texel, const std::function<bool(const ray &)> &blocked) {
  mis_unit_ = mis_unit::ray;
  guide_boxes_.clear();
  guides_.clear();
  if (guides.empty())
    return;
  guide_side_ = std::max(4, static_cast<int>(std::sqrt(static_cast<double>(rays / guides.size()) / per_texel)));
  const size_t N = static_cast<size_t>(guide_side_), texels = N * N;
  std::vector<double> light(guides.size() * texels, 0.0);
  parallel_for(light.size(), [&](size_t k) {
    static thread_local std::vector<term> terms;
    own_random uniform{(uint64_t{11} << 32) + k};
    const guide &from = guides[k / texels];
    for (int j = 0; j < per_texel; ++j) {
      const double s = (static_cast<double>(k % N) + uniform()) / static_cast<double>(N), t = (static_cast<double>(k % texels / N) + uniform()) / static_cast<double>(N);
      const vec3 w = square_to_sphere(s, t), d = unit_vector(normal_to_local(w));
      size_t at = from.points.size();
      for (int tries = 0; tries < 32 && at == from.points.size(); ++tries) { // a part of the surface that faces this way
        const size_t i = std::min(from.points.size() - 1, static_cast<size_t>(uniform() * static_cast<double>(from.points.size())));
        if (dot(from.normals[i], w) > 0.0)
          at = i;
      }
      if (at == from.points.size())
        continue;
      const ray r(from.points[at] + 1e-4 * from.normals[at], w);
      if (blocked && blocked(r))
        continue;
      compose(r, 0.0, INF, terms);
      for (const term &g : terms)
        light[k] += g.weight * luminance(radiance_of(g_[static_cast<size_t>(g.index)], d)) / per_texel;
    }
  });
  for (size_t b = 0; b < guides.size(); ++b) {
    std::vector<double> map(light.begin() + static_cast<std::ptrdiff_t>(b * texels), light.begin() + static_cast<std::ptrdiff_t>((b + 1) * texels));
    const double mean = std::accumulate(map.begin(), map.end(), 0.0) / static_cast<double>(texels);
    for (double &v : map)
      v = std::max(0.0, v - compensation_ * mean);
    guide_boxes_.push_back(guides[b].box);
    guides_.emplace_back(map);
  }
}

const sampling::distribution1d *gaussian_field::guide_of(const point3 &x) const {
  double best = INF;
  const sampling::distribution1d *out = nullptr;
  for (size_t b = 0; b < guides_.size(); ++b) {
    double d2 = 0.0; // to the box, then to its middle
    for (int a = 0; a < 3; ++a) {
      const double lo = guide_boxes_[b].min()[a], hi = guide_boxes_[b].max()[a], out_by = std::max({lo - x[a], x[a] - hi, 0.0}), off = x[a] - 0.5 * (lo + hi);
      d2 += out_by * out_by + 1e-6 * off * off;
    }
    if (d2 < best) {
      best = d2;
      out = &guides_[b];
    }
  }
  return out;
}

double gaussian_field::guide_pdf(const point3 &x, const vec3 &w) const {
  const sampling::distribution1d *guide = guide_of(x);
  if (!guide)
    return 0.0;
  double s, t;
  sphere_to_square(unit_vector(w), s, t);
  const auto cell = [&](double v) { return std::min(guide_side_ - 1, std::max(0, static_cast<int>(v * guide_side_))); };
  return guide->discrete_pmf(static_cast<size_t>(cell(t)) * static_cast<size_t>(guide_side_) + static_cast<size_t>(cell(s))) * guide_side_ * guide_side_ / (4.0 * PI);
}

double gaussian_field::look_from_targets(size_t rays, uint64_t round, std::vector<double> *light, double *thin) const {
  const size_t P = 16; // parts that are summed in order: the same on any number of cores
  std::vector<double> radiance(rays, 0.0), from_lights(rays, 0.0), in_thin(rays, 0.0);
  std::vector<std::vector<double>> parts(P, std::vector<double>(light ? g_.size() : 0, 0.0));
  auto one = [&](size_t k) {
    static thread_local std::vector<term> terms;
    own_random uniform{(round << 32) + k};
    look l;
    if (!look_out(*this, targets_, k, uniform, l))
      return;
    const double density = l.density;
    const vec3 d = unit_vector(normal_to_local(l.w));
    compose(ray(l.x, l.w), 0.0, INF, terms);
    for (const term &t : terms) {
      const size_t i = static_cast<size_t>(t.index);
      const double lum = luminance(radiance_of(g_[i], d));
      radiance[k] += t.weight * lum / density;
      if (covered(t.index))
        from_lights[k] += t.weight * lum / density;
      if (light && covered(t.index))
        parts[k % P][i] += t.weight * std::max(nee_radiance(lum), 0.1 * nee_radiance(g_lum_dc_[i])) / density;
    }
    if (thin && from_lights[k] * density < *thin)
      from_lights[k] = 0.0;
    in_thin[k] = l.light_density < 1.0 / PI ? from_lights[k] : 0.0;
  };
  parallel_for(P, [&](size_t p) {
    for (size_t k = p; k < rays; k += P)
      one(k);
  });
  const auto sum = [](const std::vector<double> &v) { return std::accumulate(v.begin(), v.end(), 0.0); };
  if (thin)
    *thin = sum(in_thin) / std::max(sum(from_lights), 1e-300);
  if (light) {
    light->assign(g_.size(), 0.0);
    for (const std::vector<double> &part : parts)
      for (size_t i = 0; i < part.size(); ++i)
        (*light)[i] += part[i];
  }
  return sum(radiance) / static_cast<double>(rays) * (1.0 / (4.0 * PI));
}

namespace {

// The inverse of a whitening matrix M, row-major: mean + M^-1 z is a point of the Gaussian for standard normal z, and
// M^-1 M^-T its covariance. False if M is singular.
bool unwhiten(const double M[9], double inv[9]) {
  const double c00 = M[4] * M[8] - M[5] * M[7], c01 = M[2] * M[7] - M[1] * M[8],
               c02 = M[1] * M[5] - M[2] * M[4];
  const double det = M[0] * c00 + M[3] * c01 + M[6] * c02;
  if (det == 0.0)
    return false;
  const double out[9] = {c00 / det, c01 / det, c02 / det,
                         (M[5] * M[6] - M[3] * M[8]) / det, (M[0] * M[8] - M[2] * M[6]) / det,
                         (M[2] * M[3] - M[0] * M[5]) / det,
                         (M[3] * M[7] - M[4] * M[6]) / det, (M[1] * M[6] - M[0] * M[7]) / det,
                         (M[0] * M[4] - M[1] * M[3]) / det};
  std::copy(out, out + 9, inv);
  return true;
}

} // namespace

std::vector<gaussian_field::arrival_point> gaussian_field::look_for_light(size_t rays, uint64_t round) const {
  std::vector<arrival_point> out(rays, arrival_point{0.0, {0.0, 0.0, 0.0}});
  parallel_for(rays, [&](size_t k) {
    static thread_local std::vector<term> terms;
    static thread_local std::vector<double> light;
    own_random uniform{(round << 32) + k};
    look l;
    if (!look_out(*this, targets_, k, uniform, l))
      return;
    const vec3 d = unit_vector(normal_to_local(l.w));
    compose(ray(l.x, l.w), 0.0, INF, terms);
    light.clear();
    double sum = 0.0;
    for (const term &t : terms) {
      light.push_back(covered(t.index) ? t.weight * nee_radiance(luminance(radiance_of(g_[static_cast<size_t>(t.index)], d))) : 0.0);
      sum += light.back();
    }
    if (!(sum > 0.0))
      return;
    // One of the Gaussians on the ray, picked by its share of the light, tells how far away that comes from.
    size_t i = 0;
    for (double left = uniform() * sum - light[0]; left >= 0.0 && i + 1 < light.size(); left -= light[i])
      ++i;
    const point3 at = point_to_local(l.x + terms[i].t * l.w);
    out[k] = arrival_point{sum / l.density, {at.x(), at.y(), at.z()}};
  });
  out.erase(std::remove_if(out.begin(), out.end(), [](const arrival_point &p) { return !(p.light > 0.0); }), out.end());
  return out;
}

void gaussian_field::add_white(const double mean[3], const double covariance[6]) {
  // The whitening matrix is the inverse of the Cholesky factor of the covariance, a hair wider in case that is flat.
  const double *c = covariance, hair = 1e-10 * (c[0] + c[3] + c[5]);
  const double l00 = std::sqrt(c[0] + hair), l10 = c[1] / l00, l20 = c[2] / l00;
  const double l11 = std::sqrt(std::max(c[3] + hair - l10 * l10, hair)), l21 = (c[4] - l20 * l10) / l11;
  const double l22 = std::sqrt(std::max(c[5] + hair - l20 * l20 - l21 * l21, hair));
  const double whiten[9] = {1.0 / l00, 0.0, 0.0, -l10 / (l00 * l11), 1.0 / l11, 0.0,
                            (l10 * l21 - l20 * l11) / (l00 * l11 * l22), -l21 / (l11 * l22), 1.0 / l22};
  gaussian g{};
  std::copy(whiten, whiten + 9, g.whiten);
  g.opacity = static_cast<float>(kMaxOpacity);
  const double reach = std::sqrt(2.0 * std::log(kMaxOpacity / kMinAlpha)) * (1.0 + 1e-6);
  for (int j = 0; j < 3; ++j) {
    const double h = reach * std::sqrt(c[j == 0 ? 0 : j == 1 ? 3 : 5] + hair);
    g.mean[j] = static_cast<float>(mean[j]);
    g.sh[j] = static_cast<float>(0.5 / kC0);
    box_lo_.push_back(static_cast<float>(mean[j] - h));
    box_hi_.push_back(static_cast<float>(mean[j] + h));
  }
  g_.push_back(g);
}

void gaussian_field::fit_mixture(std::vector<arrival_point> points) {
  constexpr size_t few = 16; // points that a Gaussian is fitted to at least
  if (points.size() < few)
    return; // hardly any light found: as before
  point3 eye(0, 0, 0); // the middle of the targets
  for (const point3 &x : targets_)
    eye += point_to_local(x) / static_cast<double>(targets_.size());
  double all = 0.0;
  for (const arrival_point &p : points)
    all += p.light;
  auto mixture = std::make_shared<gaussian_field>();
  mixture->position_ = position_;
  mixture->scale_ = scale_;
  std::copy(rot_, rot_ + 9, mixture->rot_);
  mixture->mis_unit_ = mis_unit::ray;
  std::vector<double> share, spread;
  std::vector<std::pair<size_t, size_t>> groups = {{0, points.size()}};
  while (!groups.empty()) {
    const auto [first, last] = groups.back();
    groups.pop_back();
    const auto begin = points.begin() + static_cast<std::ptrdiff_t>(first), end = points.begin() + static_cast<std::ptrdiff_t>(last);
    double light = 0.0, mean[3] = {0, 0, 0}, c[6] = {0, 0, 0, 0, 0, 0};
    for (auto p = begin; p != end; ++p) {
      light += p->light;
      for (int j = 0; j < 3; ++j)
        mean[j] += p->light * p->at[j];
    }
    for (double &m : mean)
      m /= light;
    for (auto p = begin; p != end; ++p) {
      const double x = p->at[0] - mean[0], y = p->at[1] - mean[1], z = p->at[2] - mean[2], w = p->light / light;
      c[0] += w * x * x;
      c[1] += w * x * y;
      c[2] += w * x * z;
      c[3] += w * y * y;
      c[4] += w * y * z;
      c[5] += w * z * z;
    }
    const vec3 sight = vec3(mean[0], mean[1], mean[2]) - eye;
    if (light <= 1.5 * all / static_cast<double>(mixture_size_) || last - first < few) {
      // Twice the variance, so that neighbours add up to an even density, and half a hundredth of the distance.
      for (double &v : c)
        v *= 2.0;
      for (int j : {0, 3, 5})
        c[j] += 2.5e-5 * sight.length_squared();
      mixture->add_white(mean, c);
      share.push_back(light);
      spread.push_back(c[0] + c[3] + c[5]);
      continue;
    }
    // Two halves with the same light, along the direction in which the group is widest as seen from the objects.
    const vec3 s = sight.length_squared() > 0.0 ? unit_vector(sight) : vec3(0, 1, 0);
    const vec3 u = unit_vector(cross(std::abs(s.x()) > 0.7 ? vec3(0, 1, 0) : vec3(1, 0, 0), s)), v = cross(s, u);
    const auto across = [&](const vec3 &a, const vec3 &b) {
      return a.x() * (c[0] * b.x() + c[1] * b.y() + c[2] * b.z()) + a.y() * (c[1] * b.x() + c[3] * b.y() + c[4] * b.z()) +
             a.z() * (c[2] * b.x() + c[4] * b.y() + c[5] * b.z());
    };
    const double angle = 0.5 * std::atan2(2.0 * across(u, v), across(u, u) - across(v, v));
    const vec3 axis = std::cos(angle) * u + std::sin(angle) * v;
    const auto along = [&](const arrival_point &p) { return p.at[0] * axis.x() + p.at[1] * axis.y() + p.at[2] * axis.z(); };
    std::sort(begin, end, [&](const arrival_point &a, const arrival_point &b) { return along(a) < along(b); });
    size_t middle = first + 1;
    for (double half = points[first].light + 0.5 * points[middle].light; half < 0.5 * light && middle + 1 < last; ++middle)
      half += 0.5 * (points[middle].light + points[middle + 1].light);
    groups.push_back({first, middle});
    groups.push_back({middle, last});
  }
  mixture->build();
  mixture->select_.build(share);
  if (mixture_weighing_ != weighing::none) {
    static std::atomic<uint64_t> count{0};
    auto &s = mixture->scales_;
    s.id = ++count;
    s.distance = mixture_weighing_ == weighing::both;
    std::vector<point3> from;
    for (const point3 &x : targets_)
      from.push_back(point_to_local(x));
    for (std::vector<float> *v : {&s.x, &s.y, &s.z, &s.spread, &s.margin, &s.strength})
      v->assign((share.size() + kBlock - 1) / kBlock * kBlock, 0.0f);
    for (size_t k = 0; k < share.size(); ++k) {
      const gaussian &g = mixture->g_[k];
      double near = 0.0; // what a source of strength 1 sends to the targets
      for (const point3 &x : from)
        near += 1.0 / ((point3(g.mean[0], g.mean[1], g.mean[2]) - x).length_squared() + spread[k]) / static_cast<double>(from.size());
      s.x[k] = g.mean[0];
      s.y[k] = g.mean[1];
      s.z[k] = g.mean[2];
      s.spread[k] = static_cast<float>(spread[k]);
      s.margin[k] = static_cast<float>(std::sqrt(0.5 * spread[k])); // for one as flat as a disc, its standard deviation
      s.strength[k] = static_cast<float>(share[k] / all / (s.distance ? near : 1.0));
    }
  }
  mixture_ = mixture;
}

namespace {

// 1 / sqrt(x) within 0.2%. Without a root or a division, loops over it run several times as fast.
inline float inverse_root(float x) {
  const float y = std::bit_cast<float>(0x5f375a86u - (std::bit_cast<uint32_t>(x) >> 1));
  return y * (1.5f - 0.5f * x * y * y);
}

} // namespace

const gaussian_field::weights &gaussian_field::weigh(const point3 &x, const vec3 &n) const {
  static thread_local weights t;
  const double at[6] = {x.x(), x.y(), x.z(), n.x(), n.y(), n.z()};
  if (t.id == scales_.id && std::equal(at, at + 6, t.at))
    return t;
  t.id = scales_.id;
  std::copy(at, at + 6, t.at);
  const size_t blocks = scales_.x.size() / kBlock;
  t.weight.resize(blocks * kBlock);
  t.before.resize(blocks + 1);
  const float *X = scales_.x.data(), *Y = scales_.y.data(), *Z = scales_.z.data(), *S = scales_.spread.data(), *I = scales_.strength.data(), *M = scales_.margin.data();
  float *W = t.weight.data();
  const float px = static_cast<float>(at[0]), py = static_cast<float>(at[1]), pz = static_cast<float>(at[2]);
  const float nx = static_cast<float>(at[3]), ny = static_cast<float>(at[4]), nz = static_cast<float>(at[5]);
  const auto fill = [&](auto &&weight) {
    for (size_t k = 0; k < blocks; ++k) {
      float sum = 0.0f;
#pragma omp simd reduction(+ : sum)
      for (size_t i = k * kBlock; i < (k + 1) * kBlock; ++i) {
        const float a = X[i] - px, b = Y[i] - py, c = Z[i] - pz;
        const float w = I[i] * weight(i, a, b, c, inverse_root(a * a + b * b + c * c + S[i]));
        W[i] = w;
        sum += w;
      }
      t.before[k + 1] = t.before[k] + static_cast<double>(sum);
    }
  };
  const bool faces = nx != 0.0f || ny != 0.0f || nz != 0.0f;
  if (faces && scales_.distance)
    fill([&](size_t i, float a, float b, float c, float r) { return std::max(0.0f, nx * a + ny * b + nz * c + M[i]) * r * r * r; });
  else if (faces)
    fill([&](size_t i, float a, float b, float c, float r) { return std::max(0.0f, nx * a + ny * b + nz * c + M[i]) * r; });
  else if (scales_.distance)
    fill([](size_t, float, float, float, float r) { return r * r; });
  else
    fill([](size_t, float, float, float, float) { return 1.0f; });
  return t;
}

bool gaussian_field::write_mixture(const std::string &path) const {
  std::ofstream f(path);
  f << "share,x,y,z,xx,xy,xz,yy,yz,zz\n";
  for (size_t i = 0; i < mixture_size(); ++i) {
    const gaussian &g = mixture_->g_[i];
    double M[9], inv[9], mean[3], A[9]; // local = rot_ (world - position_) / scale_
    std::copy(g.whiten, g.whiten + 9, M);
    if (!unwhiten(M, inv))
      continue;
    for (int r = 0; r < 3; ++r) {
      mean[r] = position_[r];
      for (int k = 0; k < 3; ++k) {
        mean[r] += scale_ * rot_[k * 3 + r] * g.mean[k];
        A[r * 3 + k] = 0.0;
        for (int j = 0; j < 3; ++j)
          A[r * 3 + k] += scale_ * rot_[j * 3 + r] * inv[j * 3 + k];
      }
    }
    f << mixture_->select_.discrete_pmf(i) << ',' << mean[0] << ',' << mean[1] << ',' << mean[2];
    for (const auto &e : {std::pair<int, int>{0, 0}, {0, 1}, {0, 2}, {1, 1}, {1, 2}, {2, 2}})
      f << ',' << A[e.first * 3] * A[e.second * 3] + A[e.first * 3 + 1] * A[e.second * 3 + 1] + A[e.first * 3 + 2] * A[e.second * 3 + 2];
    f << '\n';
  }
  return static_cast<bool>(f);
}

gaussian_field::light_report gaussian_field::look_at_lights(size_t rays) const {
  std::vector<double> hidden(rays, 0.0), met(rays, 0.0), terms_met(rays, 0.0);
  parallel_for(targets_.empty() || !(total_power_ > 0.0) ? 0 : rays, [&](size_t k) {
    static thread_local std::vector<term> terms;
    const point3 &x = targets_[k % targets_.size()];
    std::mt19937_64 random(k);
    std::uniform_real_distribution<double> uniform(0.0, 1.0);
    light_sample s;
    do { // the few directions that miss the Gaussian they were drawn from count for nothing
      const double pick = uniform(random), u[4] = {uniform(random), uniform(random), uniform(random), uniform(random)};
      if (sample_emission(x, vec3(0, 0, 0), pick, u, s))
        break;
    } while (true);
    if (s.field_index >= 0)
      hidden[k] = 1.0 - transmittance(ray(x, s.wi), 0.0, s.dist, s.field_index);
    compose(ray(x, s.wi), 0.0, INF, terms);
    met[k] = static_cast<double>(std::count_if(terms.begin(), terms.end(), [&](const term &t) { return covered(t.index); }));
    terms_met[k] = met[k];
    if (mixture_) {
      mixture_->compose(ray(x, s.wi), 0.0, INF, terms);
      terms_met[k] = static_cast<double>(terms.size());
    }
  });
  double thin = 0.0;
  if (!targets_.empty()) {
    thin = 10.0 * look_from_targets(rays, 8, nullptr);
    look_from_targets(4 * rays, 9, nullptr, &thin);
  }
  auto mean = [&](const std::vector<double> &v) { return std::accumulate(v.begin(), v.end(), 0.0) / static_cast<double>(v.size()); };
  return {mean(hidden), mean(met), thin, mean(terms_met)};
}

void gaussian_field::build_lights() {
  mixture_.reset();
  light_mean_ = 0.0;
  build_light_tables();
  if ((selection_ != selection::arrival && selection_ != selection::mixture) || targets_.empty() || !(total_power_ > 0.0))
    return;
  light_mean_ = look_from_targets(target_rays_ / 8, 0, nullptr);
  build_light_tables();
  if (selection_ == selection::mixture) { // each round aims with the mixture of the one before
    for (int round = 1; round <= 3; ++round)
      fit_mixture(look_for_light((target_rays_ / 8) << (round - 1), static_cast<uint64_t>(round)));
    return;
  }
  // Each round aims with the result of the one before. A tenth stays with the emitted power, for lights that points of
  // the objects see and the targets do not.
  std::vector<double> light, weight(g_.size());
  for (int round = 1; round <= 3; ++round) {
    look_from_targets((target_rays_ / 8) << (round - 1), static_cast<uint64_t>(round), &light);
    const double sum = std::accumulate(light.begin(), light.end(), 0.0);
    if (!(sum > 0.0))
      return;
    for (size_t i = 0; i < weight.size(); ++i)
      weight[i] = 0.9 * light[i] / sum + 0.1 * g_power_[i] / std::max(power_sum_, 1e-300);
    select_.build(weight);
  }
}

void gaussian_field::build_light_tables() {
  // Emitted power per Gaussian in the particle model: through a plane normal
  // to w it lets out o L times its projected area 2 pi sqrt(det Sigma_2D(w)),
  // with sqrt(det Sigma_2D(w)) = s1 s2 s3 |M w|. Integrated over w with
  // |M w| replaced by its RMS over the sphere (exact for spheres, within 15%
  // for flat discs; it only steers selection, never the estimate):
  //   Phi = 8 pi^2 o L s1 s2 s3 sqrt((s1^-2 + s2^-2 + s3^-2) / 3).
  // Lbar = sum_i A_i L_i / sum_i A_i, A_i = o_i times the mean projected area.
  std::vector<double> power(g_.size());
  total_power_ = 0.0;
  double flux_sum = 0.0, area_sum = 0.0;
  for (size_t i = 0; i < g_.size(); ++i) {
    const gaussian &g = g_[i];
    double inv_s2[3], prod = 1.0;
    for (int k = 0; k < 3; ++k) {
      inv_s2[k] = 0.0;
      for (int j = 0; j < 3; ++j)
        inv_s2[k] += static_cast<double>(g.whiten[k * 3 + j]) * g.whiten[k * 3 + j];
      prod /= std::sqrt(inv_s2[k]); // rows of M have length 1 / s_k
    }
    color dc;
    for (int c = 0; c < 3; ++c)
      dc[c] = to_radiance(std::max(0.0, kC0 * g.sh[c] + 0.5));
    const double area = 8.0 * PI * PI * g.opacity * prod *
                        std::sqrt((inv_s2[0] + inv_s2[1] + inv_s2[2]) / 3.0);
    power[i] = luminance(dc) * area;
    flux_sum += power[i];
    area_sum += area;
  }
  mean_radiance_ = light_mean_ > 0.0 ? light_mean_ : area_sum > 0.0 ? flux_sum / area_sum : 0.0;
  g_keep_.assign(g_.size(), 0.0f);
  for (size_t i = 0; i < g_.size(); ++i) {
    color dc;
    for (int c = 0; c < 3; ++c)
      dc[c] = to_radiance(std::max(0.0, kC0 * g_[i].sh[c] + 0.5));
    const double lum = luminance(dc);
    g_keep_[i] = lum > 0.0 ? static_cast<float>(nee_radiance(lum) / lum) : 0.0f;
    if (i < boost_.size())
      g_keep_[i] *= boost_[i];
    power[i] *= g_keep_[i];
    total_power_ += power[i];
  }
  if (!power.empty())
    select_.build(power);
  power_sum_ = total_power_;
  total_power_ *= scale_ * scale_; // areas scale with the transform

  // Light hierarchy over the Gaussians light sampling covers.
  light_order_.clear();
  for (size_t i = 0; i < g_.size(); ++i)
    if (power[i] > 0.0)
      light_order_.push_back(static_cast<int>(i));
  light_nodes_.clear();
  if (!light_order_.empty())
    build_node(light_nodes_, light_order_, box_lo_, box_hi_, &power,
               tree_build_ == tree_build::median, 0, static_cast<int>(light_order_.size()), 0);
  light_leaves_ = slim_copies(light_order_);
  g_power_ = power;
  node_power_.assign(light_nodes_.size(), 0.0);
  parent_.assign(light_nodes_.size(), -1);
  leaf_of_.assign(g_.size(), -1);
  for (int k = static_cast<int>(light_nodes_.size()) - 1; k >= 0; --k) {
    const node &n = light_nodes_[static_cast<size_t>(k)];
    if (n.count > 0) {
      for (int i = n.first; i < n.first + n.count; ++i) {
        const int g = light_order_[static_cast<size_t>(i)];
        node_power_[static_cast<size_t>(k)] += power[static_cast<size_t>(g)];
        leaf_of_[static_cast<size_t>(g)] = k;
      }
    } else {
      // Children have larger indices, so their sums are complete.
      parent_[static_cast<size_t>(k + 1)] = k;
      parent_[static_cast<size_t>(n.first)] = k;
      node_power_[static_cast<size_t>(k)] =
          node_power_[static_cast<size_t>(k + 1)] + node_power_[static_cast<size_t>(n.first)];
    }
  }

  // Orientation and SH aggregates (stage 2c), bottom-up like the power.
  const size_t N = g_.size(), K = light_nodes_.size();
  g_lum_dc_.assign(N, 0.0f);
  g_det_.assign(N, 0.0);
  node_w_.assign(K, 0.0f);
  node_q_.assign(K * 6, 0.0f);
  node_shw_.assign(K, 0.0f);
  node_sh_.assign(degree_ > 0 ? K * 16 : 0, 0.0f);
  const int nb = (degree_ + 1) * (degree_ + 1);
  g_lum_sh_.assign(degree_ > 0 ? N * static_cast<size_t>(nb) : 0, 0.0f);
  std::vector<double> gq(N * 6), gsh(degree_ > 0 ? N * 16 : 0), gshw(N);
  for (size_t i = 0; i < N; ++i) {
    const gaussian &g = g_[i];
    double M[9];
    for (int k = 0; k < 9; ++k)
      M[k] = g.whiten[k];
    const double det = std::abs(M[0] * (M[4] * M[8] - M[5] * M[7]) - M[1] * (M[3] * M[8] - M[5] * M[6]) +
                                M[2] * (M[3] * M[7] - M[4] * M[6]));
    color dc;
    for (int c = 0; c < 3; ++c)
      dc[c] = to_radiance(std::max(0.0, kC0 * g.sh[c] + 0.5));
    const double lum = luminance(dc), w = g.opacity * lum * g_keep_[i];
    g_lum_dc_[i] = static_cast<float>(lum);
    g_det_[i] = det;
    const double s = (2.0 * PI / det) * (2.0 * PI / det) * w;
    const int idx[6][2] = {{0, 0}, {0, 1}, {0, 2}, {1, 1}, {1, 2}, {2, 2}};
    for (int e = 0; e < 6; ++e) {
      double mtm = 0.0; // (M^T M)_ab = sum_r M_ra M_rb
      for (int r = 0; r < 3; ++r)
        mtm += static_cast<double>(M[r * 3 + idx[e][0]]) * M[r * 3 + idx[e][1]];
      gq[i * 6 + e] = s * mtm;
    }
    // SH weights: opacity times mean projected area, Phi_i / (4 pi L_i).
    gshw[i] = lum > 0.0 ? power[i] / (4.0 * PI * lum) : 0.0;
    if (degree_ > 0)
      for (int k = 0; k < 16; ++k) {
        const double l = luminance(color(g.sh[k * 3], g.sh[k * 3 + 1], g.sh[k * 3 + 2]));
        gsh[i * 16 + k] = gshw[i] * l;
        if (k < nb)
          g_lum_sh_[i * static_cast<size_t>(nb) + static_cast<size_t>(k)] = static_cast<float>(l);
      }
  }
  for (int k = static_cast<int>(K) - 1; k >= 0; --k) {
    const node &n = light_nodes_[static_cast<size_t>(k)];
    const size_t kk = static_cast<size_t>(k);
    auto accumulate = [&](auto &&add) {
      if (n.count > 0) {
        for (int i = n.first; i < n.first + n.count; ++i)
          add(static_cast<size_t>(light_order_[static_cast<size_t>(i)]), true);
      } else {
        add(static_cast<size_t>(k + 1), false);
        add(static_cast<size_t>(n.first), false);
      }
    };
    double W = 0, shw = 0, q[6] = {0, 0, 0, 0, 0, 0}, sh[16] = {};
    accumulate([&](size_t j, bool gaussian_index) {
      if (gaussian_index) {
        W += g_[j].opacity * g_lum_dc_[j] * g_keep_[j];
        shw += gshw[j];
        for (int e = 0; e < 6; ++e) q[e] += gq[j * 6 + e];
        if (degree_ > 0) for (int c = 0; c < 16; ++c) sh[c] += gsh[j * 16 + c];
      } else {
        W += node_w_[j];
        shw += node_shw_[j];
        for (int e = 0; e < 6; ++e) q[e] += node_q_[j * 6 + e];
        if (degree_ > 0) for (int c = 0; c < 16; ++c) sh[c] += node_sh_[j * 16 + c];
      }
    });
    node_w_[kk] = static_cast<float>(W);
    node_shw_[kk] = static_cast<float>(shw);
    for (int e = 0; e < 6; ++e) node_q_[kk * 6 + e] = static_cast<float>(q[e]);
    if (degree_ > 0) for (int c = 0; c < 16; ++c) node_sh_[kk * 16 + c] = static_cast<float>(sh[c]);
  }
}

point3 gaussian_field::point_to_local(const point3 &x) const {
  const vec3 a = (x - position_) / scale_;
  return point3(rot_[0] * a[0] + rot_[1] * a[1] + rot_[2] * a[2],
                rot_[3] * a[0] + rot_[4] * a[1] + rot_[5] * a[2],
                rot_[6] * a[0] + rot_[7] * a[1] + rot_[8] * a[2]);
}

vec3 gaussian_field::normal_to_local(const vec3 &n) const {
  return vec3(rot_[0] * n[0] + rot_[1] * n[1] + rot_[2] * n[2],
              rot_[3] * n[0] + rot_[4] * n[1] + rot_[5] * n[2],
              rot_[6] * n[0] + rot_[7] * n[1] + rot_[8] * n[2]);
}

namespace {

// Largest cos(angle to n) over a box (centre c, half-extents h) seen from
// x: 0 if the whole box lies below the tangent plane, else the bound of its
// bounding sphere, cos(max(0, theta_c - theta_b)), theta_b the sphere's
// angular radius. 1 if n is zero (no horizon) or x is inside the sphere.
// The plane test is exact for axis-aligned normals; the sphere alone is not,
// and a node whose sphere crosses the plane while its children's boxes lie
// below it would waste its samples.
// With dn = n.(c - x) and d^2 = |c - x|^2: cos_c = dn / d, cos_b =
// sqrt(d^2 - r^2) / d, so cos_c >= cos_b iff dn >= 0 and dn^2 >= d^2 - r^2,
// and cos_c cos_b + sin_c sin_b = (dn sqrt(d^2 - r^2) + sqrt((d^2 - dn^2) r^2)) / d^2.
inline double cosine_bound(const vec3 &n, const point3 &x, const point3 &c, const vec3 &h) {
  if (n.x() == 0.0 && n.y() == 0.0 && n.z() == 0.0)
    return 1.0;
  const vec3 v = c - x;
  const double dn = dot(n, v);
  if (dn + std::abs(n.x()) * h.x() + std::abs(n.y()) * h.y() + std::abs(n.z()) * h.z() <= 0.0)
    return 0.0;
  const double r2 = h.length_squared();
  const double d2 = v.length_squared();
  if (d2 <= r2 || (dn >= 0.0 && dn * dn >= d2 - r2))
    return 1.0;
  const double b = dn * std::sqrt(d2 - r2) + std::sqrt(std::max(0.0, d2 - dn * dn) * r2);
  return std::max(0.0, b / d2);
}

// The SH basis up to the given degree (Y[k] for k < (degree + 1)^2).
inline void sh_basis_to(int degree, const vec3 &dir, double Y[16]) {
  if (degree >= 2) {
    gaussian_field::sh_basis(dir, Y);
    return;
  }
  Y[0] = kC0;
  if (degree == 1) {
    Y[1] = -kC1 * dir.y();
    Y[2] = kC1 * dir.z();
    Y[3] = -kC1 * dir.x();
  }
}

// Branch probabilities of the light hierarchy, reused along one ray.
struct branch_memo {
  const void *owner = nullptr;
  uint32_t gen = 0;
  std::vector<uint32_t> stamp;
  std::vector<double> prob;
};
thread_local branch_memo t_memo;

} // namespace

void gaussian_field::memo_begin() const {
  if (t_memo.owner != this || t_memo.stamp.size() != light_nodes_.size()) {
    t_memo.owner = this;
    t_memo.stamp.assign(light_nodes_.size(), 0);
    t_memo.prob.assign(light_nodes_.size(), 0.0);
    t_memo.gen = 0;
  }
  if (++t_memo.gen == 0) { // wrapped: clear stamps
    std::fill(t_memo.stamp.begin(), t_memo.stamp.end(), 0);
    t_memo.gen = 1;
  }
}

// A heuristic estimate of node k's contribution at x; it only has to be the
// same in select_local and select_pmf_local. Distance: clamped below by the
// node's half-diagonal. Emitter (tree_emitter, tree): far nodes (beyond twice
// their half-diagonal) by the Cauchy-Schwarz bound sqrt(W w^T Q w) on their
// Gaussians' projected areas toward x, times their power-weighted SH
// radiance toward x over the view-independent one; near nodes by their
// direction-averaged emission Phi / 4 pi. Receiver (tree): the cosine bound.
double gaussian_field::node_importance(int k, const point3 &x, const vec3 &n) const {
  const node &nd = light_nodes_[static_cast<size_t>(k)];
  const size_t kk = static_cast<size_t>(k);
  point3 c;
  vec3 h;
  for (int a = 0; a < 3; ++a) {
    c[a] = 0.5 * (nd.lo[a] + nd.hi[a]);
    h[a] = 0.5 * (nd.hi[a] - nd.lo[a]);
  }
  const double r2 = h.length_squared();
  const vec3 v = c - x;
  const double d2 = v.length_squared();
  if (selection_ == selection::tree_distance)
    return node_power_[kk] / std::max(d2, r2);
  double e = node_power_[kk] / (4.0 * PI);
  if (d2 > 4.0 * r2) {
    const vec3 w = v / std::sqrt(d2);
    const float *q = &node_q_[kk * 6];
    const double quad = q[0] * w.x() * w.x() + q[3] * w.y() * w.y() + q[5] * w.z() * w.z() +
                        2.0 * (q[1] * w.x() * w.y() + q[2] * w.x() * w.z() + q[4] * w.y() * w.z());
    e = std::sqrt(std::max(0.0, node_w_[kk] * quad));
    if (degree_ > 0 && node_shw_[kk] > 0.0f) {
      double Y[16];
      sh_basis_to(degree_, w, Y);
      const float *sh = &node_sh_[kk * 16];
      const int nb = (degree_ + 1) * (degree_ + 1);
      double dir = 0.0;
      for (int b = 0; b < nb; ++b)
        dir += Y[b] * sh[b];
      const double base = kC0 * sh[0] / node_shw_[kk] + 0.5;
      const double toward = dir / node_shw_[kk] + 0.5;
      if (base > 0.0)
        e *= std::max(toward, 0.1 * base) / base;
    }
  }
  double imp = e / std::max(d2, r2);
  if (selection_ == selection::tree)
    imp *= cosine_bound(n, x, c, h);
  return imp;
}

// Gaussian g's estimated contribution at x: with the emitter terms, its
// exact projected area 2 pi |M w| / |det M| and the luminance of its SH
// radiance toward x (linear in the SH, so before the per-channel clamp;
// floored at a tenth of the view-independent one, so view-dependent
// Gaussians are not ruled out by one direction), over the clamped squared
// distance; inside its support, its direction-averaged emission.
double gaussian_field::leaf_weight(int gi, const point3 &x, const vec3 &n) const {
  const size_t g = static_cast<size_t>(gi);
  const gaussian &G = g_[g];
  point3 m;
  vec3 h;
  for (int a = 0; a < 3; ++a) {
    m[a] = G.mean[a];
    h[a] = 0.5 * (box_hi_[g * 3 + a] - box_lo_[g * 3 + a]);
  }
  const double r2 = h.length_squared();
  const vec3 v = m - x;
  const double d2 = v.length_squared();
  if (selection_ == selection::tree_distance)
    return g_power_[g] / std::max(d2, r2);
  double e = g_power_[g] / (4.0 * PI);
  if (d2 > r2) {
    const vec3 w = v / std::sqrt(d2);
    const float *M = G.whiten;
    double mw2 = 0.0;
    for (int r = 0; r < 3; ++r) {
      const double row = M[r * 3] * w.x() + M[r * 3 + 1] * w.y() + M[r * 3 + 2] * w.z();
      mw2 += row * row;
    }
    const double area = 2.0 * PI * std::sqrt(mw2) / g_det_[g];
    const double lum_dc = g_lum_dc_[g];
    double lum = lum_dc;
    if (degree_ > 0) {
      double Y[16];
      sh_basis_to(degree_, w, Y);
      const int nb = (degree_ + 1) * (degree_ + 1);
      const float *ls = &g_lum_sh_[g * static_cast<size_t>(nb)];
      lum = 0.5;
      for (int b = 0; b < nb; ++b)
        lum += Y[b] * ls[b];
      lum = to_radiance(std::max(0.0, lum));
    }
    e = G.opacity * g_keep_[g] * area * std::max(lum, 0.1 * lum_dc);
  }
  double imp = e / std::max(d2, r2);
  if (selection_ == selection::tree)
    imp *= cosine_bound(n, x, m, h);
  return imp;
}

int gaussian_field::select_local(const point3 &x, const vec3 &n, double u, double &pmf) const {
  pmf = 0.0;
  if (light_order_.empty() || !(total_power_ > 0.0))
    return -1;
  if (scales_.id) {
    const weights &t = weigh(x, n);
    const double total = t.before.back(), goal = u * total;
    if (!(total > 0.0))
      return -1;
    const size_t b = std::min<size_t>(static_cast<size_t>(std::upper_bound(t.before.begin(), t.before.end(), goal) - t.before.begin()), t.before.size() - 1) - 1;
    double sum = t.before[b];
    size_t chosen = b * kBlock;
    for (size_t i = chosen; i < (b + 1) * kBlock && !(goal < sum); ++i)
      if (t.weight[i] > 0.0f) {
        chosen = i;
        sum += t.weight[i];
      }
    pmf = t.weight[chosen] / total;
    return pmf > 0.0 ? static_cast<int>(chosen) : -1;
  }
  if (same_everywhere()) {
    size_t i = select_.sample_discrete(u, pmf);
    return static_cast<int>(i);
  }
  int k = 0;
  double p = 1.0;
  while (light_nodes_[static_cast<size_t>(k)].count == 0) {
    const int left = k + 1, right = light_nodes_[static_cast<size_t>(k)].first;
    const double il = node_importance(left, x, n), ir = node_importance(right, x, n);
    if (!(il + ir > 0.0))
      return -1;
    const double pl = il / (il + ir);
    if (u < pl) {
      k = left;
      u = u / pl;
      p *= pl;
    } else {
      k = right;
      u = (u - pl) / (1.0 - pl);
      p *= 1.0 - pl;
    }
    u = std::min(u, ONE_MINUS_EPSILON);
  }
  const node &leaf = light_nodes_[static_cast<size_t>(k)];
  // Leaves hold up to 4 Gaussians unless their centroids coincide.
  double weights[16];
  const bool cached = leaf.count <= 16;
  double total = 0.0;
  for (int i = leaf.first; i < leaf.first + leaf.count; ++i) {
    const double w = leaf_weight(light_order_[static_cast<size_t>(i)], x, n);
    if (cached)
      weights[i - leaf.first] = w;
    total += w;
  }
  if (!(total > 0.0))
    return -1;
  // The last Gaussian with positive weight absorbs round-off in u.
  double acc = 0.0, chosen_w = 0.0;
  int chosen = -1;
  for (int i = leaf.first; i < leaf.first + leaf.count; ++i) {
    const int g = light_order_[static_cast<size_t>(i)];
    const double w = cached ? weights[i - leaf.first] : leaf_weight(g, x, n);
    if (w <= 0.0)
      continue;
    chosen = g;
    chosen_w = w;
    acc += w / total;
    if (u < acc)
      break;
  }
  pmf = p * chosen_w / total;
  return chosen;
}

double gaussian_field::select_pmf_local(int i, const point3 &x, const vec3 &n, bool memo) const {
  if (i < 0 || static_cast<size_t>(i) >= g_.size() || !(total_power_ > 0.0))
    return 0.0;
  if (scales_.id) {
    const weights &t = weigh(x, n);
    return t.before.back() > 0.0 ? t.weight[static_cast<size_t>(i)] / t.before.back() : 0.0;
  }
  if (same_everywhere())
    return select_.discrete_pmf(static_cast<size_t>(i));
  int k = leaf_of_[static_cast<size_t>(i)];
  if (k < 0)
    return 0.0; // light sampling does not cover it
  const node &leaf = light_nodes_[static_cast<size_t>(k)];
  double total = 0.0, own = 0.0;
  for (int j = leaf.first; j < leaf.first + leaf.count; ++j) {
    const int g = light_order_[static_cast<size_t>(j)];
    const double w = leaf_weight(g, x, n);
    total += w;
    if (g == i)
      own = w;
  }
  if (!(total > 0.0))
    return 0.0;
  double p = own / total;
  while (parent_[static_cast<size_t>(k)] >= 0) {
    const size_t kk = static_cast<size_t>(k);
    double branch;
    if (memo && t_memo.stamp[kk] == t_memo.gen) {
      branch = t_memo.prob[kk];
    } else {
      const int par = parent_[kk];
      const int left = par + 1, right = light_nodes_[static_cast<size_t>(par)].first;
      const double il = node_importance(left, x, n), ir = node_importance(right, x, n);
      branch = il + ir > 0.0 ? (k == left ? il : ir) / (il + ir) : 0.0;
      if (memo) {
        t_memo.stamp[kk] = t_memo.gen;
        t_memo.prob[kk] = branch;
      }
    }
    if (branch == 0.0)
      return 0.0;
    p *= branch;
    k = parent_[kk];
  }
  return p;
}

int gaussian_field::select_gaussian(const point3 &x, double u, double &pmf, const vec3 &n) const {
  return select_local(point_to_local(x), normal_to_local(n), u, pmf);
}

double gaussian_field::select_pmf(int i, const point3 &x, const vec3 &n) const {
  return select_pmf_local(i, point_to_local(x), normal_to_local(n));
}

namespace {

// The density of the direction w of a point drawn from a Gaussian, seen from
// o. a = M (o - mu), b = M w: along the ray the whitened distance is
// |a + t b|^2 = beta^2 (t - t*)^2 + d^2. With u = beta (t - t*),
//   p = (2 pi)^-3/2 |det M| e^{-d^2/2} / beta
//       * [ (t*^2 + 1/beta^2) I0 + (t*/beta) e^{-u0^2/2} ],
// u0 = -beta t*, I0 = integral_{u0}^inf e^{-u^2/2} du.
// Takes |det M|, e^{-d^2/2}, beta^2 and t*.
inline double line_density(double det, double response, double bb, double ts) {
  static const double c = std::pow(2.0 * PI, -1.5), whole = std::sqrt(2.0 * PI);
  const double beta = std::sqrt(bb), u0 = -beta * ts;
  // Beyond 8.5 standard deviations ahead of o the integral is complete to
  // double precision.
  const double bracket =
      u0 < -8.5 ? (ts * ts + 1.0 / bb) * whole
                : (ts * ts + 1.0 / bb) * 0.5 * whole * std::erfc(u0 / std::sqrt(2.0)) +
                      (ts / beta) * std::exp(-0.5 * u0 * u0);
  const double p = c * det * response / beta * bracket;
  return p > 0.0 ? p : 0.0; // round-off when the Gaussian is far behind
}

} // namespace

double gaussian_field::direction_pdf_local(const gaussian &g, const point3 &o,
                                           const vec3 &w) const {
  double a[3], b[3], M[9];
  for (int k = 0; k < 9; ++k)
    M[k] = g.whiten[k];
  const double rel[3] = {o.x() - g.mean[0], o.y() - g.mean[1], o.z() - g.mean[2]};
  for (int r = 0; r < 3; ++r) {
    a[r] = M[r * 3] * rel[0] + M[r * 3 + 1] * rel[1] + M[r * 3 + 2] * rel[2];
    b[r] = M[r * 3] * w.x() + M[r * 3 + 1] * w.y() + M[r * 3 + 2] * w.z();
  }
  const double bb = b[0] * b[0] + b[1] * b[1] + b[2] * b[2];
  if (!(bb > 0.0))
    return 0.0;
  const double ts = -(a[0] * b[0] + a[1] * b[1] + a[2] * b[2]) / bb;
  const double p0 = a[0] + ts * b[0], p1 = a[1] + ts * b[1], p2 = a[2] + ts * b[2];
  const double d2 = p0 * p0 + p1 * p1 + p2 * p2;
  const double det = std::abs(M[0] * (M[4] * M[8] - M[5] * M[7]) -
                              M[1] * (M[3] * M[8] - M[5] * M[6]) +
                              M[2] * (M[3] * M[7] - M[4] * M[6]));
  return line_density(det, std::exp(-0.5 * d2), bb, ts);
}

double gaussian_field::emission_pdf(int i, const point3 &x, const vec3 &w, const vec3 &n) const {
  if (i < 0 || static_cast<size_t>(i) >= g_.size())
    return 0.0;
  point3 o;
  vec3 d;
  to_local(ray(x, w), o, d);
  return select_pmf_local(i, o, normal_to_local(n)) *
         direction_pdf_local(g_[static_cast<size_t>(i)], o, unit_vector(d));
}

bool gaussian_field::sample_emission(const point3 &x, const vec3 &n, double u_select,
                                     const double u[4], light_sample &out) const {
  if (g_.empty() || !(total_power_ > 0.0))
    return false;
  if (mixture_) {
    if (!mixture_->sample_emission(x, n, u_select, u, out))
      return false;
    out.dist = INF;
    out.field_index = -1;
    return true;
  }
  double pmf = 0.0;
  if (selection_ == selection::map) {
    const sampling::distribution1d *guide = guide_of(x);
    if (!guide)
      return false;
    const size_t texel = guide->sample_discrete(u_select, pmf), N = static_cast<size_t>(guide_side_);
    out.wi = square_to_sphere((static_cast<double>(texel % N) + u[0]) / static_cast<double>(N), (static_cast<double>(texel / N) + u[1]) / static_cast<double>(N));
    out.dist = INF;
    out.p = x + out.wi;
    out.n = vec3(0, 0, 0);
    out.is_delta = false;
    out.field_index = -1;
    out.whole_ray = true;
    out.li = color(1, 1, 1);
    out.pdf = pmf * static_cast<double>(N * N) / (4.0 * PI);
    return out.pdf > 0.0;
  }
  const int selected = select_local(point_to_local(x), normal_to_local(n), u_select, pmf);
  if (selected < 0 || !(pmf > 0.0))
    return false;
  const size_t i = static_cast<size_t>(selected);
  const gaussian &g = g_[i];
  // Three standard normals z (Box-Muller), then y = mu + M^-1 z.
  const double r0 = std::sqrt(-2.0 * std::log(1.0 - u[0])), a0 = 2.0 * PI * u[1];
  const double r1 = std::sqrt(-2.0 * std::log(1.0 - u[2])), a1 = 2.0 * PI * u[3];
  const double z[3] = {r0 * std::cos(a0), r0 * std::sin(a0), r1 * std::cos(a1)};
  double M[9], inv[9];
  for (int k = 0; k < 9; ++k)
    M[k] = g.whiten[k];
  if (!unwhiten(M, inv))
    return false;
  double yl[3];
  for (int r = 0; r < 3; ++r)
    yl[r] = g.mean[r] + inv[r * 3] * z[0] + inv[r * 3 + 1] * z[1] + inv[r * 3 + 2] * z[2];
  // Local -> world: position + scale * R y, with R = rot_^T.
  point3 y;
  for (int r = 0; r < 3; ++r)
    y[r] = position_[r] + scale_ * (rot_[r] * yl[0] + rot_[3 + r] * yl[1] + rot_[6 + r] * yl[2]);
  vec3 w = y - x;
  const double len = w.length();
  if (!(len > 0.0))
    return false;
  w /= len;

  // The term this direction estimates: Gaussian i at its maximum response.
  point3 o;
  vec3 d;
  to_local(ray(x, w), o, d);
  double ol[3], dl[3];
  const double rel[3] = {o.x() - g.mean[0], o.y() - g.mean[1], o.z() - g.mean[2]};
  for (int r = 0; r < 3; ++r) {
    ol[r] = M[r * 3] * rel[0] + M[r * 3 + 1] * rel[1] + M[r * 3 + 2] * rel[2];
    dl[r] = M[r * 3] * d.x() + M[r * 3 + 1] * d.y() + M[r * 3 + 2] * d.z();
  }
  const double dd = dl[0] * dl[0] + dl[1] * dl[1] + dl[2] * dl[2];
  const double t = -(ol[0] * dl[0] + ol[1] * dl[1] + ol[2] * dl[2]) / dd;
  if (!(t > 0.0))
    return false;
  const double p0 = ol[0] + t * dl[0], p1 = ol[1] + t * dl[1], p2 = ol[2] + t * dl[2];
  const double alpha = g.opacity * std::exp(-0.5 * (p0 * p0 + p1 * p1 + p2 * p2));
  if (alpha < kMinAlpha)
    return false;
  const double pdf = pmf * direction_pdf_local(g, o, unit_vector(d));
  if (!(pdf > 0.0))
    return false;
  out.wi = w;
  out.dist = t;
  out.p = x + t * w;
  out.n = vec3(0, 0, 0);
  out.is_delta = false;
  out.field_index = static_cast<int>(i);
  out.whole_ray = one_weight_per_ray();
  out.li = out.whole_ray ? color(1, 1, 1) : alpha * radiance_of(g, d);
  out.pdf = pdf;
  return true;
}

double gaussian_field::direction_pdf(const point3 &x, const vec3 &w, const vec3 &n,
                                     double *reach, double *glow) const {
  if (reach) {
    reach[0] = INF;
    reach[1] = 0.0;
  }
  if (light_nodes_.empty() || !(total_power_ > 0.0))
    return 0.0;
  if (own_directions()) {
    if (reach) {
      reach[0] = 0.0;
      reach[1] = INF;
    }
    return mixture_ ? mixture_->direction_pdf(x, w, n) : guide_pdf(x, w);
  }
  point3 o;
  vec3 d;
  to_local(ray(x, w), o, d);
  const vec3 nl = normal_to_local(n);
  const double len = d.length();
  if (!same_everywhere())
    memo_begin();
  static thread_local std::vector<hit> lights;
  lights.clear();
  // Occluded Gaussians count too: light samples are drawn from them as well.
  double sum = 0.0;
  visit(light_nodes_, light_leaves_, o, d, 0.0, INF, [&](double t, double alpha, double dd, int i) {
    const size_t k = static_cast<size_t>(i);
    sum += select_pmf_local(i, o, nl, true) *
           line_density(g_det_[k], alpha / g_[k].opacity, dd / (len * len), t * len);
    if (reach) {
      reach[0] = std::min(reach[0], t);
      reach[1] = std::max(reach[1], t);
    }
    if (glow)
      lights.push_back(hit{t, alpha, i});
  });
  if (glow) {
    std::sort(lights.begin(), lights.end(), [](const hit &a, const hit &b) {
      return a.t < b.t || (a.t == b.t && a.index < b.index);
    });
    double T = 1.0;
    *glow = 0.0;
    for (const hit &h : lights) {
      *glow += T * h.alpha * g_lum_dc_[static_cast<size_t>(h.index)];
      T *= 1.0 - h.alpha;
    }
  }
  return sum;
}

bool gaussian_field_light::sample_li(const point3 &ref, double u1, double u2,
                                     light_sample &out) const {
  return sample_li_at(ref, vec3(0, 0, 0), u1, u2, out);
}

bool gaussian_field_light::sample_li_at(const point3 &ref, const vec3 &n, double u1, double u2,
                                        light_sample &out) const {
  // Selection uses u1; the 3D point needs four more uniforms.
  const double u[4] = {u2, random_double(), random_double(), random_double()};
  return field_->sample_emission(ref, n, u1, u, out);
}

int gaussian_field::build_node(std::vector<node> &nodes, std::vector<int> &order,
                               const std::vector<float> &box_lo, const std::vector<float> &box_hi,
                               const std::vector<double> *weight, bool median, int first,
                               int count, int depth) {
  const int index = static_cast<int>(nodes.size());
  nodes.push_back(node{});
  auto centroid = [&](int g, int a) {
    return 0.5f * (box_lo[static_cast<size_t>(g) * 3 + a] + box_hi[static_cast<size_t>(g) * 3 + a]);
  };
  struct bounds {
    float lo[3] = {INFINITY, INFINITY, INFINITY}, hi[3] = {-INFINITY, -INFINITY, -INFINITY};
    double w = 0.0;
    int n = 0;
    void add(const bounds &b) {
      for (int a = 0; a < 3; ++a) {
        lo[a] = std::min(lo[a], b.lo[a]);
        hi[a] = std::max(hi[a], b.hi[a]);
      }
      w += b.w;
      n += b.n;
    }
    double cost() const {
      if (n == 0)
        return 0.0;
      const double x = hi[0] - lo[0], y = hi[1] - lo[1], z = hi[2] - lo[2];
      return w * (x * y + y * z + z * x);
    }
  };
  auto of = [&](int g) {
    bounds b;
    for (int a = 0; a < 3; ++a) {
      b.lo[a] = box_lo[static_cast<size_t>(g) * 3 + a];
      b.hi[a] = box_hi[static_cast<size_t>(g) * 3 + a];
    }
    b.w = weight ? (*weight)[static_cast<size_t>(g)] : 1.0;
    b.n = 1;
    return b;
  };
  bounds all;
  float clo[3] = {INFINITY, INFINITY, INFINITY}, chi[3] = {-INFINITY, -INFINITY, -INFINITY};
  for (int i = first; i < first + count; ++i) {
    const int g = order[static_cast<size_t>(i)];
    all.add(of(g));
    for (int a = 0; a < 3; ++a) {
      clo[a] = std::min(clo[a], centroid(g, a));
      chi[a] = std::max(chi[a], centroid(g, a));
    }
  }
  node n{};
  std::copy(all.lo, all.lo + 3, n.lo);
  std::copy(all.hi, all.hi + 3, n.hi);
  int axis = (chi[0] - clo[0] >= chi[1] - clo[1] && chi[0] - clo[0] >= chi[2] - clo[2])
                 ? 0 : (chi[1] - clo[1] >= chi[2] - clo[2] ? 1 : 2);
  if (count <= 4 || depth >= 60 || chi[axis] <= clo[axis]) {
    n.first = first;
    n.count = count;
    nodes[static_cast<size_t>(index)] = n;
    return index;
  }
  int mid = -1;
  if (!median) {
    // Binned split minimizing weight times surface area, summed over children.
    constexpr int kBins = 16;
    double best = INFINITY;
    int best_axis = -1, best_bin = -1;
    auto bin_of = [&](int g, int a) {
      const float s = (centroid(g, a) - clo[a]) / (chi[a] - clo[a]);
      return std::min(kBins - 1, std::max(0, static_cast<int>(s * kBins)));
    };
    for (int a = 0; a < 3; ++a) {
      if (chi[a] <= clo[a])
        continue;
      bounds bins[kBins], right[kBins];
      for (int i = first; i < first + count; ++i) {
        const int g = order[static_cast<size_t>(i)];
        bins[bin_of(g, a)].add(of(g));
      }
      for (int b = kBins - 1; b > 0; --b) {
        right[b - 1] = bins[b];
        if (b < kBins - 1)
          right[b - 1].add(right[b]);
      }
      bounds left;
      for (int b = 0; b + 1 < kBins; ++b) {
        left.add(bins[b]);
        if (left.n == 0 || right[b].n == 0)
          continue;
        const double c = left.cost() + right[b].cost();
        if (c < best) {
          best = c;
          best_axis = a;
          best_bin = b;
        }
      }
    }
    if (best_axis >= 0 && depth < 40)
      mid = static_cast<int>(std::partition(order.begin() + first, order.begin() + first + count,
                                            [&](int g) { return bin_of(g, best_axis) <= best_bin; }) -
                             order.begin());
  }
  if (mid <= first || mid >= first + count) {
    // Median split on the centroids.
    mid = first + count / 2;
    std::nth_element(order.begin() + first, order.begin() + mid, order.begin() + first + count,
                     [&](int a, int b) { return centroid(a, axis) < centroid(b, axis); });
  }
  build_node(nodes, order, box_lo, box_hi, weight, median, first, mid - first, depth + 1);
  // The left child always follows its parent.
  n.first = build_node(nodes, order, box_lo, box_hi, weight, median, mid, first + count - mid,
                       depth + 1);
  n.count = 0;
  nodes[static_cast<size_t>(index)] = n;
  return index;
}

template <class F>
void gaussian_field::visit(const std::vector<node> &nodes, const std::vector<slim> &leaves,
                           const point3 &o, const vec3 &d, double t_min, double t_max,
                           F &&found) const {
  if (nodes.empty())
    return;
  const double inv[3] = {1.0 / d.x(), 1.0 / d.y(), 1.0 / d.z()};
  std::vector<int> &stack = t_stack;
  stack.clear();
  stack.push_back(0);
  while (!stack.empty()) {
    const node &n = nodes[static_cast<size_t>(stack.back())];
    const int self = stack.back();
    stack.pop_back();
    double t0 = t_min, t1 = t_max;
    bool miss = false;
    for (int a = 0; a < 3 && !miss; ++a) {
      double ta = (n.lo[a] - o[a]) * inv[a];
      double tb = (n.hi[a] - o[a]) * inv[a];
      if (ta > tb)
        std::swap(ta, tb);
      if (std::isnan(ta) || std::isnan(tb)) // origin on a slab with d[a] == 0
        continue;
      t0 = std::max(t0, ta);
      t1 = std::min(t1, tb);
      miss = t0 > t1;
    }
    if (miss)
      continue;
    if (n.count == 0) {
      stack.push_back(n.first);  // right child
      stack.push_back(self + 1); // left child
      continue;
    }
    for (int i = n.first; i < n.first + n.count; ++i) {
      const slim &g = leaves[static_cast<size_t>(i)];
      const double rel[3] = {o.x() - g.mean[0], o.y() - g.mean[1], o.z() - g.mean[2]};
      double ol[3], dl[3];
      for (int r = 0; r < 3; ++r) {
        ol[r] = g.whiten[r * 3] * rel[0] + g.whiten[r * 3 + 1] * rel[1] + g.whiten[r * 3 + 2] * rel[2];
        dl[r] = g.whiten[r * 3] * d.x() + g.whiten[r * 3 + 1] * d.y() + g.whiten[r * 3 + 2] * d.z();
      }
      const double dd = dl[0] * dl[0] + dl[1] * dl[1] + dl[2] * dl[2];
      if (!(dd > 0.0))
        continue;
      const double t = -(ol[0] * dl[0] + ol[1] * dl[1] + ol[2] * dl[2]) / dd;
      if (!(t > t_min && t < t_max))
        continue;
      const double p0 = ol[0] + t * dl[0], p1 = ol[1] + t * dl[1], p2 = ol[2] + t * dl[2];
      const double d2 = p0 * p0 + p1 * p1 + p2 * p2;
      if (d2 > g.cut)
        continue;
      const double alpha = g.opacity * std::exp(-0.5 * d2);
      if (alpha >= kMinAlpha)
        found(t, alpha, dd, g.index);
    }
  }
}

void gaussian_field::collect(const point3 &o, const vec3 &d, double t_min, double t_max,
                             std::vector<hit> &out) const {
  out.clear();
  visit(nodes_, leaves_, o, d, t_min, t_max,
        [&](double t, double alpha, double, int i) { out.push_back(hit{t, alpha, i}); });
}

void gaussian_field::trace(const ray &r, double t_min, double t_max, color &radiance,
                           double &transmittance, const mis_context *mis) const {
  static thread_local std::vector<hit> hits;
  point3 o;
  vec3 d;
  to_local(r, o, d);
  collect(o, d, t_min, t_max, hits);
  std::sort(hits.begin(), hits.end(), [](const hit &a, const hit &b) {
    return a.t < b.t || (a.t == b.t && a.index < b.index);
  });
  // MIS: light densities are measured from the shading point.
  point3 mis_o;
  vec3 mis_w, mis_n;
  if (mis) {
    vec3 unused;
    to_local(ray(mis->origin, r.direction()), mis_o, unused);
    mis_w = unit_vector(d);
    mis_n = normal_to_local(mis->normal);
    if (!same_everywhere() && !hits.empty())
      memo_begin();
  }
  radiance = color(0, 0, 0);
  double T = 1.0;
  if (mis && one_weight_per_ray()) {
    // One weight for all covered Gaussians on the ray, if there are any.
    color lights(0, 0, 0);
    double pdf = 0.0;
    const auto density = [&](int i) {
      return select_pmf_local(i, mis_o, mis_n, true) *
             direction_pdf_local(g_[static_cast<size_t>(i)], mis_o, mis_w);
    };
    for (const hit &h : hits) {
      const color c = T * h.alpha * radiance_of(g_[static_cast<size_t>(h.index)], d);
      if (covered(h.index)) {
        lights += c;
        pdf += own_directions() ? 0.0 : density(h.index);
      } else {
        radiance += c;
      }
      T *= 1.0 - h.alpha;
    }
    if (!is_black(lights)) {
      // Those behind the surface the ray ends on count too, and those it skipped.
      const auto add = [&](double, double, double, int i) { pdf += density(i); };
      if (own_directions())
        pdf = direction_pdf(mis->origin, r.direction(), mis->normal);
      if (t_max < INF && !own_directions())
        visit(light_nodes_, light_leaves_, o, d, t_max, INF, add);
      if (mis->near_lights && !own_directions())
        visit(light_nodes_, light_leaves_, o, d, 0.0, t_min, add);
      radiance += ray_weight(*mis, pdf) * lights;
    }
    transmittance = T;
    return;
  }
  for (const hit &h : hits) {
    const gaussian &g = g_[static_cast<size_t>(h.index)];
    double w = 1.0;
    if (mis) {
      const double light_pdf = mis->light_pmf * select_pmf_local(h.index, mis_o, mis_n, true) *
                               direction_pdf_local(g, mis_o, mis_w);
      if (mis->nee_only)
        w = light_pdf > 0.0 ? 0.0 : 1.0;
      else if (light_pdf > 0.0)
        w = sampling::power_heuristic(mis->bsdf_pdf, light_pdf);
    }
    if (w > 0.0)
      radiance += (w * T * h.alpha) * radiance_of(g, d);
    T *= 1.0 - h.alpha;
  }
  transmittance = T;
}

double gaussian_field::transmittance(const ray &r, double t_min, double t_max,
                                     int exclude) const {
  static thread_local std::vector<hit> hits;
  point3 o;
  vec3 d;
  to_local(r, o, d);
  collect(o, d, t_min, t_max, hits);
  double T = 1.0;
  for (const hit &h : hits)
    if (h.index != exclude)
      T *= 1.0 - h.alpha;
  return T;
}

double gaussian_field::compose(const ray &r, double t_min, double t_max,
                               std::vector<term> &out) const {
  static thread_local std::vector<hit> hits;
  point3 o;
  vec3 d;
  to_local(r, o, d);
  collect(o, d, t_min, t_max, hits);
  std::sort(hits.begin(), hits.end(), [](const hit &a, const hit &b) {
    return a.t < b.t || (a.t == b.t && a.index < b.index);
  });
  out.clear();
  double T = 1.0;
  for (const hit &h : hits) {
    out.push_back({h.index, T * h.alpha, h.t});
    T *= 1.0 - h.alpha;
  }
  return 1.0 - T;
}

color gaussian_field::radiance_toward(int i, const vec3 &d) const {
  return radiance_of(g_[static_cast<size_t>(i)], normal_to_local(d));
}

int gaussian_field::sample_hit(const ray &r, double t_min, double t_max, double &t_out,
                               int exclude) const {
  if (nodes_.empty())
    return -1;
  point3 o;
  vec3 d;
  to_local(r, o, d);
  const double inv[3] = {1.0 / d.x(), 1.0 / d.y(), 1.0 / d.z()};
  double best = t_max;
  int chosen = -1;
  auto enter = [&](const node &n, double &t0) {
    t0 = t_min;
    double t1 = best;
    for (int a = 0; a < 3; ++a) {
      double ta = (n.lo[a] - o[a]) * inv[a];
      double tb = (n.hi[a] - o[a]) * inv[a];
      if (ta > tb)
        std::swap(ta, tb);
      if (std::isnan(ta) || std::isnan(tb))
        continue;
      t0 = std::max(t0, ta);
      t1 = std::min(t1, tb);
      if (t0 > t1)
        return false;
    }
    return true;
  };
  struct entry { int node; double t; };
  entry stack[64 * 2];
  int top = 0;
  double t_root;
  if (enter(nodes_[0], t_root))
    stack[top++] = {0, t_root};
  while (top > 0) {
    const entry e = stack[--top];
    if (e.t > best)
      continue; // a nearer Gaussian has stopped the ray since
    const node &n = nodes_[static_cast<size_t>(e.node)];
    if (n.count == 0) {
      const int left = e.node + 1, right = n.first;
      double tl, tr;
      const bool hl = enter(nodes_[static_cast<size_t>(left)], tl);
      const bool hr = enter(nodes_[static_cast<size_t>(right)], tr);
      // Near child on top: the sooner the ray stops, the more is skipped.
      if (hl && hr) {
        const bool left_first = tl <= tr;
        stack[top++] = left_first ? entry{right, tr} : entry{left, tl};
        stack[top++] = left_first ? entry{left, tl} : entry{right, tr};
      } else if (hl) {
        stack[top++] = {left, tl};
      } else if (hr) {
        stack[top++] = {right, tr};
      }
      continue;
    }
    for (int i = n.first; i < n.first + n.count; ++i) {
      const slim &g = leaves_[static_cast<size_t>(i)];
      if (g.index == exclude)
        continue;
      const double rel[3] = {o.x() - g.mean[0], o.y() - g.mean[1], o.z() - g.mean[2]};
      double ol[3], dl[3];
      for (int k = 0; k < 3; ++k) {
        ol[k] = g.whiten[k * 3] * rel[0] + g.whiten[k * 3 + 1] * rel[1] + g.whiten[k * 3 + 2] * rel[2];
        dl[k] = g.whiten[k * 3] * d.x() + g.whiten[k * 3 + 1] * d.y() + g.whiten[k * 3 + 2] * d.z();
      }
      const double dd = dl[0] * dl[0] + dl[1] * dl[1] + dl[2] * dl[2];
      if (!(dd > 0.0))
        continue;
      const double t = -(ol[0] * dl[0] + ol[1] * dl[1] + ol[2] * dl[2]) / dd;
      if (!(t > t_min && t < best))
        continue;
      const double p0 = ol[0] + t * dl[0], p1 = ol[1] + t * dl[1], p2 = ol[2] + t * dl[2];
      const double d2 = p0 * p0 + p1 * p1 + p2 * p2;
      if (d2 > g.cut)
        continue;
      const double alpha = g.opacity * std::exp(-0.5 * d2);
      if (alpha >= kMinAlpha && random_double() < alpha) {
        best = t;
        chosen = g.index;
      }
    }
  }
  t_out = best;
  return chosen;
}

double gaussian_field::visibility(const ray &r, double t_min, double t_max, int exclude) const {
  if (evaluation_ != evaluation::stochastic)
    return transmittance(r, t_min, t_max, exclude);
  double t;
  return sample_hit(r, t_min, t_max, t, exclude) < 0 ? 1.0 : 0.0;
}

void gaussian_field::trace_bounce(const ray &r, double t_min, double t_max, color &radiance,
                                  double &transmittance, const mis_context *mis) const {
  auto emits = [&](int i) {
    return !(g_lum_dc_[static_cast<size_t>(i)] < bounce_threshold_);
  };
  if (evaluation_ == evaluation::exact && !(bounce_threshold_ > 0.0)) {
    trace(r, t_min, t_max, radiance, transmittance, mis);
    return;
  }
  radiance = color(0, 0, 0);
  point3 o;
  vec3 d;
  to_local(r, o, d);

  int chosen = -1;
  double weight = 1.0; // T_i alpha_i over the probability of choosing i
  if (evaluation_ == evaluation::stochastic || evaluation_ == evaluation::hybrid) {
    double t;
    chosen = sample_hit(r, t_min, t_max, t);
    transmittance = chosen < 0 ? 1.0 : 0.0;
  } else {
    static thread_local std::vector<hit> hits;
    static thread_local std::vector<double> mass;
    collect(o, d, t_min, t_max, hits);
    std::sort(hits.begin(), hits.end(), [](const hit &a, const hit &b) {
      return a.t < b.t || (a.t == b.t && a.index < b.index);
    });
    mass.resize(hits.size());
    double T = 1.0, sum = 0.0;
    for (size_t k = 0; k < hits.size(); ++k) {
      // The view-independent luminance stands in for the radiance; the
      // offset keeps every Gaussian that may be bright from this side.
      mass[k] = emits(hits[k].index)
                    ? T * hits[k].alpha * (g_lum_dc_[static_cast<size_t>(hits[k].index)] + 0.05)
                    : 0.0;
      sum += mass[k];
      T *= 1.0 - hits[k].alpha;
    }
    transmittance = T;
    if (sum > 0.0) {
      double u = random_double() * sum;
      for (size_t k = 0; k < hits.size(); ++k) {
        if (!(mass[k] > 0.0))
          continue;
        chosen = hits[k].index;
        weight = sum / (g_lum_dc_[static_cast<size_t>(chosen)] + 0.05);
        u -= mass[k];
        if (u < 0.0)
          break;
      }
    }
  }
  if (chosen < 0 || !emits(chosen))
    return;
  const gaussian &g = g_[static_cast<size_t>(chosen)];
  if (mis && one_weight_per_ray()) {
    if (covered(chosen))
      weight *= ray_weight(*mis, direction_pdf(mis->origin, r.direction(), mis->normal));
  } else if (mis) {
    point3 mis_o;
    vec3 unused;
    to_local(ray(mis->origin, r.direction()), mis_o, unused);
    const double light_pdf = mis->light_pmf *
                             select_pmf_local(chosen, mis_o, normal_to_local(mis->normal)) *
                             direction_pdf_local(g, mis_o, unit_vector(d));
    if (mis->nee_only)
      weight *= light_pdf > 0.0 ? 0.0 : 1.0;
    else if (light_pdf > 0.0)
      weight *= sampling::power_heuristic(mis->bsdf_pdf, light_pdf);
  }
  if (weight > 0.0)
    radiance = weight * radiance_of(g, d);
}

double gaussian_field::ray_weight(const mis_context &mis, double direction_pdf) {
  const double light_pdf = mis.light_pmf * direction_pdf;
  if (!(light_pdf > 0.0))
    return 1.0;
  return mis.nee_only ? 0.0 : sampling::power_heuristic(mis.bsdf_pdf, light_pdf);
}

void gaussian_field::trace_light_sample(const ray &r, double t_min, double t_max,
                                        color &radiance) const {
  static thread_local std::vector<hit> hits;
  radiance = color(0, 0, 0);
  point3 o;
  vec3 d;
  to_local(r, o, d);
  auto emits = [&](int i) {
    return covered(i) && !(g_lum_dc_[static_cast<size_t>(i)] < bounce_threshold_);
  };
  if (evaluation_ == evaluation::stochastic) {
    double t;
    const int i = sample_hit(r, t_min, t_max, t);
    if (i >= 0 && emits(i))
      radiance = radiance_of(g_[static_cast<size_t>(i)], d);
    return;
  }
  collect(o, d, t_min, t_max, hits);
  std::sort(hits.begin(), hits.end(), [](const hit &a, const hit &b) {
    return a.t < b.t || (a.t == b.t && a.index < b.index);
  });
  double T = 1.0;
  for (const hit &h : hits) {
    if (emits(h.index))
      radiance += T * h.alpha * radiance_of(g_[static_cast<size_t>(h.index)], d);
    T *= 1.0 - h.alpha;
  }
}

vec3 gaussian_field::surface_normal(int i, double *thickness) const {
  // Rows of the whitening matrix are the principal axes over their standard
  // deviations: the longest row is the shortest axis.
  const float *M = g_[static_cast<size_t>(i)].whiten;
  int best = 0;
  double best_len = 0.0;
  for (int k = 0; k < 3; ++k) {
    const double l = std::sqrt(static_cast<double>(M[k * 3]) * M[k * 3] +
                               static_cast<double>(M[k * 3 + 1]) * M[k * 3 + 1] +
                               static_cast<double>(M[k * 3 + 2]) * M[k * 3 + 2]);
    if (l > best_len) {
      best_len = l;
      best = k;
    }
  }
  double l[3] = {M[best * 3] / best_len, M[best * 3 + 1] / best_len, M[best * 3 + 2] / best_len};
  if (thickness)
    *thickness = scale_ / best_len;
  if (!normals_.empty())
    std::copy_n(&normals_[3 * static_cast<size_t>(i)], 3, l);
  return vec3(rot_[0] * l[0] + rot_[3] * l[1] + rot_[6] * l[2],
              rot_[1] * l[0] + rot_[4] * l[1] + rot_[7] * l[2],
              rot_[2] * l[0] + rot_[5] * l[1] + rot_[8] * l[2]);
}

void gaussian_field::smooth_normals(double radius) {
  // The covariance of the mixture of the Gaussians around each one: the spread
  // of their means and their own covariances. Weights: opacity times area
  // (product of the two longest axes), falling to zero at the radius. A
  // Gaussian without neighbours keeps its own shortest axis.
  const double reach = radius / scale_;
  const size_t n = g_.size();
  std::vector<double> cov(6 * n), weight(n); // xx, xy, xz, yy, yz, zz
  std::unordered_map<int64_t, std::vector<int>> cells;
  const auto cell = [&](const float *x, int k) {
    return static_cast<int64_t>(std::floor(x[k] / reach));
  };
  const auto key = [](int64_t x, int64_t y, int64_t z) {
    constexpr int64_t mask = (int64_t{1} << 21) - 1;
    return (x & mask) << 42 | (y & mask) << 21 | (z & mask);
  };
  for (size_t i = 0; i < n; ++i) {
    const gaussian &g = g_[i];
    double s[3];
    for (int k = 0; k < 3; ++k) { // rows of M: axes over their standard deviations
      const float *a = &g.whiten[3 * k];
      const double inv2 = static_cast<double>(a[0]) * a[0] + static_cast<double>(a[1]) * a[1] +
                          static_cast<double>(a[2]) * a[2];
      s[k] = 1.0 / std::sqrt(inv2);
      for (int r = 0, e = 0; r < 3; ++r)
        for (int c = r; c < 3; ++c, ++e)
          cov[6 * i + static_cast<size_t>(e)] += static_cast<double>(a[r]) * a[c] / (inv2 * inv2);
    }
    weight[i] = g.opacity * s[0] * s[1] * s[2] / std::min({s[0], s[1], s[2]});
    cells[key(cell(g.mean, 0), cell(g.mean, 1), cell(g.mean, 2))].push_back(static_cast<int>(i));
  }
  std::vector<float> out(3 * n);
  for (size_t i = 0; i < n; ++i) {
    const float *x = g_[i].mean;
    double w = 0.0, first[3] = {0, 0, 0}, second[6] = {0, 0, 0, 0, 0, 0}; // moments around x
    for (int64_t a = -1; a <= 1; ++a)
      for (int64_t b = -1; b <= 1; ++b)
        for (int64_t c = -1; c <= 1; ++c) {
          const auto found = cells.find(key(cell(x, 0) + a, cell(x, 1) + b, cell(x, 2) + c));
          if (found == cells.end())
            continue;
          for (const int j : found->second) {
            const float *y = g_[static_cast<size_t>(j)].mean;
            const double d[3] = {static_cast<double>(y[0]) - x[0], static_cast<double>(y[1]) - x[1],
                                 static_cast<double>(y[2]) - x[2]};
            const double near = 1.0 - (d[0] * d[0] + d[1] * d[1] + d[2] * d[2]) / (reach * reach);
            if (!(near > 0.0))
              continue;
            const double wj = near * weight[static_cast<size_t>(j)];
            w += wj;
            for (int r = 0, e = 0; r < 3; ++r) {
              first[r] += wj * d[r];
              for (int q = r; q < 3; ++q, ++e)
                second[e] += wj * (d[r] * d[q] + cov[6 * static_cast<size_t>(j) + static_cast<size_t>(e)]);
            }
          }
        }
    double A[9], axis[3];
    for (int r = 0, e = 0; r < 3; ++r)
      for (int q = r; q < 3; ++q, ++e)
        A[r * 3 + q] = A[q * 3 + r] = second[e] / w - first[r] * first[q] / (w * w);
    smallest_axis(A, axis);
    for (int k = 0; k < 3; ++k)
      out[3 * i + static_cast<size_t>(k)] = static_cast<float>(axis[k]);
  }
  normals_ = std::move(out);
}

void gaussian_field::as_point_light(int i, point3 &p, color &radiance, double &area) const {
  const gaussian &g = g_[static_cast<size_t>(i)];
  for (int r = 0; r < 3; ++r)
    p[r] = position_[r] + scale_ * (rot_[r] * g.mean[0] + rot_[3 + r] * g.mean[1] +
                                    rot_[6 + r] * g.mean[2]);
  double inv_s2 = 0.0;
  for (int k = 0; k < 9; ++k)
    inv_s2 += static_cast<double>(g.whiten[k]) * g.whiten[k];
  area = 2.0 * PI * g.opacity / g_det_[static_cast<size_t>(i)] * std::sqrt(inv_s2 / 3.0) *
         scale_ * scale_;
  for (int c = 0; c < 3; ++c)
    radiance[c] = to_radiance(std::max(0.0, kC0 * g.sh[c] + 0.5));
}

aabb gaussian_field::world_bounds() const {
  if (nodes_.empty())
    return aabb(position_, position_);
  const node &root = nodes_[0];
  point3 lo(INFINITY, INFINITY, INFINITY), hi(-INFINITY, -INFINITY, -INFINITY);
  for (int c = 0; c < 8; ++c) {
    const double l[3] = {(c & 1) ? root.hi[0] : root.lo[0], (c & 2) ? root.hi[1] : root.lo[1],
                         (c & 4) ? root.hi[2] : root.lo[2]};
    // x_world = position + scale * R l, with R = rot_^T.
    double w[3];
    for (int i = 0; i < 3; ++i)
      w[i] = position_[i] + scale_ * (rot_[i] * l[0] + rot_[3 + i] * l[1] + rot_[6 + i] * l[2]);
    lo = point3(std::min(lo.x(), w[0]), std::min(lo.y(), w[1]), std::min(lo.z(), w[2]));
    hi = point3(std::max(hi.x(), w[0]), std::max(hi.y(), w[1]), std::max(hi.z(), w[2]));
  }
  return aabb(lo, hi);
}
