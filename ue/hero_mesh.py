"""Exchange the UE render mesh in centimetres, retaining each corner of the baked atlas."""

import hashlib
import math
from pathlib import Path
import struct

import unreal as u

from alct.blockout import BlockoutError, vector
from alct.editor import read_path, write_json
from alct.game_asset import require
from alct.mesh_data import ue_faces, valid_shell
from pbr_finish import _check_solid, verify_tangents, verify_uv


def export_source(job, evaluated):
    """Write compact UE winding and positions in the final, pivot-relative space."""
    path = Path(job["hero_source"])
    require(path.is_absolute() and path.suffix.lower() == ".json", "Expected an absolute hero source JSON path.")
    parts = []
    offset = u.Vector(*(-v for v in job["pivot_cm"]))
    for label, mesh, info in evaluated:
        mesh.translate_mesh(offset)
        mesh.compact_mesh()
        _check_solid(mesh)
        vertices, triangles = [], []
        for vid in range(mesh.get_vertex_count()):
            v, valid = mesh.get_vertex_position(vid)
            require(valid, f"{label}: missing vertex {vid}.", "GEOMETRY_FAILED")
            vertices.append([v.x, v.y, v.z])
        for tid in range(mesh.get_triangle_count()):
            t, valid = mesh.get_triangle_indices(tid)
            require(valid, f"{label}: missing triangle {tid}.", "GEOMETRY_FAILED")
            triangles.append([t.x, t.y, t.z])
        parts.append(dict(label=label, slot=job["slots"][label], vertices=vertices, triangles=triangles, **info))
    require(parts and len(parts) == len(job["slots"]), "Missing source geometry.", "GEOMETRY_FAILED")
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, {"parts": parts})
    return dict(hero_source=str(path), parts=len(parts), vertices=sum(len(p["vertices"]) for p in parts),
                triangles=sum(len(p["triangles"]) for p in parts))


def _validate(part, slots):
    label = part.get("label") if isinstance(part, dict) else None
    require(isinstance(label, str) and label in slots and slots[label] == part.get("slot"),
            f"Unknown hero part or changed material assignment: {label}.", "HERO_MESH")
    vertices, triangles = part.get("vertices"), part.get("triangles")
    require(valid_shell(vertices, triangles), f"{label}: expected a closed indexed triangle mesh.", "HERO_MESH")
    try:
        require(ue_faces(vertices, triangles) == triangles, f"{label}: expected UE winding.", "HERO_MESH")
    except ValueError as exc:
        raise BlockoutError("HERO_MESH", f"{label}: {exc}") from exc
    for key in ("uv", "normals"):
        rows = part.get(key)
        require(isinstance(rows, list) and len(rows) == len(triangles),
                f"{label}: expected {key} for each triangle.", "HERO_MESH")
        for tid, row in enumerate(rows):
            valid = isinstance(row, list) and len(row) == 3
            if key == "uv":
                valid = valid and all(vector(v, 2, 0, 1) for v in row)
            else:
                valid = valid and all(vector(v, 3, -1.001, 1.001) and abs(math.hypot(*v) - 1) < .001 for v in row)
            require(valid, f"{label}: invalid {key} at triangle {tid}.", "HERO_MESH")
    return label


def _import_part(part, slot):
    # SimpleMeshBuffers stores attributes per vertex. Splitting the positions
    # at shading or UV seams would open the solid, so build overlays separately.
    mesh = u.DynamicMesh()
    buffers = u.GeometryScriptSimpleMeshBuffers()
    buffers.set_editor_property("vertices", [u.Vector(*v) for v in part["vertices"]])
    buffers.set_editor_property("triangles", [u.IntVector(*t) for t in part["triangles"]])
    mesh.append_buffers_to_mesh(buffers, slot)
    require(mesh.get_triangle_count() == len(part["triangles"]), "UE dropped hero triangles.", "HERO_MESH")
    _check_solid(mesh)
    mesh.set_num_uv_sets(1)
    elements = {}
    for tid, triangle in enumerate(part["triangles"]):
        indices = []
        for vid, uv in zip(triangle, part["uv"][tid]):
            key = (vid, *uv)
            if key not in elements:
                _, element, valid = mesh.add_uv_element_to_mesh(0, u.Vector2D(*uv), True)
                require(valid, f"Could not add UV element at {tid}.", "HERO_MESH")
                elements[key] = element
            indices.append(elements[key])
        _, valid = mesh.set_mesh_triangle_uv_element_i_ds(0, tid, u.IntVector(*indices), True)
        require(valid, f"Could not set hero UVs at {tid}.", "HERO_MESH")
        normals = u.GeometryScriptTriangle(*(u.Vector(*v) for v in part["normals"][tid]))
        _, valid = mesh.set_mesh_triangle_normals(tid, normals, True)
        require(valid, f"Could not set hero normals at {tid}.", "HERO_MESH")
    return mesh


