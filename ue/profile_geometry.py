"""Build and probe closed polygon profiles in their local frame."""

import unreal as u

from alct.blockout import BlockoutError, cross, outline_area, outline_witness


def append_prism(mesh, outline, start_z, end_z):
    outline = outline if outline_area(outline) > 0 else outline[::-1]
    u.GeometryScript_Primitives.append_simple_swept_polygon(
        mesh, u.GeometryScriptPrimitiveOptions(), u.Transform(), [u.Vector2D(*p) for p in outline],
        [u.Vector(0, 0, start_z), u.Vector(0, 0, end_z)],
    )


def cap_triangles(scratch, vertices, rings, top):
    source_ids, constraints = [], []
    for ring in rings:
        start = len(source_ids)
        constraints.extend(u.IntPoint(start + i, start + (i + 1) % len(ring)) for i in range(len(ring)))
        source_ids.extend(ring)
    points = [(vertices[i].x, vertices[i].y) for i in source_ids]
    options = u.GeometryScriptConstrainedDelaunayTriangulationOptions()
    options.set_editor_property("constrained_edges_fill_mode", u.GeometryScriptPolygonFillMode.ODD_WINDING)
    scratch.reset()
    _, scratch_ids, duplicates = u.GeometryScript_Primitives.append_delaunay_triangulation2d(
        scratch, u.GeometryScriptPrimitiveOptions(), u.Transform(),
        [u.Vector2D(*p) for p in points], constraints, options,
    )
    if duplicates or len(scratch_ids) != len(source_ids) or scratch.get_triangle_count() == 0:
        raise BlockoutError("GEOMETRY_FAILED", "Could not triangulate the profile cap.")
    remap = dict(zip(scratch_ids, range(len(points))))
    for i in range(scratch.get_triangle_count()):
        indices, valid = u.GeometryScript_MeshQueries.get_triangle_indices(scratch, i)
        if not valid:
            raise BlockoutError("GEOMETRY_FAILED", "A profile cap triangle is missing.")
        a, b, c = (remap[k] for k in (indices.x, indices.y, indices.z))
        if (cross(points[a], points[b], points[c]) > 0) == top:
            b, c = c, b
        yield u.IntVector(source_ids[a], source_ids[b], source_ids[c])


def append_sections(mesh, sections, holes, recesses):
    vertices, faces = [], []
    scratch = u.new_object(u.DynamicMesh)

    def ring(loop, z, outer):
        order = 1 if (outline_area(loop) > 0) == outer else -1
        start = len(vertices)
        vertices.extend(u.Vector(x, y, z) for x, y in loop[::order])
        return list(range(start, len(vertices)))

    def walls(low, high):
        for i in range(len(low)):
            j = (i + 1) % len(low)
            faces.extend((u.IntVector(low[i], high[j], low[j]), u.IntVector(low[i], high[i], high[j])))

    rings = [ring(s["outline_cm"], s["z_cm"], True) for s in sections]
    for low, high in zip(rings, rings[1:]):
        walls(low, high)
    front, back = [rings[0]], [rings[-1]]
    height = sections[-1]["z_cm"]
    for loop in holes:
        low, high = ring(loop, 0, False), ring(loop, height, False)
        walls(low, high)
        front.append(low)
        back.append(high)
    for recess in recesses:
        loop, depth = recess["outline_cm"], recess["depth_cm"]
        if recess["side"] == "start":
            low, high = ring(loop, 0, False), ring(loop, depth, False)
            front.append(low)
            faces.extend(cap_triangles(scratch, vertices, [high], top=False))
        else:
            low, high = ring(loop, height - depth, False), ring(loop, height, False)
            back.append(high)
            faces.extend(cap_triangles(scratch, vertices, [low], top=True))
        walls(low, high)
    faces.extend(cap_triangles(scratch, vertices, front, top=False))
    faces.extend(cap_triangles(scratch, vertices, back, top=True))
    buffers = u.GeometryScriptSimpleMeshBuffers()
    buffers.set_editor_property("vertices", vertices)
    buffers.set_editor_property("uv0", [u.Vector2D(v.x / 100, v.y / 100) for v in vertices])
    buffers.set_editor_property("triangles", faces)
    mesh.append_buffers_to_mesh(buffers)


def profile_bounds(shape):
    if shape["kind"] == "extrusion":
        return shape["outline_cm"], shape["height_cm"]
    sections = shape["sections"]
    return [point for section in sections for point in section["outline_cm"]], sections[-1]["z_cm"]


def build_profile(mesh, shape):
    loft = shape["kind"] == "profile_loft"
    holes, recesses = shape.get("holes_cm", []), shape.get("recesses", [])
    _, height = profile_bounds(shape)
    if loft:
        append_sections(mesh, shape["sections"], holes, recesses)
    elif holes or recesses:
        outline = shape["outline_cm"]
        sections = [{"z_cm": z, "outline_cm": outline} for z in (0, height)]
        append_sections(mesh, sections, holes, recesses)
    else:
        append_prism(mesh, shape["outline_cm"], 0, height)
    if loft or holes or recesses:
        normals = u.GeometryScriptSplitNormalsOptions()
        normals.set_editor_property("opening_angle_deg", 36.0)
        u.GeometryScript_Normals.compute_split_normals(mesh, normals, u.GeometryScriptCalculateNormalsOptions())


def check_profile_collision(actor, component, shape, ident):
    openings, recesses = shape.get("holes_cm", []), shape.get("recesses", [])
    if not openings and not recesses:
        return
    outline, height = profile_bounds(shape)
    if shape["kind"] == "profile_loft":
        outline = shape["sections"][0]["outline_cm"]
    transform = actor.get_actor_transform()

    def trace(point, backwards=False):
        x, y = point
        first = u.MathLibrary.transform_location(transform, u.Vector(x, y, -1))
        second = u.MathLibrary.transform_location(transform, u.Vector(x, y, height + 1))
        if backwards:
            first, second = second, first
        return component.line_trace_component(first, second, True, False)

    if not trace(outline_witness(outline, openings + [r["outline_cm"] for r in recesses])):
        raise BlockoutError("COLLISION_FAILED", "The solid profile face was missed by a ray.", ident)
    for index, loop in enumerate(openings, 1):
        if trace(outline_witness(loop)):
            raise BlockoutError("COLLISION_FAILED", f"Profile opening {index} is obstructed.", ident)
    for index, recess in enumerate(recesses, 1):
        point = outline_witness(recess["outline_cm"])
        backwards = recess["side"] == "end"
        cut = trace(point, backwards)
        backing = trace(point, not backwards)
        expected = height - recess["depth_cm"] if backwards else recess["depth_cm"]
        other_side = 0 if backwards else height
        for hit, depth in ((cut, expected), (backing, other_side)):
            if not hit:
                raise BlockoutError("COLLISION_FAILED", f"Recess {index} lost its backing.", ident)
            hit_location, _, _, _ = hit
            actual = u.MathLibrary.inverse_transform_location(transform, hit_location).z
            if abs(actual - depth) > 0.02:
                raise BlockoutError("COLLISION_FAILED", f"Recess {index} hit at {actual:.3f}, expected {depth:.3f}.", ident)
