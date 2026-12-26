"""Persistent native rendering and collision for ALCT-generated solids."""

import unreal as u

from alct.blockout import BlockoutError, digest
from blockout_color import material_path


TAG = "ALCT.SolidMesh.v1"
FOLDER = "/Game/ALCT/Generated/SolidMeshes"
_support_points = {}


def asset_path(obj, legacy=False):
    key = [TAG, obj["shape"], material_path(obj)]
    if obj["shape"]["kind"] == "mesh" and not legacy:
        key.append("weighted_box_uv_v1")
    return FOLDER + "/SM_" + digest(key)[:32]


def preview_surface(mesh, shape):
    from pbr_finish import smooth_normals

    smooth_normals(mesh, shape.get("normal_angle_deg", 60))
    mesh.set_num_uv_sets(1)
    mesh.set_mesh_u_vs_from_box_projection(0, u.Transform(scale=[100, 100, 100]), u.GeometryScriptMeshSelection(), 1)


def render_component(actor):
    return next((c for c in actor.get_components_by_class(u.StaticMeshComponent)
                 if c.component_has_tag(TAG)), None)


def bake(actor, obj, material):
    root = actor.get_dynamic_mesh_component()
    path = asset_path(obj)
    lib = u.EditorAssetLibrary
    if lib.does_asset_exist(path):
        asset = lib.load_asset(path)
        if not isinstance(asset, u.StaticMesh) or lib.get_metadata_tag(asset, TAG) != path:
            raise BlockoutError("ASSET_CONFLICT", "Occupied generated mesh path: " + path, obj["id"])
    else:
        options = u.GeometryScriptCreateNewStaticMeshAssetOptions()
        if obj["shape"]["kind"] == "mesh":
            options.enable_recompute_normals = False
            options.enable_recompute_tangents = True
        options.enable_collision = True
        options.collision_mode = u.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE
        asset, outcome = u.GeometryScript_NewAssetUtils.create_new_static_mesh_asset_from_mesh(
            root.get_dynamic_mesh(), path, options)
        if not asset or outcome != u.GeometryScriptOutcomePins.SUCCESS:
            raise BlockoutError("GEOMETRY_FAILED", "Could not bake " + path, obj["id"])
        if material:
            asset.set_material(0, material)
        asset.set_editor_property("generate_mesh_distance_field", True)
        lib.set_metadata_tag(asset, TAG, path)
        if not lib.save_loaded_asset(asset, False):
            raise BlockoutError("SAVE_FAILED", path, obj["id"])

    component = render_component(actor)
    if component is None:
        subsystem = u.get_engine_subsystem(u.SubobjectDataSubsystem)
        handle = subsystem.k2_gather_subobject_data_for_instance(actor)[0]
        handle, reason = subsystem.add_new_subobject(u.AddNewSubobjectParams(
            parent_handle=handle, new_class=u.StaticMeshComponent))
        data = u.SubobjectDataBlueprintFunctionLibrary
        component = data.get_object(data.get_data(handle))
        if component is None:
            raise BlockoutError("GEOMETRY_FAILED", str(reason), obj["id"])
        component.set_editor_property("component_tags", [TAG])
    component.modify()
    component.set_mobility(root.get_editor_property("mobility"))
    component.set_relative_transform(u.Transform(), False, True)
    component.set_static_mesh(asset)
    component.set_collision_profile_name("BlockAll")
    component.set_cast_shadow(True)
    component.set_editor_property("affect_distance_field_lighting", True)
    component.set_editor_property("affect_dynamic_indirect_lighting", True)
    # Keep the original Actor, pivot, attachments and editable mesh; publish one physical surface.
    root.set_visibility(False, False)
    root.set_collision_profile_name("NoCollision")
    root.set_cast_shadow(False)
    root.set_editor_property("can_ever_affect_navigation", False)
    return component


def _render_faces(asset):
    """Canonical oriented faces, independent of vertex splits, UV seams or triangle order."""
    dm = u.DynamicMesh()
    _, ok = u.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
        asset, dm, u.GeometryScriptCopyMeshFromAssetOptions(), u.GeometryScriptMeshReadLOD())
    if ok != u.GeometryScriptOutcomePins.SUCCESS:
        return []
    dm.compact_mesh()
    faces = []
    for tid in range(dm.get_triangle_count()):
        valid, a, b, c = dm.get_triangle_positions(tid)
        if not valid:
            return []
        tri = tuple((p.x, p.y, p.z) for p in (a, b, c))
        faces.append(min(tri, tri[1:] + tri[:1], tri[2:] + tri[:2]))
    return sorted(faces)


