"""Read a static mesh for Studio without writing to the source package."""

import unreal as u
from alct.blockout import BlockoutError


def read_static_mesh(path):
    source = u.EditorAssetLibrary.load_asset(path)
    if not isinstance(source, u.StaticMesh):
        raise BlockoutError("INVALID_ASSET", "请选择工程中的 Static Mesh：" + path)
    mesh = u.DynamicMesh()
    _, outcome = u.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
        source, mesh, u.GeometryScriptCopyMeshFromAssetOptions(), u.GeometryScriptMeshReadLOD())
    if outcome != u.GeometryScriptOutcomePins.SUCCESS:
        raise BlockoutError("MESH_READ", "UE 无法读取此静态网格：" + path)
    bounds = source.get_bounding_box()
    if mesh.get_triangle_count() > 3500:
        u.GeometryScript_MeshSimplification.apply_simplify_to_triangle_count(
            mesh, 3500, u.GeometryScriptSimplifyMeshOptions())
    query = u.GeometryScript_MeshQueries
    points, indices, triangles = [], {}, []
    triangle_slots = next(getattr(query, name) for name in dir(query) if name.startswith("get_num_triangle"))
    for tid in range(triangle_slots(mesh)):
        valid, a, b, c = query.get_triangle_positions(mesh, tid)
        if valid:
            face = []
            for v in (a, c, b):
                xyz = tuple(round(n, 4) for n in (v.x, v.y, v.z))
                if xyz not in indices:
                    indices[xyz] = len(points)
                    points.append(xyz)
                face.append(indices[xyz])
            triangles.append(face)
    if not triangles:
        raise BlockoutError("MESH_READ", "静态网格没有可预览的三角面：" + path)
    return {"bounds": [[v.x, v.y, v.z] for v in (bounds.min, bounds.max)],
            "mesh": {"vertices": points, "triangles": triangles}}
