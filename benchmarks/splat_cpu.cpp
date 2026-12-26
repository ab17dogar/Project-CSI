// 3D Gaussian Splatting's compositing on a CPU, with gradients: what gsplat does
// on an NVIDIA GPU, for train_gaussians.py --device cpu, which compiles this file.
//
// A Gaussian's response at a pixel is opacity * exp(-e / 2), with e from its
// shape: of its projection to the screen (u v and the inverse covariance a b c),
// or along the pixel's ray d = ((x - cx) / fx, (y - cy) / fy, 1), where it is the
// squared distance of the line o + t W d to 0 (W, 3 x 3 by rows, and o). As in
// gsplat, responses below 1/255 count as nothing, and a pixel is finished before
// less than 1e-4 of what lies behind would still show.
//
// Gaussians come sorted from front to back, each with the box of pixels it may
// touch. Tiles are independent; within one, every Gaussian visits its pixels.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <vector>

#include <omp.h>

namespace {

constexpr int TILE = 32;
constexpr float FAINT = 1.0f / 255.0f, DONE = 1e-4f, MOST = 0.999f;

struct scene {
  int n, width, height, channels, rays; // rays: shape is W and o (12 numbers), else u v a b c
  const int32_t *box;                   // n x 4: x0 y0 x1 y1, the last two exclusive
  const float *shape, *opacity, *color; // n x 12 or n x 5, n, n x channels
  const float *camera;                  // fx fy cx cy
  int shape_size() const { return rays ? 12 : 5; }
};

struct bins {
  int across, down;
  std::vector<int32_t> first, list; // Gaussians of each tile, front to back
};

bins sort_into_tiles(const scene &s) {
  bins b;
  b.across = (s.width + TILE - 1) / TILE;
  b.down = (s.height + TILE - 1) / TILE;
  b.first.assign(static_cast<size_t>(b.across) * b.down + 1, 0);
  auto each = [&](auto &&f) {
    for (int i = 0; i < s.n; ++i) {
      const int32_t *q = s.box + 4 * i;
      for (int y = q[1] / TILE; y <= (q[3] - 1) / TILE; ++y)
        for (int x = q[0] / TILE; x <= (q[2] - 1) / TILE; ++x)
          f(static_cast<size_t>(y) * b.across + x, i);
    }
  };
  each([&](size_t t, int) { ++b.first[t + 1]; });
  for (size_t t = 1; t < b.first.size(); ++t)
    b.first[t] += b.first[t - 1];
  b.list.resize(static_cast<size_t>(b.first.back()));
  std::vector<int32_t> at(b.first.begin(), b.first.end() - 1);
  each([&](size_t t, int i) { b.list[static_cast<size_t>(at[t]++)] = i; });
  return b;
}

// The part of a Gaussian's box in a tile, and its responses there.
struct piece {
  int g, x0, x1, y0, y1; // relative to the tile
  size_t at;             // of its first response, row by row
};

struct tile_state {
  alignas(64) float left[TILE * TILE]; // light from behind that still gets through
  alignas(64) float open[TILE * TILE]; // 1, or 0 once the pixel is finished
};

// e of one Gaussian along a row of pixels.
inline void row_distance(const scene &s, const float *q, float px, float py, int count, float *e) {
  if (!s.rays) {
    const float dy = py - q[1], a = q[2], b = 2.0f * q[3] * dy, c = q[4] * dy * dy;
#pragma omp simd
    for (int k = 0; k < count; ++k) {
      const float dx = px + static_cast<float>(k) - q[0];
      e[k] = (a * dx + b) * dx + c;
    }
    return;
  }
  const float dy = (py - s.camera[3]) / s.camera[1], fx = 1.0f / s.camera[0], x0 = (px - s.camera[2]) * fx;
  const float r0 = q[1] * dy + q[2], r1 = q[4] * dy + q[5], r2 = q[7] * dy + q[8];
  // Not |o|^2 - (o w)^2 / |w|^2: for a thin Gaussian these are huge and nearly equal.
#pragma omp simd
  for (int k = 0; k < count; ++k) {
    const float dx = x0 + static_cast<float>(k) * fx;
    const float w0 = q[0] * dx + r0, w1 = q[3] * dx + r1, w2 = q[6] * dx + r2;
    const float t = (q[9] * w0 + q[10] * w1 + q[11] * w2) / (w0 * w0 + w1 * w1 + w2 * w2);
    const float p0 = q[9] - t * w0, p1 = q[10] - t * w1, p2 = q[11] - t * w2;
    e[k] = p0 * p0 + p1 * p1 + p2 * p2;
  }
}

// Front to back through one tile. visit(piece, row, y, alpha, left): the
// responses of a row (0 where it does not count) and the light left before it.
template <class F> void composite(const scene &s, const bins &b, int tx, int ty, tile_state &st, F &&visit) {
  const int X = tx * TILE, Y = ty * TILE, W = std::min(TILE, s.width - X), H = std::min(TILE, s.height - Y);
  for (int k = 0; k < TILE * TILE; ++k)
    st.left[k] = 1.0f, st.open[k] = k % TILE < W && k / TILE < H ? 1.0f : 0.0f;
  const size_t t = static_cast<size_t>(ty) * b.across + tx;
  alignas(64) float alpha[TILE], before[TILE];
  size_t at = 0;
  for (int32_t j = b.first[t]; j < b.first[t + 1]; ++j) {
    if ((j - b.first[t]) % 16 == 15) { // is anything left to see?
      float open = 0.0f;
#pragma omp simd reduction(+ : open)
      for (int k = 0; k < TILE * TILE; ++k)
        open += st.open[k];
      if (open == 0.0f)
        return;
    }
    const int g = b.list[static_cast<size_t>(j)];
    const int32_t *q = s.box + 4 * g;
    const piece p{g, std::max(q[0] - X, 0), std::min(q[2] - X, W), std::max(q[1] - Y, 0), std::min(q[3] - Y, H), at};
    const int count = p.x1 - p.x0;
    const float o = s.opacity[g];
    for (int y = p.y0; y < p.y1; ++y) {
      row_distance(s, s.shape + static_cast<size_t>(s.shape_size()) * g, X + p.x0 + 0.5f, Y + y + 0.5f, count, alpha);
      float *left = st.left + y * TILE + p.x0, *open = st.open + y * TILE + p.x0;
#pragma omp simd
      for (int k = 0; k < count; ++k) {
        float a = std::min(o * std::exp(-0.5f * alpha[k]), MOST);
        a = a >= FAINT ? a * open[k] : 0.0f;
        const float next = left[k] * (1.0f - a);
        const bool last = next <= DONE;
        open[k] = last ? 0.0f : open[k];
        a = last ? 0.0f : a;
        alpha[k] = a;
        before[k] = left[k];
        left[k] = last ? left[k] : next;
      }
      visit(p, y, count, alpha, before);
    }
    at += static_cast<size_t>(count) * (p.y1 - p.y0);
  }
}

} // namespace

