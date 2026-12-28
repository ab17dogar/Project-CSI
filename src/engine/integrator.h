#ifndef INTEGRATOR_H
#define INTEGRATOR_H

#include "../util/ray.h"
#include "config.h"

#include <cstdint>

class world;

struct path_tracer_settings {
  int max_depth = 10;   // scattering events; 0 = emission only, 1 = direct
  int rr_depth = 3;     // bounces before Russian roulette may terminate
  LightStrategy strategy = LightStrategy::MIS;
  bool field_receivers = false; // see config::fieldReceivers
  double receiver_offset = 6.0;
  double receiver_clear = 0.0;
  bool skip_first_emission = false; // leave out light emitted by the first hit
  int field_candidates = 1; // more than 1: resampled light samples of a Gaussian field, see integrator.cpp
};

/**
 * @brief Unidirectional path tracer with next event estimation and MIS.
 *
 * At every non-specular vertex the estimator combines two strategies for
 * light arriving from emitters:
 *
 *  - light sampling: pick a light (light_sampler), sample a point on it,
 *    trace a shadow ray;
 *  - BSDF sampling: the continuation ray happens to hit an emitter;
 *
 * weighted with the power heuristic (Veach & Guibas 1995). Delta lights
 * (point, sun) and delta lobes (mirrors, glass) each have a single strategy
 * and take weight 1. Selecting LightStrategy::BSDF or ::NEE disables one
 * strategy. All three settings converge to the same image; the test suite
 * checks this against analytic solutions.
 *
 * `prepare()` must have been called on the world.
 */
color trace_path(const ray &camera_ray, const world &scene,
                 const path_tracer_settings &settings);

path_tracer_settings settings_from_config(const config &cfg);

// Rays traced by the calling thread since it started (monotonic). The render
// loop takes differences to report rays per pass and Mrays/s.
struct ray_counters {
  uint64_t camera = 0; // primary rays
  uint64_t bounce = 0; // continuation rays after scattering
  uint64_t shadow = 0; // visibility rays for next event estimation
};
ray_counters &thread_ray_counters();

#endif
