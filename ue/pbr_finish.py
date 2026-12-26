"""Geometry Script surface finishing for publishable static meshes (centimetres)."""

import math

import unreal as u

from alct.blockout import BlockoutError


def smooth_normals(mesh, angle):
    """Split only at creases. Weight broad faces more than narrow bevel strips."""
    split = u.GeometryScriptSplitNormalsOptions()
    split.split_by_opening_angle = True
    split.opening_angle_deg = angle
    weights = u.GeometryScriptCalculateNormalsOptions()
    weights.angle_weighted = True
    weights.area_weighted = True
    mesh.compute_split_normals(split, weights)


def _check_solid(mesh, *, remember=False, original=()):
    if not mesh.get_triangle_count() or not mesh.get_is_closed_mesh():
        raise BlockoutError("GEOMETRY_FAILED", "The render mesh must be a non-empty closed solid.")
    area, volume = mesh.get_mesh_volume_area()
    if not (0 < area < math.inf and 0 < volume < math.inf):
        raise BlockoutError("GEOMETRY_FAILED", "Check winding and dimensions of the solid.")
    directions = []
    for tid in range(mesh.get_triangle_count()):
        normal, valid = mesh.get_triangle_face_normal(tid)
        x, y, z = normal.x, normal.y, normal.z
        if not valid or not (0.99 < x*x + y*y + z*z < 1.01):
            raise BlockoutError("GEOMETRY_FAILED", f"Degenerate triangle {tid}. Check the source or reduce bevel_cm.")
        if remember:
            directions.append((x, y, z))
        # UE bevel insets existing triangles and appends the new ones. Overwide
        # insets can invert the original faces without opening the solid.
        if tid < len(original):
            a, b, c = original[tid]
            if a*x + b*y + c*z <= 0:
                raise BlockoutError("GEOMETRY_FAILED", f"Bevel inverted triangle {tid}. Reduce bevel_cm.")
    return directions


def finish_geometry(mesh, spec):
    """Finish one part before appending it so its crease threshold is respected."""
    mesh.compact_mesh()
    before = mesh.get_triangle_count()
    angle = spec.get("normal_angle_deg", 60)
    width = spec.get("bevel_cm", 0)
    original = _check_solid(mesh, remember=bool(width))
    if width:
        _, edges = mesh.select_mesh_sharp_edges(spec.get("bevel_angle_deg", 45))
        if edges.get_mesh_selection_info()[1]:
            bounds = mesh.get_mesh_bounding_box()
            extent = bounds.max - bounds.min
            if width * 2 >= min(extent.x, extent.y, extent.z):
                raise BlockoutError("GEOMETRY_FAILED", "Use a bevel narrower than half the part thickness.")
            options = u.GeometryScriptMeshBevelSelectionOptions()
            options.bevel_distance = width
            options.subdivisions = spec.get("bevel_segments", 3) - 1
            options.infer_material_id = True
            mesh.apply_mesh_bevel_edge_selection(edges, options)
            mesh.compact_mesh()
            if mesh.get_triangle_count() <= before:
                raise BlockoutError("GEOMETRY_FAILED", "Failed to bevel selected edges. Check bevel_cm.")
            _check_solid(mesh, original=original)
    smooth_normals(mesh, angle)
    return {"input_triangles": before, "bevel_triangles_added": mesh.get_triangle_count() - before,
            "triangles": mesh.get_triangle_count(), "normal_angle_deg": angle}


def _side(a, b, p):
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def _separated(first, second):
    # Counter-clockwise triangles. Touching a shared edge or vertex is legal.
    for i, b in enumerate(first):
        a = first[i - 1]
        if all(_side(a, b, p) <= 0 for p in second):
            return True
    return False


def _check_overlap(grid, size, tri, tid, channel):
    # Broad phase in UV space. Check only neighbours sharing a grid cell.
    xs, ys = zip(*tri)
    left, right = int(min(xs) * size), int(max(xs) * size)
    bottom, top = int(min(ys) * size), int(max(ys) * size)
    for x in range(left, right + 1):
        for y in range(bottom, top + 1):
            bucket = grid.setdefault((x, y), [])
            for other, otid, ox, oy in bucket:
                if x != max(left, ox) or y != max(bottom, oy):
                    continue  # only compare in the first common cell
                if not _separated(tri, other) and not _separated(other, tri):
                    raise BlockoutError("UV_FAILED", f"UV{channel} overlaps on triangles {tid} and {otid}. "
                                        "Check the geometry or increase lightmap_resolution.")
            bucket.append((tri, tid, left, bottom))


