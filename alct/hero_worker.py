"""Blender worker. Freeze an audited low mesh for projection, review and UE export."""
from pathlib import Path
import hashlib
import json
import math
import sys
import traceback

import bmesh
import bpy
import numpy as np


def write(path, data):
    with path.open("w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def activate(obj):
    bpy.ops.object.select_all(action='DESELECT')
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)


def _triangulate(part, finish, width):
    """Reflect UE Y, retaining winding. Bevel sharp edges before final triangulation."""
    bm = bmesh.new()
    try:
        vs = [bm.verts.new((x, -y, z)) for x, y, z in part["vertices"]]
        for face in part["triangles"]:
            bm.faces.new([vs[i] for i in face])
        bm.normal_update()
        if not all(e.is_contiguous for e in bm.edges) or bm.calc_volume(signed=True) <= 0:
            raise ValueError(f"{part['label']}: invalid input winding or open shell")
        extent = min(max(axis) - min(axis) for axis in zip(*part["vertices"]))
        if width * 2 >= extent:
            raise ValueError(f"{part['label']}: reduce bevel_cm below half the smallest extent")
        edges = []
        if width:
            # Remove planar triangulation diagonals so they cannot interrupt fillets.
            bmesh.ops.dissolve_limit(bm, angle_limit=1e-5, verts=list(bm.verts),
                                     edges=list(bm.edges), use_dissolve_boundaries=False)
            bm.normal_update()
            angle = math.radians(finish.get("bevel_angle_deg", 45))
            edges = [e for e in bm.edges if e.calc_face_angle(0) > angle]
            if edges:
                bmesh.ops.bevel(bm, geom=edges, offset=width, segments=finish.get("bevel_segments", 3),
                                profile=.5, affect='EDGES', clamp_overlap=True, loop_slide=True)
        bmesh.ops.triangulate(bm, faces=list(bm.faces), quad_method='BEAUTY', ngon_method='BEAUTY')
        bm.normal_update()
        if (not all(e.is_contiguous for e in bm.edges) or bm.calc_volume(signed=True) <= 0
                or any(f.calc_area() <= 0 for f in bm.faces)):
            raise ValueError(f"{part['label']}: invalid geometry after bevel, reduce bevel_cm")
        bm.verts.index_update()
        if not all(v.is_manifold for v in bm.verts):
            raise ValueError(f"{part['label']}: non-manifold vertex")
        cutoff = math.radians(part["normal_angle_deg"])
        sharp = [tuple(v.index for v in e.verts) for e in bm.edges if e.calc_face_angle(0) > cutoff]
        return ([tuple(v.co) for v in bm.verts], [tuple(v.index for v in f.verts) for f in bm.faces],
                sharp, dict(input_triangles=len(part["triangles"]), triangles=len(bm.faces),
                            bevel_cm=width if edges else 0., sharp_edges_beveled=len(edges),
                            bevel_segments=finish.get("bevel_segments", 3),
                            bevel_angle_deg=finish.get("bevel_angle_deg", 45)))
    finally:
        bm.free()


def refine(part, finish):
    """Keep the original closed surface until one local bevel passes every check."""
    from hero_distance import bevel_deviation, check_surface

    label = part["label"]
    settings = {**finish, **finish.get("part_bevels", {}).get(label, {})}
    extent = min(max(axis) - min(axis) for axis in zip(*part["vertices"]))
    width = settings.get("bevel_cm", min(.12, extent * .035))
    segments = settings.get("bevel_segments", 3)
    original = _triangulate(part, settings, 0)
    source = check_surface(*original[:2], label + " source")
    history = []
    chosen, topology, deviation = original, source, 0.
    # A thin wall, acute corner or long miter may invalidate a bevel well
    # below the bounding-box limit. Retry only this part, from clean data.
    if width:
        for count, distance in dict.fromkeys([(segments, width * factor) for factor in (1, .5, .25, .125)]
                                             + [(1, width), (1, width * .5)]):
            row = dict(bevel_cm=distance, bevel_segments=count)
            history.append(row)
            try:
                candidate = _triangulate(part, dict(settings, bevel_segments=count), distance)
                if not candidate[3]["sharp_edges_beveled"]:
                    row.update(passed=True, reason="no_sharp_edges")
                    break
                checked = check_surface(*candidate[:2], label + " bevel")
                if checked["shells"] != source["shells"]:
                    raise ValueError("Bevel changed shell count, nesting or genus")
                error = bevel_deviation(original, candidate)
                if error > 2 * distance:
                    raise ValueError(f"Bevel moved surface by {error:.6g} cm, above twice its offset")
            except (ValueError, RuntimeError) as exc:
                row.update(passed=False, error=str(exc))
                continue
            row.update(passed=True)
            chosen, topology, deviation = candidate, checked, error
            break
    stats = chosen[3]
    stats.update(requested_bevel_cm=width, requested_bevel_segments=segments,
                 bevel_attempts=history, bevel_fallback=any(not h["passed"] for h in history),
                 source_topology=source, high_topology=topology, source_to_high_max_cm=deviation)
    return chosen


