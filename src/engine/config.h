#ifndef CONFIG_H
#define CONFIG_H

#include "hittable.h"
#include <cstdint>
#include <vector>

// Acceleration method for ray-scene intersection
enum class AccelerationMethod {
  LINEAR, // Test all objects sequentially (original method)
  BVH     // Use Bounding Volume Hierarchy acceleration
};

// How the path tracer estimates light arriving from emitters.
enum class LightStrategy {
  MIS,  // light sampling + BSDF sampling, combined with the power heuristic
  BSDF, // BSDF sampling only (delta lights still use light sampling)
  NEE   // light sampling only (emitters hit by BSDF rays are ignored)
};

// What a Gaussian field looks like to surfaces that it lights. Camera rays
// always see the field itself.
enum class FieldLighting {
  FIELD,  // the field, exactly (the other three are baselines)
  ENVMAP, // one environment map of the field, captured at a probe point
  BRIGHT, // only Gaussians brighter than a threshold emit; the rest block
  POINTS  // N point lights drawn from the Gaussians by power
};

class config {
public:
  config() {}

public:
  int IMAGE_WIDTH;
  double ASPECT_RATIO;
  int IMAGE_HEIGHT;
  int SAMPLES_PER_PIXEL;
  // Maximum number of scattering events along a path. 1 = direct lighting.
  int MAX_DEPTH;

  AccelerationMethod acceleration = AccelerationMethod::BVH;

  LightStrategy lightStrategy = LightStrategy::MIS;
  // Russian roulette starts after this many bounces.
  int rouletteDepth = 3;
  // Seed for the per-pixel random streams; same seed -> same image.
  uint64_t seed = 0;

  // Gaussian fields: lighting model and its parameters.
  FieldLighting fieldLighting = FieldLighting::FIELD;
  bool hasFieldProbe = false; // else the center of the ordinary geometry
  double fieldProbe[3] = {0, 0, 0};
  double fieldThreshold = 1.0; // BRIGHT
  int fieldPointLights = 64;   // POINTS
  int fieldCandidates = 1;     // light samples of the field that resampling picks one from

  // Render what the captured surfaces receive instead of what they show: the
  // first Gaussian on the camera ray becomes a white diffuse surface, and
  // geometry in front of it is ignored. The ratio of two such images, with
  // and without inserted objects, relights the capture.
  bool fieldReceivers = false;
  double receiverOffset = 6.0; // lift off the surface, in Gaussian thicknesses
  // The capture neither blocks nor lights a receiver from nearer than this. A
  // trained surface is several layers thick, and its own layers would hide the
  // light. Geometry counts at any distance, so contact shadows remain. Normals
  // come from all Gaussians within it (gaussian_field::smooth_normals).
  double receiverClear = 0.0;

  // Enable OIDN AI denoiser (default true if available)
  bool enableDenoiser = true;
};

#endif