def verify_uv(mesh, channel, packed):
    """Validate every UV triangle, including overlaps on packed channels."""
    selection = u.GeometryScriptMeshSelection()
    _, _, area, _, bounds, valid, missing = mesh.get_mesh_uv_size_info(channel, selection)
    if not valid or missing or not 0 < area < math.inf:
        raise BlockoutError("UV_FAILED", f"Missing or invalid UVs on channel {channel}.")
    if packed and (min(bounds.min.x, bounds.min.y) < 0 or max(bounds.max.x, bounds.max.y) > 1):
        raise BlockoutError("UV_FAILED", f"UV{channel} outside [0,1]. Check lightmap_resolution.")
    grid = {}
    size = min(256, math.isqrt(mesh.get_triangle_count()))
    for tid in range(mesh.get_triangle_count()):
        a, b, c, valid = mesh.get_triangle_u_vs(channel, tid)
        tri = (a.x, a.y), (b.x, b.y), (c.x, c.y)
        cross = _side(*tri)
        if not valid or not math.isfinite(cross) or not cross:
            raise BlockoutError("UV_FAILED", f"Invalid or zero-area UV{channel} on triangle {tid}.")
        if packed:
            _check_overlap(grid, size, tri if cross > 0 else tri[::-1], tid, channel)
    return {"area": area, "islands": mesh.get_num_uv_islands(channel)[0], "packed": packed}


def verify_tangents(mesh):
    """A tangent layer can exist even if some triangles lack valid frames."""
    for tid in range(mesh.get_triangle_count()):
        _, valid, normals, tangents, bitangents = mesh.get_triangle_normal_tangents(tid)
        if not valid:
            raise BlockoutError("GEOMETRY_FAILED", f"Missing tangent frame on triangle {tid}.")
        for layer in (normals, tangents, bitangents):
            for v in (layer.vector0, layer.vector1, layer.vector2):
                if not (0.99 < v.x*v.x + v.y*v.y + v.z*v.z < 1.01):
                    raise BlockoutError("GEOMETRY_FAILED", f"Invalid normal or tangent on triangle {tid}. "
                                        "Check smoothing angle, UVs and bevel width.")


def finish_uv(mesh, spec):
    """UV0 is a tiling projection or an atlas. UV1 is a separate lightmap atlas."""
    mesh.compact_mesh()
    mesh.set_num_uv_sets(2)
    mesh.clear_uv_channel(0)
    mode = spec.get("uv_mode", "box")
    if mode == "unwrap":
        mesh.auto_generate_x_atlas_mesh_u_vs(0, u.GeometryScriptXAtlasOptions())
    elif mode == "box":
        transform = u.Transform(scale=[spec.get("uv_tile_cm", 100)] * 3)
        # A minimum of 1 keeps thin/isolated triangles on their dominant axis.
        mesh.set_mesh_u_vs_from_box_projection(0, transform, u.GeometryScriptMeshSelection(), 1)
    else:
        raise BlockoutError("UV_FAILED", f"Unsupported UV mode: {mode}")
    base = verify_uv(mesh, 0, mode == "unwrap")
    mesh.copy_uv_set(0, 1)
    pack = u.GeometryScriptRepackUVsOptions()
    pack.target_image_width = spec.get("lightmap_resolution", 128)
    mesh.repack_mesh_u_vs(1, pack)
    try:
        lightmap = verify_uv(mesh, 1, True)
    except BlockoutError:
        if mode != "box":
            raise
        # Box charts may fold over themselves on concave/rounded corners.
        # Cut a fresh lightmap atlas without altering the tiled UV0.
        mesh.clear_uv_channel(1)
        mesh.auto_generate_x_atlas_mesh_u_vs(1, u.GeometryScriptXAtlasOptions())
        mesh.repack_mesh_u_vs(1, pack)
        lightmap = verify_uv(mesh, 1, True)
        lightmap["recharted"] = True
    tangents = u.GeometryScriptTangentsOptions()
    tangents.type = u.GeometryScriptTangentTypes.STANDARD_MIKK_T
    mesh.compute_tangents(tangents)
    verify_tangents(mesh)
    return {"uv_mode": mode, "uv0": base, "uv1": lightmap, "tangents": "MikkTSpace"}


def finish_mesh(mesh, spec):
    return {**finish_geometry(mesh, spec), **finish_uv(mesh, spec)}