def simple_bevel(part, stats):
    """Rebuild the accepted high bevel with one segment and the same offset."""
    return _triangulate(part, dict(bevel_segments=1, bevel_angle_deg=stats["bevel_angle_deg"]),
                        stats["bevel_cm"])


def assemble(parts, cfg, buffers, *, high=False):
    labels = [p["label"] for p in parts]
    if (len(labels) != len(set(labels)) or
            {p["label"]: p["slot"] for p in parts} != cfg["slots"]):
        raise ValueError("Source parts or slots do not match request")
    vertices, faces, slots, owners = [], [], [], []
    sharp, stats = set(), {}
    names = sorted(cfg["materials"])
    for index, part in enumerate(parts):
        verts, tris, edges, stats[part["label"]] = buffers[index]
        base = len(vertices)
        vertices.extend(verts)
        faces.extend((a + base, b + base, c + base) for a, b, c in tris)
        sharp.update((min(a,b) + base, max(a,b) + base) for a,b in edges)
        owners.extend([index] * len(verts))
        slots.extend([names.index(part["slot"])] * len(tris))
    mesh = bpy.data.meshes.new("ALCT_HighMesh" if high else "ALCT_Refined")
    mesh.from_pydata(vertices, [], faces)
    for slot in names:
        name = "High_" + slot if high else slot
        mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
        if high:
            spec = cfg["materials"][slot]
            mat.diffuse_color = (*spec.get("base_color", (1, 1, 1)), 1)
            mat.metallic = spec.get("metallic", 0)
            mat.roughness = spec.get("roughness", .5)
            if not mat.node_tree:
                mat.use_nodes = True
            pins = mat.node_tree.nodes.get("Principled BSDF").inputs
            pins["Base Color"].default_value = mat.diffuse_color
            pins["Metallic"].default_value = mat.metallic
            pins["Roughness"].default_value = mat.roughness
        mesh.materials.append(mat)
    mesh.polygons.foreach_set("material_index", np.asarray(slots, dtype=np.int32))
    mesh.polygons.foreach_set("use_smooth", np.ones(len(faces), dtype=bool))
    mesh.attributes.new("alct_part", 'INT', 'POINT').data.foreach_set("value", np.asarray(owners, dtype=np.int32))
    for e in mesh.edges:
        e.use_edge_sharp = e.key in sharp
    mesh.update()
    obj = bpy.data.objects.new("ALCT_High" if high else "ALCT_Low", mesh)
    bpy.context.scene.collection.objects.link(obj)
    activate(obj)
    return obj, stats


def values(collection, attribute, width, dtype=np.float32):
    data = np.empty(len(collection) * width, dtype=dtype)
    collection.foreach_get(attribute, data)
    return data.reshape(-1, width)


