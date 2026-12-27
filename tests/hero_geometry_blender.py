"""Blender background regression for local bevel, closed cavities and UV budgets."""

import hashlib
import json
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "alct"))
sys.dont_write_bytecode = True

from hero_atlas import _cut_charts, _overlaps, padding
from hero_distance import _parts, check_surface
from hero_tangent import _sample
from hero_worker import refine, simple_bevel


def tetra(label):
    return dict(label=label, normal_angle_deg=60, slot="Plain",
                vertices=[[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]],
                triangles=[[0, 1, 2], [0, 3, 1], [0, 2, 3], [1, 3, 2]])


def shells(offset, scale, cavity):
    part = tetra("shell")
    part["vertices"] += [[offset + c * scale for c in v] for v in part["vertices"]]
    part["triangles"] += [[4 + i for i in (f[::-1] if cavity else f)] for f in part["triangles"]]
    return part


def rejected(part, expected):
    try:
        refine(part, {"bevel_cm": 0})
    except ValueError as exc:
        assert expected in str(exc).lower(), str(exc)
    else:
        raise AssertionError("Invalid source accepted")


def rechart():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mesh = bpy.data.meshes.new("Fold")
    mesh.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [], [(0, 1, 2), (0, 2, 3)])
    layer = mesh.uv_layers.new(name="UV0")
    for i, point in enumerate([(0, 0), (1, 0), (1, 1), (0, 0), (1, 1), (1, .2)]):
        layer.data[i].uv = point
    obj = bpy.data.objects.new("Fold", mesh)
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        bpy.ops.mesh.select_all(action="SELECT")
        bad = _overlaps(mesh)
        assert len(bad) == 2
        _cut_charts(mesh, bad)
        bpy.ops.uv.select_all(action="SELECT")
        bpy.ops.uv.average_islands_scale()
        bpy.ops.uv.pack_islands(rotate=True, rotate_method="CARDINAL", margin_method="FRACTION",
                                margin=.01, shape_method="AABB")
        assert not _overlaps(mesh)
        assert len(bmesh.from_edit_mesh(mesh).faces) == 2
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")


def verify_saved(folder):
    """Reopen a real worker directory without injecting any settings into the build."""
    report = json.loads((folder / "review.json").read_text(encoding="utf-8"))
    assert report["passed"] and report["unwrap"][-1]["overlapping_faces"] == 0
    for name in ("source.json", "Hero.blend", "Normal.png"):
        expected = report["source_sha256"] if name == "source.json" else report["files"][name]
        assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == expected
    projection = report["projection"]
    assert projection["missed_pixels"] == 0 and min(projection["part_pixels"].values()) > 0
    labels = report["retopology"]["labels"]
    assert set(labels) == set(projection["part_pixels"]) == set(report["parts"])
    bpy.ops.wm.open_mainfile(filepath=str(folder / "Hero.blend"), load_ui=False, use_scripts=False)
    for level in ("High", "Low"):
        obj = bpy.data.objects["ALCT_" + level]
        assert len(obj.data.polygons) == report["retopology"][level.lower() + "_triangles"]
        for label, (xyz, triangles) in zip(labels, _parts(obj, labels)):
            expected = report["parts"][label]["source_topology"]["shells"]
            vertices, faces = xyz.tolist(), triangles.tolist()
            tree = BVHTree.FromPolygons(vertices, faces, all_triangles=True)
            assert not any(i < j and set(faces[i]).isdisjoint(faces[j]) for i, j in tree.overlap(tree)), label
            actual = check_surface(vertices, faces, label)["shells"]
            assert [list(pair) for pair in actual] == expected, label
    image = bpy.data.images.load(str(folder / "Normal.png"), check_existing=False)
    image.colorspace_settings.name = "Non-Color"
    pixels = np.empty(len(image.pixels), np.float32)
    image.pixels.foreach_get(pixels)
    normals = pixels.reshape(-1, 4)[:, :3]
    assert normals[:, 2].min() >= .49
    assert np.abs(np.linalg.norm(normals * 2 - 1, axis=1) - 1).mean() < .05
    print("Verified saved assembly", len(labels), "parts", flush=True)


def run():
    finish = dict(bevel_cm=.1, bevel_segments=3, part_bevels={
        "untouched": {"bevel_cm": 0},
        "trim": {"bevel_segments": 2, "bevel_cm": .08, "bevel_angle_deg": 37},
        "thin": {"bevel_cm": 6}})
    bare = refine(tetra("untouched"), finish)
    normal = refine(tetra("default"), finish)
    trim = refine(tetra("trim"), finish)
    thin = refine(tetra("thin"), finish)
    assert not bare[3]["sharp_edges_beveled"]
    assert normal[3]["bevel_segments"] == 3 and normal[3]["bevel_cm"] == .1
    assert trim[3]["bevel_segments"] == 2 and trim[3]["bevel_angle_deg"] == 37
    assert len(bare[1]) < len(trim[1]) < len(normal[1])
    assert thin[3]["bevel_fallback"] and 0 < thin[3]["bevel_cm"] < 5
    assert not thin[3]["bevel_attempts"][0]["passed"]
    low = simple_bevel(tetra("trim"), trim[3])
    assert low[3]["bevel_segments"] == 1 and low[3]["bevel_cm"] == .08
    assert check_surface(*low[:2], "trim low")["shells"] == trim[3]["high_topology"]["shells"]
    cavity = refine(shells(1, .1, True), {"bevel_cm": 0})
    outer = cavity[3]["source_topology"]
    assert outer["shells"] == [(0, 0), (1, 0)] and abs(outer["volume_cm3"] - 166.5) < 1e-6
    rejected(shells(1, .1, False), "opposite winding")
    rejected(shells(1, 1, False), "intersection")
    assert 2 <= padding(4096, 100000) < padding(4096, 10000) <= 4
    triangle = np.array([[0., 0.], [1., 0.], [0., .1]])
    w, delta = _sample(triangle, np.array([.5, .5]))
    assert w.min() >= 0 and abs(w.sum() - 1) < 1e-6 and 0 < delta < 1
    assert _sample(triangle, np.array([.5, 1.5])) == (None, None)
    rechart()
    print("Hero geometry regression passed", flush=True)


if __name__ == "__main__":
    run()
    if "--" in sys.argv:
        verify_saved(Path(sys.argv[sys.argv.index("--") + 1]).resolve())
