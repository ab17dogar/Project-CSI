
#include "world.h"
#include "aabb.h"
#include "bvh_node.h"
#include "config.h"
#include "gaussian_field.h"
#include "hdri_environment.h"
#include "light.h"
#include "light_sampler.h"
#include "point_light.h"
#include "sun.h"
#include "../util/logging.h"
#include <algorithm>
#include <cmath>
#include <iostream>
#include <random>

world::world() = default;
world::~world() = default;

int world::GetImageWidth() { return pconfig->IMAGE_WIDTH; }
int world::GetImageHeight() { return pconfig->IMAGE_HEIGHT; }

double world::GetAspectRatio() { return pconfig->ASPECT_RATIO; }

int world::GetSamplesPerPixel() { return pconfig->SAMPLES_PER_PIXEL; }

int world::GetMaxDepth() { return pconfig->MAX_DEPTH; }

AccelerationMethod world::GetAccelerationMethod() const {
  return pconfig ? pconfig->acceleration : AccelerationMethod::LINEAR;
}

// Main hit function - dispatches based on acceleration method
bool world::hit(const ray &r, double t_min, double t_max,
                hit_record &rec) const {
  if (pconfig && pconfig->acceleration == AccelerationMethod::BVH &&
      bvh_root) {
    return hitBVH(r, t_min, t_max, rec);
  }
  return hitLinear(r, t_min, t_max, rec);
}

bool world::hit_any(const ray &r, double t_min, double t_max) const {
  if (pconfig && pconfig->acceleration == AccelerationMethod::BVH &&
      bvh_root) {
    return bvh_root->hit_any(r, t_min, t_max);
  }
  for (const auto &object : objects) {
    if (object->hit_any(r, t_min, t_max))
      return true;
  }
  return false;
}

// Original linear intersection method
bool world::hitLinear(const ray &r, double t_min, double t_max,
                      hit_record &rec) const {
  hit_record temp_rec;
  bool hit_anything = false;
  auto closest_so_far = t_max;

  for (const auto &object : objects) {
    if (object->hit(r, t_min, closest_so_far, temp_rec)) {
      hit_anything = true;
      closest_so_far = temp_rec.t;
      rec = temp_rec;
    }
  }

  return hit_anything;
}

// BVH accelerated intersection
bool world::hitBVH(const ray &r, double t_min, double t_max,
                   hit_record &rec) const {
  if (!bvh_root) {
    return hitLinear(r, t_min, t_max, rec);
  }
  return bvh_root->hit(r, t_min, t_max, rec);
}

// Build BVH from current objects
void world::buildBVH() {
  if (objects.empty()) {
    std::cerr << "Warning: Cannot build BVH - no objects in scene" << std::endl;
    return;
  }

  if (!g_quiet.load())
    std::cerr << "Building BVH for " << objects.size() << " objects..."
              << std::endl;
  bvh_root = std::make_shared<bvh_node>(objects);
  if (!g_quiet.load())
    std::cerr << "BVH built: " << bvh_root->getNodeCount() << " nodes, "
              << bvh_root->getLeafCount() << " leaves, max depth "
              << bvh_root->getMaxDepth() << std::endl;
}

bool world::bounding_box(aabb &output_box) const {
  if (objects.empty()) {
    return false;
  }

  bool first_box = true;

  for (const auto &object : objects) {
    aabb obj_box;
    if (object->bounding_box(obj_box)) {
      output_box = first_box ? obj_box : surrounding_box(output_box, obj_box);
      first_box = false;
    }
  }

  return !first_box;
}

std::vector<point3> world::objectCenters(size_t most) const {
  std::vector<point3> out;
  const size_t step = std::max<size_t>(1, (objects.size() + most - 1) / most);
  for (size_t i = 0; i < objects.size(); i += step) {
    aabb box;
    if (objects[i]->bounding_box(box))
      out.push_back(0.5 * (box.min() + box.max()));
  }
  return out;
}

std::vector<point3> world::objectPoints(size_t each) const {
  std::vector<point3> out;
  for (const gaussian_field::guide &object : objectGuides(1))
    out.insert(out.end(), object.points.begin(), object.points.begin() + static_cast<std::ptrdiff_t>(std::min(each, object.points.size())));
  return out;
}