def atlas_stats(mesh, resolution):
    """Measure per-face UV stretch and texture density, weighted by surface area."""
    uv = values(mesh.uv_layers.active.data, 'uv', 2).reshape(-1, 3, 2).astype(np.float64)
    tri = values(mesh.loops, 'vertex_index', 1, np.int32).reshape(-1, 3)
    xyz = values(mesh.vertices, 'co', 3)[tri].astype(np.float64)
    x, y = xyz[:, 1] - xyz[:, 0], xyz[:, 2] - xyz[:, 0]
    a, b = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    cross = np.linalg.norm(np.cross(x, y), axis=1)
    area = np.abs(a[:, 0]*b[:, 1] - a[:, 1]*b[:, 0])
    if (not np.isfinite(uv).all() or uv.min() < 0 or uv.max() > 1
            or np.any(cross <= 0) or np.any(area <= 0)):
        raise ValueError("Invalid or zero-area UV triangle")
    # Singular-value ratio of the 3D tangent-plane -> UV Jacobian.
    density = np.sqrt(area / cross) * resolution
    lengths = np.linalg.norm(x, axis=1)
    col1 = a / lengths[:, None]
    col2 = (b * lengths[:, None] - col1 * np.sum(x*y, axis=1)[:, None]) / cross[:, None]
    trace = np.sum(col1**2 + col2**2, axis=1) * cross / area
    stretch = .5 * (trace + np.sqrt(np.maximum(0, trace**2 - 4)))
    def percentile(samples, fraction):
        order = np.argsort(samples)
        idx = np.searchsorted(np.cumsum(cross[order]), cross.sum() * fraction)
        return float(samples[order[idx]])
    lo, hi = percentile(density, .05), percentile(density, .95)
    return dict(utilization=float(area.sum() / 2), stretch_p95=percentile(stretch, .95),
                stretch_max=float(stretch.max()), density_range_px_cm=[lo, hi], density_ratio=hi/lo)


def unwrap(obj, options):
    from hero_atlas import project_charts

    mesh = obj.data
    mesh.uv_layers.new(name="UV0")
    checks = []
    for angle in (50, 30, 18):
        activate(obj)
        bpy.ops.object.mode_set(mode='EDIT')
        try:
            check = project_charts(mesh, angle, options["resolution"])
        finally:
            bpy.ops.object.mode_set(mode='OBJECT')
        checks.append(check)
        if check["overlapping_faces"]:
            continue
        try:
            metrics = atlas_stats(mesh, options["resolution"])
        except ValueError as exc:
            check["error"] = str(exc)
            continue
        check.update(metrics)
        print("Hero atlas", check, flush=True)
        if (metrics["utilization"] >= .10 and metrics["stretch_p95"] < 2.0
                and metrics["density_ratio"] < 2.0 and metrics["stretch_max"] < 12):
            return checks
    raise ValueError(f"Unable to obtain a consistent UV atlas: {checks}")


def fingerprint(mesh):
    h = hashlib.sha256()
    for data in (values(mesh.vertices, "co", 3), values(mesh.loops, "vertex_index", 1, np.int32),
                 values(mesh.uv_layers.active.data, "uv", 2), values(mesh.corner_normals, "vector", 3),
                 values(mesh.polygons, "material_index", 1, np.int32)):
        h.update(data.tobytes())
    return h.hexdigest()


def export(mesh, parts, target):
    """Keep triangle corners together when converting Blender bottom-left UVs to UE."""
    converted = [dict(label=p["label"], slot=p["slot"], normal_angle_deg=p["normal_angle_deg"],
                      vertices=[], triangles=[], uv=[], normals=[]) for p in parts]
    owners = values(mesh.attributes["alct_part"].data, 'value', 1, np.int32).ravel().tolist()
    vertex_map = []
    for v, owner in zip(mesh.vertices, owners):
        verts = converted[owner]["vertices"]
        vertex_map.append(len(verts))
        x, y, z = v.co
        verts.append((x, -y, z))
    tex = mesh.uv_layers.active.data
    normals = mesh.corner_normals
    for polygon in mesh.polygons:
        face = polygon.vertices[:]
        owner = owners[face[0]]
        dest = converted[owner]
        if len(face) != 3 or any(owners[i] != owner for i in face) or mesh.materials[polygon.material_index].name != dest["slot"]:
            raise ValueError("Lost part or material identity during refinement")
        dest["triangles"].append([vertex_map[i] for i in face])
        dest["uv"].append([(tex[i].uv.x, 1 - tex[i].uv.y) for i in polygon.loop_indices])
        dest["normals"].append([(normals[i].vector.x, -normals[i].vector.y, normals[i].vector.z)
                                for i in polygon.loop_indices])
    write(target, dict(parts=converted))


