#include "integrator.h"

#include <algorithm>
#include <cmath>

#include "gaussian_field.h"
#include "lambertian.h"
#include "light.h"
#include "light_sampler.h"
#include "material.h"
#include "sampling.h"
#include "world.h"

namespace {

// Ray origin nudged off the surface toward the side `w` leaves through.
// Volume scattering points are not on a surface and are used as-is.
point3 spawn_origin(const hit_record &rec, const vec3 &w, double eps) {
  if (rec.mat_ptr && rec.mat_ptr->is_phase_function())
    return rec.p;
  return rec.p + (dot(w, rec.normal) > 0.0 ? eps : -eps) * rec.normal;
}

/**
 * Visibility ray from the shading point to a light sample.
 *
 * For finite lights the ray is aimed at the sampled point itself, nudged off
 * the light surface toward the shading point, and stops just short of it.
 * Re-using the sampled direction from an offset origin instead (a parallel
 * line) lets the shadow ray clip the emitter near its silhouette; for a
 * sphere light that wrongly shadowed ~5% of samples, which the analytic
 * sphere test caught.
 */
bool shadow_ray(const hit_record &rec, const light_sample &ls, double eps,
                ray &out, double &t_max) {
  const point3 o = spawn_origin(rec, ls.wi, eps);
  if (std::isinf(ls.dist)) {
    out = ray(o, ls.wi);
    t_max = INF;
    return true;
  }
  point3 target = ls.p;
  if (ls.n.length_squared() > 0.0)
    target = ls.p + (dot(ls.n, o - ls.p) > 0.0 ? eps : -eps) * ls.n;
  const vec3 d = target - o;
  const double len = d.length();
  if (!(len > 0.0))
    return false;
  out = ray(o, d / len);
  t_max = len * (1.0 - 1e-9);
  return true;
}

/**
 * Resampled importance sampling (Talbot et al. 2005) of a field's light: of so
 * many light samples one is traced, picked by what it would bring if nothing
 * but the light it samples stood in the way: the BSDF, the brightness, and its
 * MIS weight. With one weight per Gaussian that light is the sample's own
 * Gaussian, which costs next to nothing to judge. With one weight per ray it
 * is all lights on the ray, which takes the traversal that finds their
 * density. All of the samples count in the MIS weight, here and on BSDF rays,
 * which are weighted against `field_candidates` times the density of one.
 * Returns the light that arrives at the surface and is scattered toward wo.
 */
color resampled_field_light(const hit_record &rec, const vec3 &wo, const vec3 &receiver_n,
                            const world &scene, const path_tracer_settings &settings,
                            double pmf, double field_from, double t_min, double eps, bool combine) {
  const gaussian_field &field = *scene.field;
  const material *mat = rec.mat_ptr;
  const int M = settings.field_candidates;
  double sum = 0.0;     // of the resampling weights
  light_sample picked;
  color f;              // the picked one's BSDF times cosine,
  double scale = 0.0;   // MIS weight over target density,
  double nearest = 0.0, farthest = 0.0; // and where the lights on its ray are
  for (int k = 0; k < M; ++k) {
    light_sample s;
    const double u_select = random_double();
    const double u[4] = {random_double(), random_double(), random_double(), random_double()};
    if (!field.sample_emission(rec.p, receiver_n, u_select, u, s))
      continue;
    const color fk = mat->eval(rec, wo, s.wi) * (mat->is_phase_function() ? 1.0 : abs_dot(s.wi, rec.normal));
    if (is_black(fk))
      continue;
    double reach[2] = {0.0, 0.0}, glow = 0.0, density = pmf;
    if (s.whole_ray)
      density *= field.direction_pdf(rec.p, s.wi, receiver_n, reach, &glow);
    else
      density *= s.pdf;
    if (!(density > 0.0))
      continue;
    const double w = combine ? sampling::power_heuristic(M * density, mat->pdf(rec, wo, s.wi)) : 1.0;
    const double target = (s.whole_ray ? luminance(fk) * glow : luminance(fk * s.li)) * w;
    if (!(target > 0.0))
      continue;
    sum += target / density;
    if (random_double() * sum < target / density) {
      picked = s;
      f = fk;
      scale = w / target;
      nearest = reach[0];
      farthest = reach[1];
    }
  }
  if (!(sum > 0.0))
    return color(0, 0, 0);
  scale *= sum / M;
  if (picked.whole_ray) {
    ++thread_ray_counters().shadow;
    const ray shadow(spawn_origin(rec, picked.wi, eps), picked.wi);
    hit_record block;
    const double end = scene.hit(shadow, t_min, INF, block) ? block.t : INF;
    if (!(nearest - 2.0 * eps < end))
      return color(0, 0, 0);
    color le;
    field.trace_light_sample(shadow, field_from, std::min(end, farthest + 2.0 * eps), le);
    return f * le * scale;
  }
  ray shadow;
  double t_max = INF;
  if (!(picked.dist > field_from) || !shadow_ray(rec, picked, eps, shadow, t_max))
    return color(0, 0, 0);
  ++thread_ray_counters().shadow;
  if (scene.hit_any(shadow, t_min, t_max))
    return color(0, 0, 0);
  return f * picked.li * (scale * field.visibility(shadow, field_from, t_max, picked.field_index));
}

} // namespace

