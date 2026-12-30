"""A capture seen from its own cameras, by the rules of light_transport (tools/light_transport.cpp)."""
import json
import os
import subprocess
from pathlib import Path

import numpy as np

import common
from capture_rooms import scene_xml

BINARY = os.environ.get("LIGHT_TRANSPORT", str(common.ROOT / "build" / "light_transport"))
WIDTH, HEIGHT = 160, 120


def to_linear(v):
    v = np.asarray(v, float)
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def load_cameras(path):
    """Name, position, and unit right / up / forward with the half extents of
    the image plane at distance 1."""
    data = json.loads(Path(path).read_text())
    out = []
    if isinstance(data, list):  # reference implementation: x right, y down, z forward
        for c in data:
            R = np.array(c["rotation"], float)
            out.append((c["img_name"], np.array(c["position"], float), R[:, 0], -R[:, 1], R[:, 2],
                        0.5 * c["width"] / c["fx"], 0.5 * c["height"] / c["fy"]))
    else:  # nerfstudio: x right, y up, z backward
        for f in data["frames"]:
            get = lambda k, d=None: f.get(k, data.get(k, d))
            M = np.array(f["transform_matrix"], float)
            tx = np.tan(get("camera_angle_x") / 2) if get("fl_x") is None else 0.5 * get("w") / get("fl_x")
            ty = tx * get("h", 3) / get("w", 4) if get("fl_y") is None else 0.5 * get("h") / get("fl_y")
            out.append((Path(f["file_path"]).name, M[:3, 3], M[:3, 0], M[:3, 1], -M[:3, 2], tx, ty))
    return out


def photograph(work, ply, transfer, cameras, threads, size=(WIDTH, HEIGHT)):
    """The capture seen from its own cameras (name, position, right, up, forward, half extents of the picture at distance
    1): radiance, points, validity. size: width and height in pixels."""
    W, H = size
    (work / "field.xml").write_text(scene_xml("", f'<GaussianField file="{Path(ply).resolve()}" transfer="{transfer}"/>'))
    cams = np.array([np.concatenate([e, f, r * tx, u * ty]) for _, e, r, u, f, tx, ty in cameras], np.float32)
    cams.astype("<f4").tofile(work / "cams.f32")
    subprocess.run([BINARY, "--photos", str(work / "cams.f32"), "--field", str(work / "field.xml"), "--width", str(W), "--height",
                    str(H), "--threads", str(threads), "--out", str(work / "view")], check=True)
    d = np.fromfile(work / "view_photos.f32", "<f4").reshape(len(cams), H, W, 5).astype(float)
    x = 2 * (np.arange(W) + 0.5) / W - 1
    y = 1 - 2 * (np.arange(H) + 0.5) / H
    views = []
    for c, v in zip(cams.astype(float), d):
        ray = c[3:6] + x[None, :, None] * c[6:9] + y[:, None, None] * c[9:12]
        ray /= np.linalg.norm(ray, axis=-1, keepdims=True)
        # The tool divides by the opacity. A photo sees the product; for light_transport a surface is there or not (solid).
        light, opacity = np.maximum(v[..., :3], 0), v[..., 4:5]
        views.append({"rgb": light * opacity, "solid": light * (opacity > 0.5), "p": c[:3] + v[..., 3:4] * ray, "valid": v[..., 4] > 0.5,
                      "opacity": v[..., 4], "eye": c[:3], "ray": ray})
    return views