def weighted_normals(obj):
    activate(obj)
    weighted = obj.modifiers.new("Area and angle weighted normals", 'WEIGHTED_NORMAL')
    weighted.mode = 'FACE_AREA_WITH_ANGLE'
    weighted.keep_sharp = True
    bpy.ops.object.modifier_apply(modifier=weighted.name)


def geometry(directory, cfg):
    from hero_retopo import audit, build
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.unit_settings.system = 'METRIC'
    bpy.context.scene.unit_settings.scale_length = .01
    parts = json.loads((directory / 'source.json').read_text(encoding="utf-8"))["parts"]
    labels = [p["label"] for p in parts]
    buffers = [refine(p, cfg["finish"]) for p in parts]
    high, stats = assemble(parts, cfg, buffers, high=True)
    weighted_normals(high)
    if "layout" in cfg:
        # Load the saved mesh only. The worker always uses factory settings.
        with bpy.data.libraries.load(cfg["layout"], link=False) as (_, library):
            library.meshes = ["ALCT_Refined"]
        mesh = library.meshes[0]
        if mesh is None or fingerprint(mesh) != cfg["hero"]["source_uv_sha256"]:
            raise ValueError("The saved hero mesh or UVs no longer match the source maps")
        obj = bpy.data.objects.new("ALCT_Low", mesh)
        bpy.context.scene.collection.objects.link(obj)
        activate(obj)
        topology = audit(high, obj, labels, cfg["hero"])
        if not topology["passed"]:
            raise ValueError("Locked layout exceeds the current geometry tolerance")
        for row in topology["parts"].values():
            row["method"] = "locked_layout"
        checks = cfg["unwrap"]
    else:
        obj, topology = build(parts, cfg, high, buffers, simple_bevel, assemble)
        checks = unwrap(obj, cfg["hero"])
        weighted_normals(obj)
    topology["labels"] = labels
    high.hide_render = True
    high.hide_set(True)
    activate(obj)
    export(obj.data, parts, directory / "mesh.json")
    return obj, high, dict(parts=stats, unwrap=checks, mesh_uv_sha256=fingerprint(obj.data),
                           reused_layout="layout" in cfg, retopology=topology)


def tiled_uv(mesh, tile_cm):
    """A temporary source projection in physical units. Keep UV0 as the bake target."""
    normals = values(mesh.polygons, "normal", 3)
    axis = np.argmax(np.abs(normals), axis=1)
    rows = np.arange(len(axis))
    sign = np.sign(normals[rows, axis])
    # Project onto YZ, XZ or XY. Orient the basis outwards for tangent maps.
    u = np.where(axis == 0, 1, 0)
    v = np.where(axis == 2, 1, 2)
    sign[axis == 1] *= -1
    tri = values(mesh.loops, "vertex_index", 1, np.int32).reshape(-1, 3)
    xyz = values(mesh.vertices, "co", 3)[tri]
    coords = np.stack((xyz[rows, :, u] * sign[:, None], xyz[rows, :, v]), axis=-1)
    layer = mesh.uv_layers.new(name="ALCT_Tile", do_init=False)
    layer.data.foreach_set("uv", (coords / tile_cm + .5).astype(np.float32).ravel())
    mesh.uv_layers.active_index = 0
    mesh.uv_layers[0].active_render = True
    mesh.update()
    return layer


def save_editable(obj, out):
    """Keep the original scale and pivot, with all three maps packed for hand editing."""
    for mat in obj.data.materials:
        for node in mat.node_tree.nodes:
            if node.type == 'TEX_IMAGE' and not node.image.packed_file:
                node.image.pack()
                node.image.filepath = "//" + Path(node.image.filepath).name
    center = np.asarray(obj.bound_box).mean(axis=0).tolist()
    extent = max(obj.dimensions)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                space = area.spaces.active
                space.region_3d.view_distance = extent * 2
                space.region_3d.view_location = center
                space.clip_end = max(space.clip_end, extent * 10)
                space.shading.type = 'MATERIAL'
    if 'FINISHED' not in bpy.ops.wm.save_as_mainfile(filepath=str(out / "Hero.blend"), copy=True,
                                                     compress=True, relative_remap=False):
        raise ValueError("Could not save packed Hero.blend")