std::vector<gaussian_field::guide> world::objectGuides(int cells) const {
  std::vector<gaussian_field::guide> out;
  std::mt19937_64 random(5);
  std::uniform_real_distribution<double> uniform(0.0, 1.0);
  for (const auto &object : objects) {
    aabb box;
    if (!object->bounding_box(box))
      continue;
    std::vector<gaussian_field::guide> parts(static_cast<size_t>(cells * cells * cells));
    const vec3 size = (box.max() - box.min()) / cells;
    for (int k = 0; k < cells * cells * cells; ++k) {
      const point3 corner = box.min() + vec3(k % cells * size.x(), k / cells % cells * size.y(), k / cells / cells * size.z());
      parts[static_cast<size_t>(k)].box = aabb(corner, corner + size);
    }
    // Random lines through the bounding sphere meet a surface evenly.
    const point3 middle = 0.5 * (box.min() + box.max());
    const double radius = 0.5 * (box.max() - box.min()).length();
    const int points = 2048 * cells * cells;
    for (int found = 0, tries = 0; found < points && tries < 50 * points; ++tries) {
      const double z = 1.0 - 2.0 * uniform(random), h = std::sqrt(std::max(0.0, 1.0 - z * z)), phi = 2.0 * PI * uniform(random);
      const vec3 d(h * std::cos(phi), z, h * std::sin(phi));
      const vec3 a = unit_vector(cross(d, std::abs(d.x()) < 0.9 ? vec3(1, 0, 0) : vec3(0, 1, 0))), b = cross(d, a);
      const double r = radius * std::sqrt(uniform(random)), psi = 2.0 * PI * uniform(random);
      hit_record rec;
      if (!object->hit(ray(middle - 2.0 * radius * d + r * std::cos(psi) * a + r * std::sin(psi) * b, d), 0.0, INF, rec))
        continue;
      int k = 0;
      for (int c = 2; c >= 0; --c)
        k = k * cells + std::min(cells - 1, std::max(0, static_cast<int>((rec.p[c] - box.min()[c]) / std::max(size[c], 1e-12))));
      parts[static_cast<size_t>(k)].points.push_back(rec.p);
      parts[static_cast<size_t>(k)].normals.push_back(dot(rec.normal, d) < 0.0 ? rec.normal : -rec.normal);
      ++found;
    }
    for (gaussian_field::guide &part : parts)
      if (part.points.size() >= 8)
        out.push_back(std::move(part));
  }
  return out;
}

// Baseline: the field as one environment map, seen from the probe point.
// Correct at that point for distant light only; no parallax, no near field.
void world::addFieldEnvironment() {
  point3 probe = sceneCenter;
  aabb box;
  if (pconfig->hasFieldProbe)
    probe = point3(pconfig->fieldProbe[0], pconfig->fieldProbe[1], pconfig->fieldProbe[2]);
  else if (bounding_box(box))
    probe = 0.5 * (box.min() + box.max());
  constexpr int W = 512, H = 256, S = 2;
  std::vector<float> texels(static_cast<size_t>(W) * H * 3);
  for (int j = 0; j < H; ++j)
    for (int i = 0; i < W; ++i) {
      color sum(0, 0, 0);
      for (int s = 0; s < S * S; ++s) {
        const double u = (i + (s % S + 0.5) / S) / W, v = (j + (s / S + 0.5) / S) / H;
        color L;
        double T;
        field->trace(ray(probe, equirect_to_direction(u, v, 0.0)), 0.0, INF, L, T);
        sum += L;
      }
      for (int c = 0; c < 3; ++c)
        texels[(static_cast<size_t>(j) * W + i) * 3 + c] = static_cast<float>(sum[c] / (S * S));
    }
  auto env = std::make_shared<hdri_environment>();
  env->set_pixels(W, H, std::move(texels));
  lights.push_back(std::make_shared<hdri_light>(env));
  fieldProxyEnv = lights.back().get();
  fieldProxy = true;
}

// Baseline: N point lights at Gaussians drawn (stratified) by power.
// Overlapping Gaussians hide each other, so their summed power overstates
// the field's light; one factor matches the lights' luminous fluence at the
// probe point to the field's. Gaussians within the inserted geometry's
// bounding sphere are skipped (a point light there is singular).
void world::addFieldPointLights() {
  const int n = std::max(1, pconfig->fieldPointLights);
  point3 probe = sceneCenter;
  double clear = 0.0;
  aabb box;
  if (bounding_box(box)) {
    probe = 0.5 * (box.min() + box.max());
    if (0.5 * (box.max() - box.min()).length() < 0.5 * sceneRadius)
      clear = 0.5 * (box.max() - box.min()).length();
  }
  if (pconfig->hasFieldProbe)
    probe = point3(pconfig->fieldProbe[0], pconfig->fieldProbe[1], pconfig->fieldProbe[2]);
  std::vector<double> cdf(field->size());
  double total = 0.0;
  for (size_t i = 0; i < field->size(); ++i) {
    point3 p;
    color c;
    double area;
    field->as_point_light(static_cast<int>(i), p, c, area);
    if ((p - probe).length() >= clear)
      total += luminance(c) * area;
    cdf[i] = total;
  }
  fieldProxy = true;
  if (!(total > 0.0))
    return;
  std::vector<std::pair<point3, color>> chosen;
  double fluence = 0.0;
  for (int k = 0; k < n; ++k) {
    const double u = (k + 0.5) / n * total;
    const size_t i = static_cast<size_t>(std::upper_bound(cdf.begin(), cdf.end(), u) - cdf.begin());
    point3 p;
    color c;
    double area;
    field->as_point_light(static_cast<int>(std::min(i, field->size() - 1)), p, c, area);
    // I = L A / (n P), P = luminance(L) A / total.
    chosen.push_back({p, c * (total / (n * luminance(c)))});
    fluence += luminance(chosen.back().second) / std::max(1e-9, (p - probe).length_squared());
  }
  // The field's fluence at the probe: its radiance over the sphere.
  constexpr int NT = 128, NP = 256;
  double field_fluence = 0.0;
  for (int j = 0; j < NT; ++j)
    for (int i = 0; i < NP; ++i) {
      color L;
      double T;
      const double v = (j + 0.5) / NT;
      field->trace(ray(probe, equirect_to_direction((i + 0.5) / NP, v, 0.0)), 0.0, INF, L, T);
      field_fluence += luminance(L) * std::sin(PI * v) * (PI / NT) * (2.0 * PI / NP);
    }
  const double scale = fluence > 0.0 ? field_fluence / fluence : 0.0;
  for (const auto &l : chosen)
    lights.push_back(std::make_shared<point_light>(l.first, l.second * scale));
}