extern "C" {

// channels x height x width, weighted by g (m numbers) along both axes, where it fits in.
void blur_forward(int channels, int height, int width, int m, const float *g, const float *in, float *out) {
  const int H = height - m + 1, W = width - m + 1;
#pragma omp parallel for collapse(2) schedule(static)
  for (int c = 0; c < channels; ++c)
    for (int y = 0; y < H; ++y) {
      std::vector<float> row(static_cast<size_t>(width), 0.0f);
      for (int j = 0; j < m; ++j) {
        const float *a = in + (static_cast<size_t>(c) * height + y + j) * width;
#pragma omp simd
        for (int x = 0; x < width; ++x)
          row[static_cast<size_t>(x)] += g[j] * a[x];
      }
      float *o = out + (static_cast<size_t>(c) * H + y) * W;
      std::fill(o, o + W, 0.0f);
      for (int j = 0; j < m; ++j)
#pragma omp simd
        for (int x = 0; x < W; ++x)
          o[x] += g[j] * row[static_cast<size_t>(x + j)];
    }
}

// The gradient by the input from that by the output.
void blur_backward(int channels, int height, int width, int m, const float *g, const float *by, float *out) {
  const int H = height - m + 1, W = width - m + 1;
#pragma omp parallel for collapse(2) schedule(static)
  for (int c = 0; c < channels; ++c)
    for (int y = 0; y < height; ++y) {
      std::vector<float> row(static_cast<size_t>(W), 0.0f);
      for (int j = std::max(0, y - H + 1); j < std::min(m, y + 1); ++j) {
        const float *a = by + (static_cast<size_t>(c) * H + y - j) * W;
#pragma omp simd
        for (int x = 0; x < W; ++x)
          row[static_cast<size_t>(x)] += g[j] * a[x];
      }
      float *o = out + (static_cast<size_t>(c) * height + y) * width;
      std::fill(o, o + width, 0.0f);
      for (int j = 0; j < m; ++j)
#pragma omp simd
        for (int x = 0; x < W; ++x)
          o[x + j] += g[j] * row[static_cast<size_t>(x)];
    }
}

// image: height x width x channels, opaque: height x width.
void splat_forward(int n, int width, int height, int channels, int rays, const int32_t *box, const float *shape,
                   const float *opacity, const float *color, const float *camera, const float *behind, float *image, float *opaque) {
  const scene s{n, width, height, channels, rays, box, shape, opacity, color, camera};
  const bins b = sort_into_tiles(s);
#pragma omp parallel
  {
    tile_state st;
    std::vector<float> sum(static_cast<size_t>(channels) * TILE * TILE);
#pragma omp for schedule(dynamic) collapse(2)
    for (int ty = 0; ty < b.down; ++ty)
      for (int tx = 0; tx < b.across; ++tx) {
        std::fill(sum.begin(), sum.end(), 0.0f);
        composite(s, b, tx, ty, st, [&](const piece &p, int y, int count, const float *alpha, const float *before) {
          for (int c = 0; c < channels; ++c) {
            const float v = color[static_cast<size_t>(p.g) * channels + c];
            float *out = sum.data() + static_cast<size_t>(c) * TILE * TILE + y * TILE + p.x0;
#pragma omp simd
            for (int k = 0; k < count; ++k)
              out[k] += v * alpha[k] * before[k];
          }
        });
        for (int y = 0; y < std::min(TILE, height - ty * TILE); ++y)
          for (int x = 0; x < std::min(TILE, width - tx * TILE); ++x) {
            const size_t k = static_cast<size_t>(ty * TILE + y) * width + tx * TILE + x, m = static_cast<size_t>(y) * TILE + x;
            opaque[k] = 1.0f - st.left[m];
            for (int c = 0; c < channels; ++c)
              image[k * channels + c] = sum[static_cast<size_t>(c) * TILE * TILE + m] + (behind ? st.left[m] * behind[c] : 0.0f);
          }
      }
  }
}

// From the gradients of a loss by image and opaque to those by shape, opacity and color.
void splat_backward(int n, int width, int height, int channels, int rays, const int32_t *box, const float *shape,
                    const float *opacity, const float *color, const float *camera, const float *behind, const float *by_image,
                    const float *by_opaque, float *by_shape, float *by_opacity, float *by_color) {
  const scene s{n, width, height, channels, rays, box, shape, opacity, color, camera};
  const bins b = sort_into_tiles(s);
  const int Q = s.shape_size(), each = Q + 1 + channels;
  const int threads = omp_get_max_threads();
  std::vector<std::vector<float>> own(static_cast<size_t>(threads));
#pragma omp parallel num_threads(threads)
  {
    std::vector<float> &sum = own[static_cast<size_t>(omp_get_thread_num())];
    sum.assign(static_cast<size_t>(n) * each, 0.0f);
    tile_state st;
    std::vector<piece> pieces;
    std::vector<float> alphas, befores;
    alignas(64) float back[TILE * TILE], gray[TILE];
#pragma omp for schedule(dynamic) collapse(2)
    for (int ty = 0; ty < b.down; ++ty)
      for (int tx = 0; tx < b.across; ++tx) {
        pieces.clear();
        alphas.clear();
        befores.clear();
        composite(s, b, tx, ty, st, [&](const piece &p, int y, int count, const float *alpha, const float *before) {
          if (y == p.y0)
            pieces.push_back(p);
          alphas.insert(alphas.end(), alpha, alpha + count);
          befores.insert(befores.end(), before, before + count);
        });
        const int X = tx * TILE, Y = ty * TILE, W = std::min(TILE, width - X), H = std::min(TILE, height - Y);
        // back: the gradient times the picture of everything behind. By a
        // response: what it adds instead of that, times the light left.
        for (int y = 0; y < H; ++y)
          for (int x = 0; x < W; ++x) {
            const float *g = by_image + (static_cast<size_t>(Y + y) * width + X + x) * channels;
            float v = 0.0f;
            for (int c = 0; behind && c < channels; ++c)
              v += g[c] * behind[c];
            back[y * TILE + x] = v;
          }
        for (size_t j = pieces.size(); j-- > 0;) {
          const piece &p = pieces[j];
          const int count = p.x1 - p.x0;
          const float *q = shape + static_cast<size_t>(Q) * p.g, *col = color + static_cast<size_t>(p.g) * channels;
          float *out = sum.data() + static_cast<size_t>(p.g) * each;
          float total = 0.0f, d[12] = {0};
          for (int y = p.y0; y < p.y1; ++y) {
            const float *alpha = alphas.data() + p.at + static_cast<size_t>(y - p.y0) * count, *before = befores.data() + p.at + static_cast<size_t>(y - p.y0) * count;
            const size_t row = static_cast<size_t>(Y + y) * width + X + p.x0;
            const float *g = by_image + row * channels, *go = by_opaque + row;
            float *bk = back + y * TILE + p.x0;
            for (int k = 0; k < count; ++k)
              gray[k] = go[k];
            for (int c = 0; c < channels; ++c) {
              const float v = col[c];
              float by = 0.0f;
#pragma omp simd reduction(+ : by)
              for (int k = 0; k < count; ++k) {
                gray[k] += g[k * channels + c] * v;
                by += g[k * channels + c] * alpha[k] * before[k];
              }
              out[Q + 1 + c] += by;
            }
            // By e: -alpha / 2 times the gradient by alpha.
            const float py = Y + y + 0.5f, px = X + p.x0 + 0.5f;
            alignas(64) float by_e[TILE];
#pragma omp simd reduction(+ : total)
            for (int k = 0; k < count; ++k) {
              const float v = alpha[k] * before[k] * (gray[k] - bk[k]);
              total += v;
              by_e[k] = -0.5f * v;
              bk[k] = alpha[k] * gray[k] + (1.0f - alpha[k]) * bk[k];
            }
            if (!rays) {
              const float dy = py - q[1];
              float s0 = 0, s1 = 0, s2 = 0;
#pragma omp simd reduction(+ : s0, s1, s2)
              for (int k = 0; k < count; ++k) {
                const float dx = px + static_cast<float>(k) - q[0];
                s0 += by_e[k];
                s1 += by_e[k] * dx;
                s2 += by_e[k] * dx * dx;
              }
              d[0] -= 2.0f * (q[2] * s1 + q[3] * dy * s0);
              d[1] -= 2.0f * (q[3] * s1 + q[4] * dy * s0);
              d[2] += s2;
              d[3] += 2.0f * dy * s1;
              d[4] += dy * dy * s0;
            } else {
              // With t that minimizes |o + t W d|, and r = o + t W d there: by o 2 r, by W 2 t r d.
              const float dy = (py - camera[3]) / camera[1], fx = 1.0f / camera[0], x0 = (px - camera[2]) * fx;
              const float r0 = q[1] * dy + q[2], r1 = q[4] * dy + q[5], r2 = q[7] * dy + q[8];
              float o0 = 0, o1 = 0, o2 = 0, w0 = 0, w1 = 0, w2 = 0, m0 = 0, m1 = 0, m2 = 0;
#pragma omp simd reduction(+ : o0, o1, o2, w0, w1, w2, m0, m1, m2)
              for (int k = 0; k < count; ++k) {
                const float dx = x0 + static_cast<float>(k) * fx;
                const float a0 = q[0] * dx + r0, a1 = q[3] * dx + r1, a2 = q[6] * dx + r2;
                const float t = -(q[9] * a0 + q[10] * a1 + q[11] * a2) / (a0 * a0 + a1 * a1 + a2 * a2);
                const float f = 2.0f * by_e[k], f0 = f * (q[9] + t * a0), f1 = f * (q[10] + t * a1), f2 = f * (q[11] + t * a2);
                o0 += f0, o1 += f1, o2 += f2;
                w0 += t * f0, w1 += t * f1, w2 += t * f2;
                m0 += t * f0 * dx, m1 += t * f1 * dx, m2 += t * f2 * dx;
              }
              const float add[12] = {m0, w0 * dy, w0, m1, w1 * dy, w1, m2, w2 * dy, w2, o0, o1, o2};
              for (int k = 0; k < 12; ++k)
                d[k] += add[k];
            }
          }
          for (int k = 0; k < Q; ++k)
            out[k] += d[k];
          out[Q] += total / opacity[p.g];
        }
      }
#pragma omp for schedule(static)
    for (int i = 0; i < n; ++i) {
      float v[64] = {0};
      for (const auto &o : own)
        if (!o.empty())
          for (int k = 0; k < each; ++k)
            v[k] += o[static_cast<size_t>(i) * each + k];
      std::memcpy(by_shape + static_cast<size_t>(i) * Q, v, sizeof(float) * Q);
      by_opacity[i] = v[Q];
      std::memcpy(by_color + static_cast<size_t>(i) * channels, v + Q + 1, sizeof(float) * channels);
    }
  }
}
}