def _collision_model(asset):
    return asset.get_editor_property('complex_collision_mesh') or asset


def matches_finish(asset, expected):
    """Keep the original oriented surface. Optional render fittings require an identical collision donor."""
    lib = u.EditorAssetLibrary
    path = lib.get_metadata_tag(asset, 'ALCT.FinishSource.v1')
    if path not in expected or not path.startswith(FOLDER + '/'):
        return False
    if lib.get_metadata_tag(asset, TAG) != asset.get_path_name().split('.')[0]:
        return False
    source = lib.load_asset(path)
    if not source or lib.get_metadata_tag(source, TAG) != path:
        return False
    original = _render_faces(source)
    if not original:
        return False
    donor = _collision_model(asset)
    rendered = _render_faces(asset)
    if donor == asset:
        return original == rendered
    if donor.get_editor_property('complex_collision_mesh') or not lib.get_metadata_tag(asset, 'ALCT.Fabrication'):
        return False
    from collections import Counter
    return original == _render_faces(donor) and not (Counter(original) - Counter(rendered))


def verify(actor, obj, component):
    asset = component.static_mesh
    root = actor.get_dynamic_mesh_component()
    expected = (asset_path(obj), asset_path(obj, legacy=True))
    if not (asset and (asset.get_path_name().split(".")[0] in expected or matches_finish(asset, expected))
            and _collision_model(asset).get_num_triangles(0) == root.get_dynamic_mesh().get_triangle_count()
            and asset.get_editor_property("generate_mesh_distance_field")
            and component.affect_distance_field_lighting and component.affect_dynamic_indirect_lighting
            and component.cast_shadow and component.visible and component.render_in_main_pass
            and not root.visible and not root.is_query_collision_enabled()
            and component.is_query_collision_enabled()
            and component.get_collision_response_to_channel(u.CollisionChannel.ECC_PAWN)
                == u.CollisionResponseType.ECR_BLOCK
            and asset.get_editor_property("body_setup").get_editor_property("collision_trace_flag")
                == u.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE):
        raise BlockoutError("SOLID_MESH_FAILED", obj["label"], obj["id"])
    # Test the cooked simple-query path against the upper envelope of the authored triangles.
    # A closed but inward-facing slab can otherwise report its bottom as the walkable surface.
    key = asset.get_path_name()
    if key not in _support_points:
        _support_points[key] = support_point(root.get_dynamic_mesh())
    x, y, top, ceiling = _support_points[key]
    transform = actor.get_actor_transform()
    def world(z):
        return u.MathLibrary.transform_location(transform, u.Vector(x, y, z))
    hit = component.line_trace_component(world(ceiling + 8), world(top - 1), False, False)
    if not hit or (hit[0] - world(top)).length() > 0.15:
        raise BlockoutError("COLLISION_FAILED", "Collision misses the authored upper surface: " + obj["label"], obj["id"])


def support_point(mesh):
    query = u.GeometryScript_MeshQueries
    lists = u.GeometryScript_List
    positions = next(x for x in query.get_all_vertex_positions(mesh, False)
                     if isinstance(x, u.GeometryScriptVectorList))
    triangles = next(x for x in query.get_all_triangle_indices(mesh, False)
                     if isinstance(x, u.GeometryScriptTriangleList))
    points = [v.to_tuple() for v in lists.convert_vector_list_to_array(positions)]
    faces = [tuple(points[i] for i in t.to_tuple()) for t in lists.convert_triangle_list_to_array(triangles)]

    def area(a, b, c):
        return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])

    sample = max(faces, key=lambda face: abs(area(*face)))
    x, y = (sum(p[axis] for p in sample)/3 for axis in (0, 1))
    heights = []
    for a, b, c in faces:
        denominator = area(a, b, c)
        if denominator:
            wa = area((x,y), b, c)/denominator
            wb = area(a, (x,y), c)/denominator
            wc = 1 - wa - wb
            if min(wa, wb, wc) >= -1e-9:
                heights.append(wa*a[2] + wb*b[2] + wc*c[2])
    return x, y, max(heights), max(v[2] for v in points)
