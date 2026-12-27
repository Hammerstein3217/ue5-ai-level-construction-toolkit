"""Blender-only QuadriFlow candidate for one closed, dense Hero part."""

import math
import threading

import bmesh
import bpy
from mathutils.bvhtree import BVHTree


def _topology(bm):
    """Track shell count and Euler characteristic per shell, including through-holes."""
    bm.normal_update()
    if (not bm.faces or not all(v.is_manifold for v in bm.verts)
            or not all(e.is_contiguous for e in bm.edges)
            or any(not f.calc_area() > 0 for f in bm.faces)
            or not bm.calc_volume(signed=True) > 0):
        raise ValueError("QuadriFlow needs closed, consistently wound, non-degenerate solids")
    pending = set(bm.verts)
    shells = []
    while pending:
        component = [pending.pop()]
        degree = 0
        for vertex in component:
            degree += len(vertex.link_edges)
            for edge in vertex.link_edges:
                other = edge.other_vert(vertex)
                if other in pending:
                    pending.remove(other)
                    component.append(other)
        # A closed triangulated surface has E = sum(degrees)/2, F = 2E/3.
        shells.append(len(component) - degree // 6)
    return sorted(shells)


def _project(mesh, source, topology):
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        for vertex in bm.verts:
            point, _, _, _ = source.find_nearest(vertex.co)
            if point is None:
                raise ValueError("Could not project QuadriFlow vertex onto source")
            vertex.co = point
        bm.normal_update()
        bmesh.ops.triangulate(bm, faces=list(bm.faces), quad_method="BEAUTY", ngon_method="BEAUTY")
        if _topology(bm) != topology:
            raise ValueError("QuadriFlow changed the number of shells or through-holes")
        for face in bm.faces:
            _, normal, _, _ = source.find_nearest(face.calc_center_median())
            if normal is None or face.normal.dot(normal) <= 0:
                raise ValueError("Folded triangle after projecting onto source")
        bm.verts.index_update()
        vertices = [tuple(v.co) for v in bm.verts]
        faces = [tuple(v.index for v in f.verts) for f in bm.faces]
        if len(set(vertices)) != len(vertices):
            raise ValueError("Projection collapsed distinct vertices onto the same point")
        return vertices, faces
    finally:
        bm.free()


def quad_flow(verts, tris, target_triangles):
    """Return projected triangle buffers in Blender coordinates, or reject the candidate."""
    if threading.current_thread() is not threading.main_thread() or bpy.context.mode != 'OBJECT':
        raise ValueError("QuadriFlow requires Blender's main thread in object mode")
    if type(target_triangles) is not int or target_triangles < 4:
        raise ValueError("Invalid QuadriFlow triangle target")
    if (len(verts) < 4 or len(tris) < 4
            or any(len(v) != 3 or not all(map(math.isfinite, v)) for v in verts)
            or any(len(t) != 3 or len(set(t)) != 3
                   or any(type(i) is not int or not 0 <= i < len(verts) for i in t) for t in tris)):
        raise ValueError("Invalid QuadriFlow triangle buffers")
    mesh = bpy.data.meshes.new("ALCT_QuadriFlow")
    obj = None
    try:
        mesh.from_pydata(verts, [], tris)
        if mesh.validate():
            raise ValueError("Input failed Blender mesh validation")
        bm = bmesh.new()
        try:
            bm.from_mesh(mesh)
            topology = _topology(bm)
        finally:
            bm.free()
        source = BVHTree.FromPolygons(verts, tris, all_triangles=True)
        obj = bpy.data.objects.new("ALCT_QuadriFlow", mesh)
        bpy.context.scene.collection.objects.link(obj)
        # EXEC_DEFAULT is synchronous. Override context instead of changing the
        # active object or the selection belonging to the rest of the assembly.
        with bpy.context.temp_override(object=obj, active_object=obj,
                                       selected_objects=[obj], selected_editable_objects=[obj]):
            status = bpy.ops.object.quadriflow_remesh(
                'EXEC_DEFAULT', False, use_mesh_symmetry=False, use_preserve_sharp=True,
                mode='FACES', target_faces=target_triangles // 2, seed=0)
        if status != {'FINISHED'} or not any(len(p.vertices) == 4 for p in mesh.polygons):
            raise ValueError("QuadriFlow returned no quad mesh")
        return _project(mesh, source, topology)
    except (RuntimeError, OverflowError, TypeError) as exc:
        raise ValueError(f"QuadriFlow failed: {exc}") from exc
    finally:
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.meshes.remove(mesh)