void world::prepare() {
  std::lock_guard<std::mutex> lock(prepare_mutex);
  if (prepared)
    return;

  if (GetAccelerationMethod() == AccelerationMethod::BVH && !bvh_root &&
      !objects.empty())
    buildBVH();

  // Scene scale: drives the ray epsilon and the power of infinite lights.
  aabb box;
  bool has_box = bounding_box(box);
  if (field && field->size() > 0) {
    const aabb fb = field->world_bounds();
    box = has_box ? surrounding_box(box, fb) : fb;
    has_box = true;
  }
  if (has_box) {
    sceneCenter = 0.5 * (box.min() + box.max());
    sceneRadius = std::max(1e-3, 0.5 * (box.max() - box.min()).length());
    const double extent =
        std::max(max_component(vmax(-box.min(), box.max())), 1.0);
    // Intersections are computed in double precision (~1e-15 relative), so
    // 1e-9 of the scene extent clears self-intersection with a wide margin
    // while staying far below any feature size we care about.
    ray_eps = 1e-9 * extent;
  }

  lights.clear();
  infiniteLights.clear();

  for (auto &object : objects)
    object->collect_lights(lights);

  for (const auto &pl : pointLights)
    lights.push_back(std::make_shared<point_light>(
        pl->position, pl->lightColor * pl->intensity));

  if (psun && luminance(psun->sunColor) > 0.0 &&
      psun->direction.length_squared() > 0.0)
    lights.push_back(
        std::make_shared<directional_light>(psun->direction, psun->sunColor));

  if (hdri && hdri->is_valid()) {
    lights.push_back(std::make_shared<hdri_light>(hdri));
  } else if (psun) {
    const color s = psun->sunColor;
    if (s.x() + s.y() + s.z() >= 0.001)
      lights.push_back(std::make_shared<sky_light>(this));
  }

  fieldLight = nullptr;
  fieldProxy = false;
  fieldProxyEnv = nullptr;
  const FieldLighting model = pconfig ? pconfig->fieldLighting : FieldLighting::FIELD;
  if (field && field->size() > 0 && model == FieldLighting::ENVMAP) {
    addFieldEnvironment();
  } else if (field && field->size() > 0 && model == FieldLighting::POINTS) {
    addFieldPointLights();
  } else if (field && field->size() > 0) {
    if (model == FieldLighting::BRIGHT) {
      field->set_light_coverage(0.0, pconfig->fieldThreshold);
      field->set_bounce_emission_threshold(pconfig->fieldThreshold);
    }
  }
  if (field && !fieldProxy && field->power() > 0.0) {
    lights.push_back(std::make_shared<gaussian_field_light>(field.get()));
    fieldLight = lights.back().get();
  }

  std::vector<const light *> raw;
  raw.reserve(lights.size());
  for (size_t i = 0; i < lights.size(); ++i) {
    lights[i]->index = static_cast<int>(i);
    lights[i]->preprocess(sceneCenter, sceneRadius);
    if (lights[i]->is_infinite())
      infiniteLights.push_back(lights[i].get());
    raw.push_back(lights[i].get());
  }
  lightSampler = std::make_unique<power_light_sampler>(std::move(raw));

  if (!g_quiet.load()) {
    size_t area = 0;
    for (const auto &l : lights)
      area += l->type() == light::kind::area ? 1 : 0;
    std::cerr << "Lights: " << lights.size() << " (" << area << " area, "
              << infiniteLights.size() << " infinite)" << std::endl;
    if (field)
      std::cerr << "Gaussian field: " << field->size()
                << " Gaussians, SH degree " << field->sh_degree() << std::endl;
  }

  prepared = true;
}