def corner_digest(mesh):
    """Compare the source LOD after reload, tolerating triangle and vertex renumbering."""
    records = []
    for tid in range(mesh.get_triangle_count()):
        valid, a, b, c = mesh.get_triangle_positions(tid)
        slot, material_ok = mesh.get_triangle_material_id(tid)
        _, n0, n1, n2, normals_ok = mesh.get_triangle_normals(tid)
        u0, u1, u2, uv_ok = mesh.get_triangle_u_vs(0, tid)
        x0, x1, x2, lm_ok = mesh.get_triangle_u_vs(1, tid)
        require(valid and material_ok and normals_ok and uv_ok and lm_ok,
                f"Missing corner attributes at {tid}.", "ASSET_VERIFY")
        corners = []
        for p, n, uv, lm in zip((a, b, c), (n0, n1, n2), (u0, u1, u2), (x0, x1, x2)):
            require((uv.x, uv.y) == (lm.x, lm.y), "Hero atlas changed between channels.", "ASSET_VERIFY")
            corners.append(struct.pack("<8f", p.x, p.y, p.z, n.x, n.y, n.z, uv.x, uv.y))
        first = corners.index(min(corners))
        records.append(struct.pack("<i", slot) + b"".join(corners[first:] + corners[:first]))
    digest = hashlib.sha256()
    for record in sorted(records):
        digest.update(record)
    return digest.hexdigest()


def assemble_hero(job):
    """Blender already applied the pivot and packed all solids into one non-overlapping atlas."""
    path = Path(job["hero_mesh"])
    require(path.is_absolute() and path.is_file(), "Missing refined mesh JSON.", "HERO_MESH")
    data = read_path(path)
    parts = data.get("parts") if isinstance(data, dict) else None
    require(isinstance(parts, list) and len(parts) == len(job["slots"]) > 0, "Missing hero parts.", "HERO_MESH")
    mesh = u.DynamicMesh()
    mesh.enable_material_i_ds()
    slots = sorted(job["materials"])
    info = {}
    for part in parts:
        label = _validate(part, job["slots"])
        require(label not in info, f"Repeated hero part {label}.", "HERO_MESH")
        solid = _import_part(part, slots.index(part["slot"]))
        mesh.append_mesh(solid, u.Transform())
        info[label] = dict(triangles=solid.get_triangle_count(), vertices=solid.get_vertex_count(), slot=part["slot"])
    mesh.compact_mesh()
    require(mesh.get_is_closed_mesh() and mesh.get_triangle_count() == sum(p["triangles"] for p in info.values()),
            "Combined hero mesh lost triangles or closed boundaries.", "HERO_MESH")
    mesh.set_num_uv_sets(2)
    mesh.copy_uv_set(0, 1)
    uv0 = verify_uv(mesh, 0, True)
    uv1 = verify_uv(mesh, 1, True)
    tangents = u.GeometryScriptTangentsOptions()
    tangents.type = u.GeometryScriptTangentTypes.STANDARD_MIKK_T
    mesh.compute_tangents(tangents)
    verify_tangents(mesh)
    return mesh, dict(parts=info, vertices=mesh.get_vertex_count(), triangles=mesh.get_triangle_count(),
                      uv_mode="unwrap", uv0=uv0, uv1=uv1, tangents="MikkTSpace", hero_corners=corner_digest(mesh))
