"""Blender UV charts for the combined Hero low mesh."""
import math

import bmesh
import bpy


def padding(size, islands):
    # Reserve ~12% of atlas area for isolated corner pads. A large number
    # of charts can consume the whole atlas with a fixed fractional margin.
    budget = int(.17 * size / math.sqrt(max(islands, 1)))
    return max(2, min(4, round(size / 256), budget))


def _island_count(bm, layer):
    bm.faces.index_update()
    seen = bytearray(len(bm.faces))
    count = 0
    for seed in bm.faces:
        if seen[seed.index]:
            continue
        seen[seed.index] = 1
        count += 1
        stack = [seed]
        while stack:
            for loop in stack.pop().loops:
                other = loop.link_loop_radial_next
                index = other.face.index
                if (not seen[index] and loop[layer].uv == other.link_loop_next[layer].uv
                        and loop.link_loop_next[layer].uv == other[layer].uv):
                    seen[index] = 1
                    stack.append(other.face)
    return count


def _overlaps(mesh):
    bpy.ops.uv.select_all(action="DESELECT")
    # Blender 5.3 can retain face-level UV flags from the preceding probe
    # even after deselecting all loops.
    if hasattr(bmesh.types.BMFace, "uv_select"):
        bm = bmesh.from_edit_mesh(mesh)
        for face in bm.faces:
            face.uv_select = False
    if "FINISHED" not in bpy.ops.uv.select_overlap(extend=False):
        raise ValueError("Blender could not test UV overlaps")
    bm = bmesh.from_edit_mesh(mesh)
    bm.faces.index_update()
    layer = bm.loops.layers.uv.active
    if hasattr(bmesh.types.BMFace, "uv_select"):
        return [f.index for f in bm.faces if f.uv_select]
    return [f.index for f in bm.faces if all(loop[layer].select for loop in f.loops)]


def _cut_charts(mesh, faces):
    """Unfold isolated folded triangles isometrically, then pack with all other islands."""
    bm = bmesh.from_edit_mesh(mesh)
    bm.faces.ensure_lookup_table()
    layer = bm.loops.layers.uv.active
    for i, index in enumerate(faces):
        face = bm.faces[index]
        longest = max(face.loops, key=lambda loop: loop.edge.calc_length())
        origin = longest.vert.co
        edge = longest.link_loop_next.vert.co - origin
        axis = edge.normalized()
        ortho = face.normal.cross(axis).normalized()
        for loop in face.loops:
            v = (loop.vert.co - origin) / edge.length
            loop[layer].uv = (3 + 2 * i + v.dot(axis), v.dot(ortho))
    bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)


def project_charts(mesh, angle, resolution):
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(angle), correct_aspect=False, island_margin=.001)
    repairs = []
    for trial in range(3):
        bpy.ops.uv.select_all(action="SELECT")
        bpy.ops.uv.average_islands_scale()
        bm = bmesh.from_edit_mesh(mesh)
        islands = _island_count(bm, bm.loops.layers.uv.active)
        limit = max(32, len(bm.faces) // 100)
        margin = padding(resolution, islands)
        bpy.ops.uv.pack_islands(rotate=True, rotate_method="CARDINAL", margin_method="FRACTION",
                                margin=(margin + .5) / resolution, shape_method="AABB")
        bad = _overlaps(mesh)
        if trial == 2 or not (0 < len(bad) <= limit):
            break
        repairs.append(len(bad))
        _cut_charts(mesh, bad)
    return dict(angle=angle, overlapping_faces=len(bad), islands=islands, margin_px=margin,
                recharted_faces=repairs)
