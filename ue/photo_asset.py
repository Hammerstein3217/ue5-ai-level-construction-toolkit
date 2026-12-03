"""Bake generated visual-only mesh buffers into reusable Unreal assets."""

from pathlib import Path
import re
import struct
import time

import unreal as u

from alct.blockout import BlockoutError
from alct.photo_prop import ASSET_ROOT, MESH_HEADER, MESH_MAGIC


TAG = "ALCTPhotoFingerprint"


def must(condition, code, message):
    if not condition:
        raise BlockoutError(code, message)


def linear_channel(value):
    value /= 255.0
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def load_mesh(path):
    data = memoryview(path.read_bytes())
    must(len(data) >= MESH_HEADER.size, "PHOTO_BUFFER", "Mesh buffer is truncated.")
    magic, vertices, triangles = MESH_HEADER.unpack_from(data)
    offsets = (MESH_HEADER.size, MESH_HEADER.size + 12 * vertices,
               MESH_HEADER.size + 16 * vertices, MESH_HEADER.size + 16 * vertices + 12 * triangles)
    must(magic == MESH_MAGIC and 3 <= vertices <= 900_000 and 4 <= triangles <= 1_800_000
         and offsets[-1] == len(data), "PHOTO_BUFFER", "Mesh buffer header or count is invalid.")
    start, color_start, index_start, end = offsets
    buffers = u.GeometryScriptSimpleMeshBuffers()
    positions = list(struct.iter_unpack("<fff", data[start:color_start]))
    buffers.set_editor_property("vertices", [u.Vector(*v) for v in positions])
    extent = max(max(row[i] for row in positions) - min(row[i] for row in positions) for i in range(3))
    must(extent > 0, "PHOTO_BUFFER", "Mesh buffer has no spatial extent.")
    buffers.set_editor_property("uv0", [
        u.Vector2D(0.5 + (x + 0.21 * y) / extent, 0.5 - (z + 0.37 * y) / extent)
        for x, y, z in positions
    ])
    lut = [linear_channel(i) for i in range(256)]
    colors = [u.LinearColor(lut[r], lut[g], lut[b], a / 255.0)
              for r, g, b, a in struct.iter_unpack("<BBBB", data[color_start:index_start])]
    buffers.set_editor_property("vertex_colors", colors)
    buffers.set_editor_property("triangles", [u.IntVector(*f) for f in struct.iter_unpack("<III", data[index_start:end])])
    mesh = u.new_object(u.DynamicMesh)
    mesh.append_buffers_to_mesh(buffers)
    must(mesh.get_triangle_count() == triangles and mesh.get_is_closed_mesh(),
         "PHOTO_TOPOLOGY", "Generated shell did not survive Unreal's mesh import as a closed surface.")
    must(u.GeometryScript_MeshQueries.get_has_vertex_colors(mesh), "PHOTO_COLORS", "Mesh colors were not imported.")
    u.GeometryScript_Normals.set_per_vertex_normals(mesh)
    return mesh, vertices, triangles


def photo_material(folder, signature):
    path = folder + "/M_ExteriorPhoto"
    lib = u.EditorAssetLibrary
    if lib.does_asset_exist(path):
        mat = u.load_asset(path)
        must(isinstance(mat, u.Material) and lib.get_metadata_tag(mat, TAG) == signature,
             "PHOTO_PACKAGE_CONFLICT", f"Existing material has a different source: {path}.")
        return mat
    mat = u.AssetToolsHelpers.get_asset_tools().create_asset(
        "M_ExteriorPhoto", folder, u.Material, u.MaterialFactoryNew(),
    )
    must(mat, "PHOTO_MATERIAL", "Could not create the photo-prop material.")
    edit = u.MaterialEditingLibrary
    source = edit.create_material_expression(mat, u.MaterialExpressionVertexColor, -280, 0)
    must(edit.connect_material_property(source, "", u.MaterialProperty.MP_BASE_COLOR)
         and edit.connect_material_property(source, "A", u.MaterialProperty.MP_ROUGHNESS),
         "PHOTO_MATERIAL", "Could not wire vertex color and roughness channels.")
    edit.recompile_material(mat)
    lib.set_metadata_tag(mat, TAG, signature)
    must(lib.save_loaded_asset(mat, False), "PHOTO_MATERIAL", "Could not save the photo-prop material.")
    return mat


def bake_photo_asset(job, editor):
    start = time.perf_counter()
    asset_path, signature = job["asset"], job["signature"]
    must(re.fullmatch(re.escape(ASSET_ROOT) + r"/[a-z][a-z0-9_]{0,47}/SM_Exterior", asset_path)
         and re.fullmatch(r"[a-f0-9]{64}", signature), "PHOTO_ASSET_PATH", "Invalid photo-prop package or fingerprint.")
    path = Path(job["buffer"]).resolve()
    must(path.is_relative_to(editor.saved / "PhotoProp"), "PHOTO_BUFFER", "Mesh buffer is outside the experiment directory.")
    mesh, vertices, triangles = load_mesh(path)
    folder = asset_path.rsplit("/", 1)[0]
    material = photo_material(folder, signature)
    lib = u.EditorAssetLibrary
    if lib.does_asset_exist(asset_path):
        existing = u.load_asset(asset_path)
        must(isinstance(existing, u.StaticMesh) and lib.get_metadata_tag(existing, TAG) == signature,
             "PHOTO_PACKAGE_CONFLICT", f"Existing mesh has a different source: {asset_path}.")
        return {"path": asset_path, "vertices": vertices, "triangles": triangles, "reused": True}

    options = u.GeometryScriptCreateNewStaticMeshAssetOptions()
    options.set_editor_property("enable_recompute_normals", False)
    options.set_editor_property("enable_collision", False)
    asset, outcome = u.GeometryScript_NewAssetUtils.create_new_static_mesh_asset_from_mesh(mesh, asset_path, options)
    must(isinstance(asset, u.StaticMesh) and outcome == u.GeometryScriptOutcomePins.SUCCESS,
         "PHOTO_BAKE", f"Could not bake {asset_path}.")
    asset.set_editor_property("static_materials", [
        u.StaticMaterial(material_interface=material, material_slot_name="Photo Exterior")
    ])
    lib.set_metadata_tag(asset, TAG, signature)
    must(lib.save_loaded_asset(asset, False), "PHOTO_BAKE", f"Could not save {asset_path}.")
    return {"path": asset_path, "material": material.get_path_name().split(".")[0],
            "vertices": vertices, "triangles": triangles, "closed": True, "reused": False,
            "editor_work_seconds": round(time.perf_counter() - start, 2)}
