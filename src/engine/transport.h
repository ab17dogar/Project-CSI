#ifndef TRANSPORT_H
#define TRANSPORT_H

#include <vector>

#include "hittable.h"
#include "util/ray.h"
#include "util/vec3.h"

class world;

/**
 * @brief Light transport, itemized: not how much light arrives, but from where.
 *
 * Inside a capture (a Gaussian field) the light on a surface comes from
 *
 *   known    captured surfaces with a recorded radiance,
 *   clipped  captured surfaces that saturated the photographs: their place is
 *            known, their radiance exceeds the recorded one by an unknown amount,
 *   hull     directions no photo covers, assigned to a patch of a box around
 *            the capture: an unseen surface with unknown radiance,
 *   space    space no photo looked into, in voxels: an unseen lamp could hang
 *            there. Modelled as a volume that emits and does not absorb.
 *
 * Transport is linear in all of these, so one simulation yields, for a point
 * or a pixel, its known light and its response to every unknown.
 *
 * A ray counts as ending on a captured surface if the Gaussians it meets are
 * together more than half opaque; their weights are then normalized. Otherwise
 * it passed through a gap. Trained captures and voxelized ones leak a few
 * percent everywhere, and that must not count as unseen.
 */
struct unknown_light {
  point3 lo, hi;         // the hull
  double cell = 0.5;     // target size of patches and voxels
  // Per Gaussian: cluster of a clipped surface (-1: not clipped) and the
  // share of it that clipped. Empty: nothing clipped.
  std::vector<int> cluster;
  std::vector<float> clipped_share;
  int clusters = 0;
  // Could something be hidden there? In cells `refine` times finer than the
  // voxels (x fastest); a voxel's response counts the way through its unseen
  // cells only. Empty: nowhere.
  std::vector<unsigned char> unseen;
  int refine = 1;

  // Derived by prepare().
  int n[3] = {0, 0, 0};
  int face_offset[6] = {0, 0, 0, 0, 0, 0};
  int patches = 0;
  int voxels = 0;
  void prepare();
  // Patch where a ray leaves the hull and the distance to it; -1 if it never
  // is inside.
  int exit_patch(const ray &r, double &t) const;
  // Center, normal (inward) and area of a patch.
  void patch_geometry(int patch, point3 &center, vec3 &normal, double &area) const;
};

// One row of the system: known light and responses, per color channel.
struct light_row {
  color known{0, 0, 0};
  std::vector<color> hull, space, clipped;
  double weight = 0.0; // number of samples accumulated
  double lost = 0.0;   // share of throughput that left without meeting the hull
  void resize(const unknown_light &u);
  void scale(double s);
};

struct transport_settings {
  int max_depth = 4;
  int bsdf_samples = 1;  // at the first vertex
  int light_samples = 1; // at the first vertex
  bool through = false;  // camera rays ignore captured surfaces in front of geometry
  // What stands on a captured surface, a receiver or an object, is among its bumps. Rays that go up from it meet captured
  // surfaces only from this height (y) on, or half a metre away if they are nearly level.
  double clear = -1e30;
};

// Light arriving at a white diffuse surface at p (normal n), as radiance:
// irradiance / pi. Uses only the field of `scene`, not its geometry's color.
void gather_receiver(const world &scene, const unknown_light &u, const point3 &p, const vec3 &n,
                     const transport_settings &s, light_row &row);

// Light reflected toward the camera by the geometry a camera ray hits. False
// (nothing added) if the ray meets captured surfaces first (unless s.through)
// or no geometry.
bool gather_camera(const world &scene, const unknown_light &u, const ray &r,
                   const transport_settings &s, light_row &row);

// What a photo of the capture shows along a ray: radiance, and the distance at
// which half of its opacity is reached. Returns the opacity.
double photograph(const world &scene, const ray &r, color &radiance, double &distance);

// What a perfect capture would give: the objects in `with` lit by the room
// `without` them. Light travels between the objects, but the room does not
// react to them, as a capture does not. Adds one sample to `sum`; false if the
// camera ray meets no object.
bool reference_camera(const world &with, const world &without, const ray &camera_ray, int max_depth,
                      color &sum);

// The same for a white diffuse surface at p (normal n) in the room: adds one
// sample of its radiance, irradiance / pi.
void reference_receiver(const world &room, const point3 &p, const vec3 &n, color &sum);

#endif
