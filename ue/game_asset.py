"""Game-asset jobs. Only publish native UE assets, never actors or editor maps."""

import math
from pathlib import Path
import tempfile

import unreal as u

from alct.game_asset import require
from pbr_finish import finish_geometry, finish_uv, verify_tangents, verify_uv
from pbr_material import build_material, verify_material


TAG = "ALCT.GameAsset.v1"
LIB = u.EditorAssetLibrary
# Editor commandlets may load StaticMeshEditor after subsystem discovery.
# These utility methods are stateless and operate on the supplied mesh.
SM = u.get_editor_subsystem(u.StaticMeshEditorSubsystem) or u.get_default_object(u.StaticMeshEditorSubsystem)


def set_props(obj, **values):
    for key, value in values.items():
        obj.set_editor_property(key, value)
    return obj


def segments(radius, error):
    # Sagitta of the inscribed polygon. Multiples of four retain axial extrema.
    angle = math.acos(max(0, 1 - error / radius))
    return max(12, 4 * math.ceil(math.pi / (4 * angle)))


def part_mesh(shape, finish, populate_mesh):
    mesh = u.DynamicMesh()
    error = finish.get("chord_error_cm", .05)
    options = u.GeometryScriptPrimitiveOptions()
    center = u.GeometryScriptPrimitiveOriginMode.CENTER
    if shape["kind"] == "sphere":
        r = shape["radius_cm"]
        n = segments(r, error)
        mesh.append_sphere_lat_long(options, u.Transform(), r, n // 2 + 1, n, center)
    elif shape["kind"] == "torus":
        major, minor = shape["major_radius_cm"], shape["minor_radius_cm"]
        mesh.append_torus(options, u.Transform(), u.GeometryScriptRevolveOptions(), major, minor, segments(major + minor, error),
                          segments(minor, error), center)
    else:
        populate_mesh(mesh, shape)
    return mesh


def source_parts(job, populate_mesh, rotation, *, raw=False):
    """Evaluate the same shapes and parent-local transforms for either publisher."""
    objects = {row["id"]: row for row in job["objects"]}
    for obj in objects.values():
        shape, label = obj["shape"], obj["label"]
        if shape["kind"] == "anchor":
            continue
        u.log(f"ALCT asset: creating {label} ({shape['kind']})")
        mesh = part_mesh(shape, job["finish"], populate_mesh)
        settings = dict(job["finish"])
        if "normal_angle_deg" in shape:
            settings["normal_angle_deg"] = shape["normal_angle_deg"]
        if raw:
            info = {"normal_angle_deg": settings.get("normal_angle_deg", 60)}
        else:
            u.log(f"ALCT asset: finishing {label}")
            info = finish_geometry(mesh, settings)
        parent = obj
        while parent:
            mesh.transform_mesh(u.Transform(location=parent["location_cm"], rotation=rotation(parent)))
            parent = objects.get(parent.get("parent_id"))
        yield label, mesh, info


def assemble(job, populate_mesh, rotation):
    if job.get("hero_mesh"):
        from hero_mesh import assemble_hero

        return assemble_hero(job)
    materials = list(sorted(job["materials"]))
    result, parts = u.DynamicMesh(), {}
    result.enable_material_i_ds()
    for label, mesh, info in source_parts(job, populate_mesh, rotation):
        parts[label] = info
        mesh.clear_material_i_ds(materials.index(job["slots"][label]))
        result.append_mesh(mesh, u.Transform())
    result.translate_mesh(u.Vector(*(-v for v in job["pivot_cm"])))
    require(result.get_is_closed_mesh() and result.get_triangle_count() == sum(p["triangles"] for p in parts.values()),
            "Combined mesh lost triangles or closed boundaries.", "GEOMETRY_FAILED")
    u.log("ALCT asset: generating UVs and tangent frames")
    uv = finish_uv(result, job["finish"])
    return result, dict(parts=parts, vertices=result.get_vertex_count(), triangles=result.get_triangle_count(), **uv)


def collision_mode(job):
    return (u.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE if job["collision"] == "complex"
            else u.CollisionTraceFlag.CTF_USE_SIMPLE_AND_COMPLEX)


def set_collision(sm, mesh, job):
    if job["collision"] == "convex":
        opts = set_props(u.GeometryScriptCollisionFromMeshOptions(),
                         method=u.GeometryScriptCollisionGenerationMethod.CONVEX_HULLS,
                         auto_detect_boxes=False, auto_detect_spheres=False, auto_detect_capsules=False,
                         convex_hull_target_face_count=64, max_shape_count=32)
        u.GeometryScript_Collision.set_static_mesh_collision_from_mesh(mesh, sm, opts)
    elif job["collision"] == "box":
        box = mesh.get_mesh_bounding_box()
        size = box.max - box.min
        elem = set_props(u.KBoxElem(), center=(box.max + box.min) * .5, x=size.x, y=size.y, z=size.z)
        agg = set_props(u.KAggregateGeom(), box_elems=[elem])
        sm.get_editor_property("body_setup").set_editor_property("agg_geom", agg)
    sm.get_editor_property("body_setup").set_editor_property("collision_trace_flag", collision_mode(job))


def build(job, populate_mesh, rotation):
    folder, name = job["folder"], job["name"]
    mesh, info = assemble(job, populate_mesh, rotation)
    slots = []
    atlas = {} if "hero" in job else None
    for key, spec in sorted(job["materials"].items()):
        material = build_material(folder, name + "_" + key, spec, atlas=atlas)
        slots.append(u.StaticMaterial(material_interface=material, material_slot_name=key))
    options = set_props(u.GeometryScriptCreateNewStaticMeshAssetOptions(), enable_recompute_normals=False,
                        enable_recompute_tangents=True, enable_collision=True, collision_mode=collision_mode(job),
                        enable_nanite=job["nanite"],
                        nanite_settings=set_props(u.MeshNaniteSettings(), enabled=job["nanite"],
                                                  explicit_tangents=job["nanite"]))
    sm, outcome = u.GeometryScript_NewAssetUtils.create_new_static_mesh_asset_from_mesh(
        mesh, folder + "/SM_" + name, options)
    require(sm and outcome == u.GeometryScriptOutcomePins.SUCCESS, "Failed to create Static Mesh.", "ASSET_BUILD")
    set_props(sm, static_materials=slots, light_map_coordinate_index=1,
              light_map_resolution=job["finish"].get("lightmap_resolution", 128))
    lod = SM.get_lod_build_settings(sm, 0)
    set_props(lod, generate_lightmap_u_vs=False, use_full_precision_u_vs=True, use_high_precision_tangent_basis=True,
              recompute_normals=False, recompute_tangents=True, use_mikk_t_space=True)
    SM.set_lod_build_settings(sm, 0, lod)
    set_collision(sm, mesh, job)
    LIB.set_metadata_tag(sm, TAG, job["signature"])
    LIB.set_metadata_tag(sm, TAG + ".Triangles", str(info["triangles"]))
    if "hero_corners" in info:
        LIB.set_metadata_tag(sm, TAG + ".HeroCorners", info["hero_corners"])
    require(LIB.save_loaded_asset(sm, False), "Could not save the mesh.", "ASSET_BUILD")
    return info


def export_source(sm):
    # Export the authored LOD, including both UV channels, even on Nanite meshes.
    root = Path(u.Paths.convert_relative_path_to_full(u.Paths.project_saved_dir())) / "ALCT" / "exports"
    root.mkdir(exist_ok=True, parents=True)
    path = Path(tempfile.mkdtemp(dir=root)) / (sm.get_name() + ".fbx")
    task = u.AssetExportTask()
    task.object, task.filename = sm, str(path)
    task.automated, task.prompt = True, False
    task.exporter = u.StaticMeshExporterFBX()
    task.options = set_props(u.FbxExportOption(), ascii=False, collision=False, level_of_detail=False,
                             export_source_mesh=True)
    require(u.Exporter.run_asset_export_task(task) and path.is_file(), "FBX export failed.", "ASSET_EXPORT")
    with path.open("rb") as stream:
        require(stream.read(18) == b"Kaydara FBX Binary", "Invalid FBX output.", "ASSET_EXPORT")
    return str(path)


def verify(job):
    folder, name = job["folder"], job["name"]
    path = folder + "/SM_" + name
    sm = LIB.load_asset(path)
    require(isinstance(sm, u.StaticMesh) and LIB.get_metadata_tag(sm, TAG) == job["signature"],
            f"Missing or different asset at {path}.", "ASSET_CONFLICT")
    lod = SM.get_lod_build_settings(sm, 0)
    require(not lod.recompute_normals and lod.recompute_tangents and lod.use_mikk_t_space
            and not lod.generate_lightmap_u_vs and lod.use_full_precision_u_vs and lod.use_high_precision_tangent_basis,
            "Normal, tangent or UV build settings changed.", "ASSET_VERIFY")
    require(sm.get_num_tex_coords(0) >= 2 and sm.get_editor_property("light_map_coordinate_index") == 1
            and sm.get_editor_property("light_map_resolution") == job["finish"].get("lightmap_resolution", 128),
            "Lightmap UVs or resolution missing.", "ASSET_VERIFY")
    nanite = SM.get_nanite_settings(sm)
    require(nanite.enabled == job["nanite"] and (not job["nanite"] or nanite.explicit_tangents),
            "Nanite or explicit tangent setting changed.", "ASSET_VERIFY")
    body = sm.get_editor_property("body_setup")
    require(body and body.get_editor_property("collision_trace_flag") == collision_mode(job),
            "Collision mode changed.", "ASSET_VERIFY")
    count = SM.get_simple_collision_count(sm) + SM.get_convex_collision_count(sm)
    if job["collision"] == "convex":
        require(SM.get_convex_collision_count(sm) > 0, "Convex collision missing.", "ASSET_VERIFY")
    elif job["collision"] == "box":
        require(len(body.get_editor_property("agg_geom").get_editor_property("box_elems")) == 1,
                "Box collision missing.", "ASSET_VERIFY")
    materials = {}
    require(len(sm.static_materials) == len(job["materials"]) == sm.get_num_sections(0),
            "Incorrect material slot or section count.", "ASSET_VERIFY")
    for index, (key, spec) in enumerate(sorted(job["materials"].items())):
        require(sm.get_material_index(key) == index, f"Missing slot {key}.", "ASSET_VERIFY")
        materials[key] = verify_material(sm.get_material(index), folder, name + "_" + key, spec)
    mesh = u.DynamicMesh()
    _, outcome = u.GeometryScript_AssetUtils.copy_mesh_from_static_mesh(
        sm, mesh, u.GeometryScriptCopyMeshFromAssetOptions(), u.GeometryScriptMeshReadLOD())
    require(outcome == u.GeometryScriptOutcomePins.SUCCESS, "Could not read the LOD source.", "ASSET_VERIFY")
    mesh.compact_mesh()
    triangles = mesh.get_triangle_count()
    require(triangles > 0 and str(triangles) == LIB.get_metadata_tag(sm, TAG + ".Triangles")
            and mesh.get_is_closed_mesh() and mesh.get_mesh_has_tangents()[1],
            "Source triangles, topology or tangents changed.", "ASSET_VERIFY")
    require(sm.get_num_triangles(0) > 0 and (job["nanite"] or sm.get_num_triangles(0) == triangles),
            "LOD 0 lost triangles during build.", "ASSET_VERIFY")
    verify_tangents(mesh)
    expected = LIB.get_metadata_tag(sm, TAG + ".HeroCorners")
    if expected or job.get("hero_mesh"):
        from hero_mesh import corner_digest

        require(expected and corner_digest(mesh) == expected,
                "Hero geometry, UVs, corner normals or material assignments changed on reload.", "ASSET_VERIFY")
    box = sm.get_bounding_box()
    export = {"fbx": export_source(sm)} if job.get("export_fbx") else {}
    if expected:
        export["hero_corners"] = expected
    return dict(**export, mesh=path, vertices=mesh.get_vertex_count(), triangles=triangles, lod0_triangles=sm.get_num_triangles(0),
                bounds_cm=[[p.x, p.y, p.z] for p in (box.min, box.max)], materials=materials,
                uv0=verify_uv(mesh, 0, bool(expected) or job["finish"].get("uv_mode") == "unwrap"),
                uv1=verify_uv(mesh, 1, True),
                lightmap_resolution=sm.get_editor_property("light_map_resolution"), tangents="MikkTSpace",
                collision=job["collision"], simple_shapes=count, nanite=job["nanite"])
