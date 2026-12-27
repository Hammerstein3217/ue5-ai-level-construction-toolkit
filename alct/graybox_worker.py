"""Blender background renderer for the raw, pivot-relative UE triangle soup."""
import json
from pathlib import Path
import sys
import tempfile

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True
from hero_review import _frame, _normalize, _render, _studio


def render(parts, output, size, angles, group=None):
    verts, faces = [], []
    for part in parts:
        base = len(verts)
        verts.extend((x, -y, z) for x, y, z in part["vertices"])
        faces.extend(tuple(base + v for v in tri) for tri in part["triangles"])
    mesh = bpy.data.meshes.new("Raw UE surface")
    mesh.from_pydata(verts, [], faces)
    obj = bpy.data.objects.new("Inspection", mesh)
    mat = bpy.data.materials.new("Neutral clay")
    mat.diffuse_color = (.32, .32, .32, 1)
    mat.roughness = .62
    mesh.materials.append(mat)
    matrix, points = _normalize(obj)
    views = []
    with _studio(obj, matrix, size, 4, False) as (scene, lights), tempfile.TemporaryDirectory(dir=output) as temp:
        for name, az, el in angles:
            _frame(scene, lights, points, (name, az, el),
                   {"span": .86, "shift": [0., 0.], "key_ratio": 1., "ev": 0.})
            camera = scene.camera
            camera.data.type = "ORTHO"
            local = points @ np.asarray(camera.rotation_euler.to_matrix())
            lo, hi = local.min(axis=0), local.max(axis=0)
            camera.data.ortho_scale = float(max((hi-lo)[:2])) / .86
            camera.data.shift_x, camera.data.shift_y = (lo+hi)[:2] * (.5 / camera.data.ortho_scale)
            metrics = _render(scene, Path(temp) / "raw.exr", output / (name + ".png"), size)
            # A flat panel can be low contrast or cover very little of a square frame.
            # Exposure hints remain in the report. An empty or clipped inspection cannot pass.
            invalid = {"empty_foreground", "non_finite_pixels", "cut_edge", "framing", "off_center"}
            views.append(dict(name=name, group=group, azimuth=az, elevation=el, projection="orthographic",
                              passed=not invalid.intersection(metrics["issues"]), **metrics))
    bpy.data.batch_remove(ids=[obj, mesh, mat])
    return views


def main(request):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    output = request.parent
    cfg = json.loads(request.read_text(encoding="utf-8"))
    parts = json.loads((output.parent / "source.json").read_text(encoding="utf-8"))["parts"]
    views = render(parts, output, cfg["size"], [("side", -90, 0), ("end", 0, 0),
                                                ("top", -90, 90), ("oblique", -53, 25)])
    for n, (group, labels) in enumerate(cfg["focus"].items()):
        views.extend(render([p for p in parts if p["label"] in labels], output, cfg["size"],
                            [(f"focus_{n}", -53, 25)], group))
    (output / "views.json").write_text(json.dumps(views, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    path = Path(sys.argv[sys.argv.index("--") + 1])
    try:
        main(path)
    except Exception as exc:
        (path.parent / "error.json").write_text(json.dumps({"message": str(exc)}), encoding="utf-8")
        raise