ray_counters &thread_ray_counters() {
  thread_local ray_counters counters;
  return counters;
}

path_tracer_settings settings_from_config(const config &cfg) {
  path_tracer_settings s;
  s.max_depth = cfg.MAX_DEPTH;
  s.rr_depth = cfg.rouletteDepth;
  s.strategy = cfg.lightStrategy;
  s.field_receivers = cfg.fieldReceivers;
  s.receiver_offset = cfg.receiverOffset;
  s.receiver_clear = cfg.receiverClear;
  s.field_candidates = cfg.fieldCandidates;
  return s;
}

color trace_path(const ray &camera_ray, const world &scene,
                 const path_tracer_settings &settings) {
  const double eps = scene.rayEpsilon();
  const double t_min = 0.1 * eps;
  const light_sampler *lights = scene.lightSampler.get();
  const bool use_light_sampling = settings.strategy != LightStrategy::BSDF;
  const bool use_bsdf_hits = settings.strategy != LightStrategy::NEE;
  const bool combine = settings.strategy == LightStrategy::MIS;
  const bool resample = settings.field_candidates > 1 && scene.field && scene.fieldLight && !scene.fieldProxy &&
                        !scene.field->own_directions();

  color L(0, 0, 0);
  color beta(1, 1, 1);
  double eta_scale = 1.0;

  // State of the previous vertex, for MIS on emitters hit by BSDF rays.
  bool specular_bounce = true; // camera rays count as specular
  double prev_bsdf_pdf = 0.0;
  point3 prev_p;
  vec3 prev_n;
  vec3 prev_receiver_n; // normal light sampling used at prev_p (zero: none)

  ray r(camera_ray.origin(), unit_vector(camera_ray.direction()),
        camera_ray.time());

  ray_counters &counters = thread_ray_counters();

  for (int depth = 0;; ++depth) {
    hit_record rec;
    if (depth == 0)
      ++counters.camera;
    else
      ++counters.bounce;
    const bool receiver = depth == 0 && settings.field_receivers;
    // Rays that leave a receiver do not see the field right around it.
    const auto field_from = [&](int d) {
      return settings.field_receivers && d == 0 ? std::max(t_min, settings.receiver_clear) : t_min;
    };
    bool hit_surface;
    if (receiver) {
      // The captured surface the camera sees, as a white diffuse receiver.
      static const lambertian white(color(1, 1, 1));
      double t = 0.0;
      const int i = scene.field ? scene.field->sample_hit(r, t_min, INF, t) : -1;
      if (i < 0)
        break;
      double thickness = 0.0;
      rec.set_face_normal(r, scene.field->surface_normal(i, &thickness));
      rec.t = t;
      rec.p = r.at(t) + settings.receiver_offset * thickness * rec.normal;
      rec.mat_ptr = &white;
      hit_surface = true;
    } else {
      hit_surface = scene.hit(r, t_min, INF, rec);
    }

    // The Gaussian field in front of the surface (or along the whole ray):
    // its emission, and attenuation of everything behind it. After a
    // non-specular bounce the field was also light-sampled at the previous
    // vertex, so each Gaussian's emission is MIS-weighted here (or, with
    // light sampling only, counted only where light sampling cannot reach).
    if (scene.field && !receiver && (depth == 0 || !scene.fieldProxy)) {
      color le;
      double transmittance;
      gaussian_field::mis_context mis;
      const gaussian_field::mis_context *pmis = nullptr;
      if (!specular_bounce && scene.fieldLight && (combine || !use_bsdf_hits)) {
        mis.origin = prev_p;
        mis.bsdf_pdf = prev_bsdf_pdf;
        mis.light_pmf = lights->pmf(prev_p, prev_n, scene.fieldLight) *
                        (resample ? settings.field_candidates : 1);
        mis.nee_only = !use_bsdf_hits;
        mis.normal = prev_receiver_n;
        mis.near_lights = field_from(depth - 1) > t_min;
        pmis = &mis;
      }
      if (depth == 0)
        scene.field->trace(r, t_min, hit_surface ? rec.t : INF, le, transmittance);
      else
        scene.field->trace_bounce(r, field_from(depth - 1), hit_surface ? rec.t : INF, le,
                                  transmittance, pmis);
      L += beta * le;
      beta *= transmittance;
      if (is_black(beta))
        break;
    }

    if (!hit_surface) {
      // Escaped: collect environment emission.
      for (const light *env : scene.infiniteLights) {
        const color le = env->le(r.direction());
        if (is_black(le) || (depth == 0 && env == scene.fieldProxyEnv))
          continue;
        if (specular_bounce) {
          L += beta * le;
        } else if (combine) {
          const double light_pdf = lights->pmf(prev_p, prev_n, env) *
                                   env->pdf_li(prev_p, r.direction(), nullptr);
          L += beta * le *
               sampling::power_heuristic(prev_bsdf_pdf, light_pdf);
        } else if (use_bsdf_hits) {
          L += beta * le;
        }
      }
      break;
    }

    const vec3 wo = -r.direction();
    const material *mat = rec.mat_ptr;

    // Emission at this vertex.
    if (mat->is_emissive() && !(depth == 0 && settings.skip_first_emission)) {
      const color le = mat->emitted(rec, wo);
      if (!is_black(le)) {
        if (specular_bounce || rec.area_light == nullptr) {
          // No light-sampling strategy covers this path: full weight.
          L += beta * le;
        } else if (combine) {
          const double light_pdf =
              lights->pmf(prev_p, prev_n, rec.area_light) *
              rec.area_light->pdf_li(prev_p, r.direction(), &rec);
          L += beta * le *
               sampling::power_heuristic(prev_bsdf_pdf, light_pdf);
        } else if (use_bsdf_hits) {
          L += beta * le;
        }
      }
    }

    if (depth >= settings.max_depth || !mat->scatters())
      break;

    // Lights may skip what lies below the horizon of a surface that does not
    // transmit; the same normal goes into the MIS weights at the next vertex.
    const vec3 receiver_n =
        (mat->is_phase_function() || mat->transmits()) ? vec3(0, 0, 0) : rec.normal;

    // Next event estimation.
    if (lights && mat->has_smooth_lobes()) {
      double pmf = 0.0;
      const light *l = lights->sample(rec.p, rec.normal, random_double(), pmf);
      if (resample && l == scene.fieldLight && pmf > 0.0 && use_light_sampling) {
        L += beta * resampled_field_light(rec, wo, receiver_n, scene, settings, pmf,
                                          field_from(depth), t_min, eps, combine);
      } else if (l && pmf > 0.0 && (use_light_sampling || l->is_delta())) {
        const double u1 = random_double();
        const double u2 = random_double();
        light_sample ls;
        ray shadow;
        double t_max = INF;
        if (l->sample_li_at(rec.p, receiver_n, u1, u2, ls) && !is_black(ls.li)) {
          const double cos_i =
              mat->is_phase_function() ? 1.0 : abs_dot(ls.wi, rec.normal);
          const color f = mat->eval(rec, wo, ls.wi) * cos_i;
          if (ls.whole_ray) {
            // What the field's light-sampled Gaussians emit along the sampled
            // direction up to the next surface, as a BSDF ray collects it.
            if (!is_black(f)) {
              ++counters.shadow;
              shadow = ray(spawn_origin(rec, ls.wi, eps), ls.wi);
              hit_record block;
              const double end = scene.hit(shadow, t_min, INF, block) ? block.t : INF;
              double reach[2]; // of the lights; the origin is up to eps closer to them
              const double light_pdf =
                  pmf * scene.field->direction_pdf(rec.p, ls.wi, receiver_n, reach);
              if (light_pdf > 0.0 && reach[0] - 2.0 * eps < end) {
                color le;
                scene.field->trace_light_sample(shadow, field_from(depth),
                                                std::min(end, reach[1] + 2.0 * eps), le);
                const double w =
                    combine ? sampling::power_heuristic(light_pdf, mat->pdf(rec, wo, ls.wi)) : 1.0;
                L += beta * f * le * (w / light_pdf);
              }
            }
          } else if (!is_black(f) && (ls.field_index < 0 || ls.dist > field_from(depth)) &&
                     shadow_ray(rec, ls, eps, shadow, t_max) &&
              (++counters.shadow, !scene.hit_any(shadow, t_min, t_max))) {
            const double light_pdf = pmf * ls.pdf;
            double w = 1.0;
            if (!ls.is_delta && combine)
              w = sampling::power_heuristic(light_pdf,
                                            mat->pdf(rec, wo, ls.wi));
            // Light reaching the shading point through the field.
            // A Gaussian light sample's own Gaussian emits, it does not block.
            const double visible =
                scene.field && !scene.fieldProxy
                    ? scene.field->visibility(shadow, field_from(depth), t_max, ls.field_index)
                    : 1.0;
            L += beta * f * ls.li * (w * visible / light_pdf);
          }
        }
      } else if (l && !use_light_sampling) {
        // BSDF-only mode: still consume the numbers so random streams line
        // up across strategies at the same seed.
        random_double();
        random_double();
      }
    }

    // Continue the path by sampling the BSDF.
    bsdf_sample bs;
    const double uc = random_double();
    const double u1 = random_double();
    const double u2 = random_double();
    if (!mat->sample(rec, wo, uc, u1, u2, bs))
      break;
    if (is_black(bs.weight) || !is_finite(bs.weight))
      break;

    beta *= bs.weight;
    if (bs.is_transmission)
      eta_scale *= bs.eta * bs.eta;
    specular_bounce = bs.is_delta;
    prev_bsdf_pdf = bs.pdf;
    prev_p = rec.p;
    prev_n = rec.normal;
    prev_receiver_n = receiver_n;

    // Russian roulette on the throughput, with the 1/eta^2 radiance scaling
    // factored out so paths inside glass are not culled for being "dim".
    if (depth + 1 >= settings.rr_depth) {
      const double q = std::max(0.05, 1.0 - max_component(beta * eta_scale));
      if (random_double() < q)
        break;
      beta /= (1.0 - q);
    }

    r = ray(spawn_origin(rec, bs.wi, eps), bs.wi, r.time());
  }

  return L;
}
