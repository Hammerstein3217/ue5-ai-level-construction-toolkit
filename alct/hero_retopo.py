"""Build the runtime topology per solid. Blender worker only."""
import math
import bmesh
import bpy

from hero_distance import check_surface, measure
from hero_quad import quad_flow


def _collapse(verts, tris, target):
    """Conservative triangle reduction for an already feature-aligned surface."""
    mesh = bpy.data.meshes.new("Reduction")
    obj = None
    try:
        mesh.from_pydata(verts, [], tris)
        obj = bpy.data.objects.new("Reduction", mesh)
        bpy.context.scene.collection.objects.link(obj)
        mod = obj.modifiers.new("Quadric error reduction", 'DECIMATE')
        mod.decimate_type = 'COLLAPSE'
        mod.ratio = target / len(tris)
        mod.use_collapse_triangulate = True
        evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
        return [tuple(v.co) for v in evaluated.vertices], [p.vertices[:] for p in evaluated.polygons]
    finally:
        if obj:
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.meshes.remove(mesh)


def _sharp(verts, triangles, cutoff):
    bm = bmesh.new()
    try:
        vs = [bm.verts.new(p) for p in verts]
        for face in triangles:
            if len(face) != 3:
                raise ValueError("Non-triangle after remeshing")
            bm.faces.new([vs[i] for i in face])
        bm.verts.index_update()
        bm.normal_update()
        if not all(e.is_contiguous for e in bm.edges) or not all(v.is_manifold for v in vs):
            raise ValueError("Non-manifold low mesh")
        return [tuple(v.index for v in e.verts) for e in bm.edges if e.calc_face_angle(0) > cutoff]
    finally:
        bm.free()


def _candidate(part, high, simple, ratio, allow_flow):
    verts, faces, sharp, stats = high
    target = max(12, 2 * round(ratio * len(faces) / 2))
    method = "preserved"
    if target >= len(faces):
        return high, "preserved"
    if allow_flow and len(faces) >= 1024 and not sharp and not stats["sharp_edges_beveled"]:
        verts, faces = quad_flow(verts, faces, target)
        method = "quadriflow"
    else:
        if simple and len(simple[1]) < len(faces) and ratio < .9:
            verts, faces = simple[:2]
            method = "feature_rebuild"
        if len(faces) > target and (method == "preserved" or len(faces) > 1.5 * target):
            verts, faces = _collapse(verts, faces, target)
            method = "quadric" if method == "preserved" else "feature_rebuild_quadric"
    if len(faces) >= len(high[1]):
        return high, "preserved"
    topology = check_surface(verts, faces, part["label"] + " low")
    if topology["shells"] != stats["high_topology"]["shells"]:
        raise ValueError("Simplification changed shell count, nesting or genus")
    edges = _sharp(verts, faces, math.radians(part["normal_angle_deg"]))
    return (verts, faces, edges, stats), method


def audit(high, low, labels, options):
    result = measure(high, low, labels)
    for row in result["parts"].values():
        # Automatic error follows part dimensions, not assembly size.
        limit = options["max_deviation_cm"] or min(row["extent_cm"] * .015, row["min_extent_cm"] * .08)
        row["limit_cm"] = limit
        row["volume_ratio"] = row["low_topology"]["volume_cm3"] / row["high_topology"]["volume_cm3"]
        row["passed"] = (row["low_triangles"] <= row["high_triangles"] and
                         row["max_distance_cm"] <= limit and .92 <= row["volume_ratio"] <= 1.08)
    result["target_ratio"] = options["low_ratio"]
    result["actual_ratio"] = result["low_triangles"] / result["high_triangles"]
    result["passed"] = all(p["passed"] for p in result["parts"].values())
    return result


def build(parts, cfg, high, buffers, simple_bevel, assemble):
    """Retry only out-of-tolerance pieces and preserve minimal solids when necessary."""
    options = cfg["hero"]
    labels = [p["label"] for p in parts]
    ratio = options["low_ratio"]
    attempts, methods, chosen = {k: [] for k in labels}, {}, list(buffers)
    simple = [None] * len(parts)
    if ratio < .9:
        for i, (part, buf) in enumerate(zip(parts, buffers)):
            if buf[3]["sharp_edges_beveled"] and buf[3]["bevel_segments"] > 1:
                try:
                    simple[i] = simple_bevel(part, buf[3])
                except (ValueError, RuntimeError) as exc:
                    # An invalid single bevel is not a reason to discard a valid high mesh.
                    attempts[part["label"]].append(dict(method="feature_rebuild", error=str(exc)))
    pending = set(labels)
    steps = [(ratio, True), (ratio, False), (max(ratio, .56), False),
             (max(ratio, .78), False), (max(ratio, .93), False), (1., False)]
    for keep, flow in dict.fromkeys(steps):
        for i, label in enumerate(labels):
            if label not in pending:
                continue
            if label in cfg.get("preserve", ()) or (buffers[i][3]["bevel_fallback"]
                                                    and not buffers[i][3]["sharp_edges_beveled"]):
                chosen[i], methods[label] = buffers[i], "preserved"
                continue
            try:
                rebuild = simple[i] if keep == ratio else None
                chosen[i], methods[label] = _candidate(parts[i], buffers[i], rebuild, keep, flow)
            except ValueError as exc:
                attempts[label].append(dict(ratio=keep, error=str(exc)))
                try:
                    chosen[i], methods[label] = _candidate(parts[i], buffers[i], None, keep, False)
                except ValueError as fallback:
                    attempts[label].append(dict(ratio=keep, method="quadric", error=str(fallback)))
                    chosen[i], methods[label] = buffers[i], "preserved"
        low, _ = assemble(parts, cfg, chosen)
        try:
            result = audit(high, low, labels, options)
        except ValueError as exc:
            for label in pending:
                attempts[label].append(dict(ratio=keep, error=str(exc)))
        else:
            for label in pending:
                row = result["parts"][label]
                attempts[label].append(dict(method=methods[label], triangles=row["low_triangles"],
                                            max_distance_cm=row["max_distance_cm"], passed=row["passed"]))
            pending = {label for label, row in result["parts"].items() if not row["passed"]}
            if not pending:
                for label in labels:
                    result["parts"][label].update(method=methods[label], attempts=attempts[label])
                return low, result
        data = low.data
        bpy.data.objects.remove(low, do_unlink=True)
        bpy.data.meshes.remove(data)
    raise ValueError(f"No valid retopology for {sorted(pending)}. Check the original solids and deviation tolerance.")