def _project(out, cfg, retries):
    from hero_projection import project
    from hero_review import review
    options = cfg["hero"]
    obj, high, info = geometry(out, cfg)
    options["margin_px"] = info["unwrap"][-1].get("margin_px", 2)
    if options.get("source_uv_sha256", info["mesh_uv_sha256"]) != info["mesh_uv_sha256"]:
        raise ValueError("Source maps were authored for a different hero mesh or UV atlas")
    info.update(signature=cfg["signature"], blender=bpy.app.version_string, passed=False, projection_retries=retries,
                finish=cfg["finish"], source_sha256=sha(out / "source.json"))
    info["uv"] = review(obj, out, options, 'uv')
    write(out / "review.json", info)
    if not info["uv"]["passed"]:
        raise ValueError("UV review failed. Inspect review.json")
    activate(obj)
    layer = None
    if "source_uv_sha256" not in options and any(m["textures"] for m in cfg["materials"].values()):
        layer = tiled_uv(obj.data, cfg["finish"].get("uv_tile_cm", 100))
    projected, info["projection"] = project(high, obj, cfg["materials"], out, options, info["retopology"])
    return obj, info, layer, projected


def main(request):
    if bpy.app.version < (5, 0, 0):
        raise RuntimeError("Blender 5.0 or later is required for hero assets")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.dont_write_bytecode = True
    from hero_bake import bake
    from hero_review import review
    from hero_tangent import ProjectionDefect

    cfg = json.loads(request.read_text(encoding="utf-8"))
    options = cfg["hero"]
    out = request.parent
    retries = []
    preserve = set()
    while True:
        try:
            obj, info, layer, projected = _project(out, dict(cfg, preserve=preserve), retries)
            break
        except ProjectionDefect as exc:
            # Never change an authored UV layout or silently override a manual cage.
            affected = set(exc.labels) - preserve
            retries.append(dict(parts=exc.labels, reason=str(exc), probes=exc.attempts))
            write(out / "projection_retries.json", retries)
            if not affected or "layout" in cfg or options["cage_cm"] or len(retries) > 2:
                raise
            preserve.update(affected)
            print("Retrying projection with original high topology on", sorted(affected), flush=True)
    info["bake"] = bake(obj, cfg["materials"], out, options,
                        source_uv=layer.name if layer else None, projected=projected)
    for image in projected.values():
        bpy.data.images.remove(image)
    for node in obj.data.materials[0].node_tree.nodes:
        if node.type == "TEX_IMAGE":
            node.image.name = Path(node.image.filepath).name
    if layer:
        obj.data.uv_layers.remove(layer)
    info["beauty"] = review(obj, out, options, 'beauty')
    save_editable(obj, out)
    info["files"] = {name: sha(out / name) for name in
                     ("mesh.json", "Hero.blend", "BaseColor.png", "Normal.png", "ORM.png")}
    for name in ("BaseColor.png", "Normal.png", "ORM.png"):
        info["files"]["projection/" + name] = sha(out / "projection" / name)
    for phase in ("uv", "beauty"):
        for iteration in info[phase]["rounds"]:
            for view in iteration["views"]:
                info["files"][view["file"]] = sha(out / view["file"])
    info["passed"] = info["beauty"]["passed"] and fingerprint(obj.data) == info["mesh_uv_sha256"]
    write(out / "review.json", info)
    if not info["passed"]:
        raise ValueError("Final image review failed or UVs changed since baking. Inspect review.json")


if __name__ == "__main__":
    request = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    try:
        main(request)
    except Exception as exc:
        write(request.parent / "error.json", {"message": str(exc)})
        traceback.print_exc()
        raise
