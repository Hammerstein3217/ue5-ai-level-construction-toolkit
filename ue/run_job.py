"""Fixed job dispatcher for UnrealEditor-Cmd's PythonScript commandlet."""

import os
from pathlib import Path
import sys
import traceback

import unreal as u

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from alct.blockout import (GEOMETRY_MAP, BlockoutError, change_summary, digest, map_path,
                          object_batches, object_write_batches, validate_plan)
from alct.editor import Editor, file_hash, read_path, terrain_transition, write_json
from alct.mesh_data import ue_faces
from blockout_color import checked_color, ensure_colors, material_path
from profile_geometry import build_profile, check_profile_collision, profile_bounds
import solid_mesh


GAME_MODE = "/Game/AdvancedLocomotionV4/Blueprints/GameModes/ALS_GameMode_SP"
PAWN = "/Game/AdvancedLocomotionV4/Blueprints/CharacterLogic/ALS_AnimMan_CharacterBP.ALS_AnimMan_CharacterBP_C"
OWNER = "alct:owner:"
OBJECT = "alct:object:"
BASE = "alct:base:"
PLAN = "alct:plan:"
TAG_START = BASE + "start"
WORKSPACE_SETUP = "alct_workspace"


def require(condition, code, message, ident=None):
    if not condition:
        raise BlockoutError(code, message, ident)


def actor_subsystem():
    return u.get_editor_subsystem(u.EditorActorSubsystem)


def as_list(vector):
    return [vector.x, vector.y, vector.z]


def tags(actor):
    return [str(tag) for tag in actor.tags]


def rotation(obj):
    return u.Rotator(pitch=obj.get("pitch_deg", 0), yaw=obj.get("yaw_deg", 0), roll=obj.get("roll_deg", 0))


def world_partition(world):
    try:
        return "partitioned" if world.get_world_settings().get_editor_property("world_partition") else "unpartitioned"
    except Exception:
        return "unknown"


def discover(world, plan_id):
    objects, system, external = {}, {}, []
    for actor in actor_subsystem().get_all_level_actors():
        if actor == world.get_world_settings():
            continue
        present = tags(actor)
        if OWNER + plan_id not in present:
            external.append(actor)
            continue
        ids = [tag for tag in present if tag.startswith((OBJECT, BASE))]
        require(len(ids) == 1, "OWNERSHIP_CONFLICT", f"Ambiguous ownership for {actor.get_name()}.")
        key = ids[0]
        index = system if key.startswith(BASE) else objects
        key = key if index is system else key[len(OBJECT):]
        require(key not in index, "OWNERSHIP_CONFLICT", f"Multiple actors use tag {key}.")
        index[key] = actor
    return objects, system, external


def spawn(cls, location=None, rot=None):
    actor = actor_subsystem().spawn_actor_from_class(
        cls, location if location is not None else u.Vector(), rot if rot is not None else u.Rotator()
    )
    require(actor is not None, "SPAWN_FAILED", f"Could not spawn {cls.__name__}.")
    return actor


def player_start(plan, terrain):
    if "player_start_cm" in plan:
        return plan["player_start_cm"]
    if terrain is None:
        return [0, 0, 100]
    if terrain["camps"]:
        x, y, z = terrain["camps"][min(terrain["camps"])]
    else:
        from alct.terrain import HEIGHT_ZERO

        qw, qh = terrain["quads"]
        ox, oy, oz = terrain["origin_cm"]
        gx, gy = qw // 2, qh // 2
        x, y = ox + gx * terrain["cell_cm"], oy + gy * terrain["cell_cm"]
        z = terrain["heights"][gy * (qw + 1) + gx] - HEIGHT_ZERO + oz
    return [x, y, z + 125]


def init_world(world, plan, terrain):
    if plan["plan_id"] != WORKSPACE_SETUP or u.EditorAssetLibrary.does_asset_exist(GAME_MODE):
        mode = u.EditorAssetLibrary.load_blueprint_class(GAME_MODE)
        require(mode is not None, "PROJECT_INCOMPATIBLE", f"Missing AGLS GameMode {GAME_MODE}.")
        world.get_world_settings().set_editor_property("default_game_mode", mode)
        require(default_pawn(world) == PAWN, "PROJECT_INCOMPATIBLE", "Unexpected AGLS default pawn.")
    for kind, cls, position, rot in (
        ("start", u.PlayerStart, u.Vector(*player_start(plan, terrain)), None),
        ("sun", u.DirectionalLight, None, u.Rotator(pitch=-45, yaw=-30)),
        ("sky", u.SkyLight, None, None),
        ("atmosphere", u.SkyAtmosphere, None, None),
    ):
        actor = spawn(cls, position, rot)
        actor.set_actor_label("ALCT " + kind.title())
        actor.set_folder_path("ALCT/Setup")
        actor.tags = [OWNER + plan["plan_id"], BASE + kind]


def default_pawn(world):
    mode = world.get_world_settings().get_editor_property("default_game_mode")
    pawn = u.get_default_object(mode).get_editor_property("default_pawn_class") if mode else None
    return pawn.get_path_name() if pawn else None


def verify_spawn_space(world, start):
    from terrain_backend import world_trace

    mode = world.get_world_settings().get_editor_property("default_game_mode")
    pawn = u.get_default_object(mode).get_editor_property("default_pawn_class")
    capsule = u.get_default_object(pawn).get_editor_property("capsule_component")
    radius = capsule.get_unscaled_capsule_radius()
    half_height = capsule.get_unscaled_capsule_half_height()
    pos = start.get_actor_location()
    feet = pos.z - half_height
    low, high = feet - 100, feet

    def sees_ground(height):
        return world_trace(world, pos.x, pos.y, pos.z, height, [start]) is not None

    require(sees_ground(low), "PLAYER_MISMATCH", "No collision beneath the landscape PlayerStart.")
    require(not sees_ground(high), "PLAYER_MISMATCH", "Landscape overlaps the PlayerStart capsule.")
    hit = u.SystemLibrary.capsule_trace_single(
        world, pos, u.Vector(pos.x, pos.y, pos.z + 1), radius, half_height,
        u.TraceTypeQuery.ECC_VISIBILITY, True, [start], u.DrawDebugTrace.NONE,
    )
    require(hit is None, "PLAYER_MISMATCH", "A collider intersects the landscape PlayerStart capsule.")
    for _ in range(10):
        middle = (low + high) / 2
        if sees_ground(middle):
            low = middle
        else:
            high = middle
    return round(feet - high, 1)


def mesh_class(obj):
    classes = {"asset": u.StaticMeshActor, "anchor": u.TargetPoint}
    return classes.get(obj["shape"]["kind"], u.DynamicMeshActor)


def mesh_component(actor):
    if isinstance(actor, u.DynamicMeshActor):
        return solid_mesh.render_component(actor) or actor.get_dynamic_mesh_component()
    return actor.get_component_by_class(u.MeshComponent)


def preflight_assets(plan):
    result = {}
    for obj in plan["objects"]:
        references = []
        if obj["shape"]["kind"] == "asset":
            references.append((obj["shape"]["path"], u.StaticMesh, "Static Mesh"))
        if "material_path" in obj:
            references.append((obj["material_path"], u.MaterialInterface, "material"))
        for path, asset_class, name in references:
            if path not in result:
                result[path] = u.load_asset(path)
            require(isinstance(result[path], asset_class), "INVALID_ASSET", f"Expected a {name} at {path}.", obj["id"])
    result.update(ensure_colors(obj["color_hex"] for obj in plan["objects"] if "color_hex" in obj))
    return result


def populate_mesh(mesh, shape):
    kind = shape["kind"]
    options = u.GeometryScriptPrimitiveOptions()
    origin = u.GeometryScriptPrimitiveOriginMode.CENTER
    transform = u.Transform()
    primitive = u.GeometryScript_Primitives
    if kind == "box":
        primitive.append_box(mesh, options, transform, *shape["size_cm"], origin=origin)
    elif kind == "stairs":
        depth, width, height = shape["size_cm"]
        steps = shape["steps"]
        primitive.append_linear_stairs(mesh, options, transform, width, height / steps, depth / steps, steps)
        mesh.translate_mesh(u.Vector(-depth / 2, 0, 0))
    elif kind == "sphere":
        # UE counts both poles in steps_phi. An odd count includes the equator.
        primitive.append_sphere_lat_long(mesh, options, transform, shape["radius_cm"], 17, 32, origin)
    elif kind == "torus":
        primitive.append_torus(
            mesh, options, transform, u.GeometryScriptRevolveOptions(),
            shape["major_radius_cm"], shape["minor_radius_cm"], 32, 16, origin,
        )
    elif kind in {"extrusion", "profile_loft"}:
        build_profile(mesh, shape)
    elif kind == "mesh":
        buffers = u.GeometryScriptSimpleMeshBuffers()
        vertices = shape["vertices_cm"]
        buffers.set_editor_property("vertices", [u.Vector(*v) for v in vertices])
        try:
            triangles = ue_faces(vertices, shape["triangles"])
        except ValueError as exc:
            raise BlockoutError("GEOMETRY_FAILED", str(exc)) from exc
        buffers.set_editor_property("triangles", [u.IntVector(*f) for f in triangles])
        mesh.append_buffers_to_mesh(buffers)
        solid_mesh.preview_surface(mesh, shape)


def update_transform(actor, obj):
    actor.set_actor_location_and_rotation(u.Vector(*obj["location_cm"]), rotation(obj), False, True)
    actor.set_actor_label(obj["label"])


def apply_attachment(actor, obj, actors):
    current = actor.get_attach_parent_actor()
    parent = actors.get(obj.get("parent_id"))
    if parent is None:
        if current:
            rule = u.DetachmentRule.KEEP_WORLD
            actor.detach_from_actor(rule, rule, rule)
            update_transform(actor, obj)
        return
    if current != parent:
        rule = u.AttachmentRule.KEEP_WORLD
        require(actor.attach_to_actor(parent, "", rule, rule, rule, False),
                "ATTACHMENT_FAILED", obj["label"], obj["id"])
    root = actor.get_editor_property("root_component")
    root.set_relative_location_and_rotation(u.Vector(*obj["location_cm"]), rotation(obj), False, True)


def build_actor(actor, obj, assets, plan_id):
    if actor is None:
        actor = spawn(mesh_class(obj), u.Vector(*obj["location_cm"]), rotation(obj))
    update_transform(actor, obj)
    actor.set_folder_path("ALCT/Blockout")
    actor.tags = [OWNER + plan_id, OBJECT + obj["id"]]
    shape = obj["shape"]
    if shape["kind"] == "anchor":
        actor.get_editor_property("root_component").set_mobility(u.ComponentMobility.STATIC)
        return actor
    path = material_path(obj)
    if shape["kind"] == "asset":
        component = actor.static_mesh_component
        component.set_static_mesh(assets[shape["path"]])
        if path:
            component.set_material(0, assets[path])
        component.set_collision_profile_name("BlockAll")
        return actor
    component = actor.get_dynamic_mesh_component()
    component.set_deferred_collision_updates_enabled(True, False)
    mesh = component.get_dynamic_mesh()
    mesh.reset()
    populate_mesh(mesh, shape)
    if path:
        component.set_material(0, assets[path])
    require(mesh.get_triangle_count() > 0 and mesh.get_is_closed_mesh(), "GEOMETRY_FAILED", obj["label"], obj["id"])
    solid_mesh.bake(actor, obj, assets.get(path))
    component.set_deferred_collision_updates_enabled(False, False)
    return actor


def matches(first, second, tolerance=0.1):
    return all(abs(a - b) <= tolerance for a, b in zip(first, second))


def same_rotation(first, second):
    for direction in (u.MathLibrary.get_forward_vector, u.MathLibrary.get_up_vector):
        if not matches(as_list(direction(first)), as_list(direction(second)), 0.001):
            return False
    return True


def bounds(actor):
    center, extent = actor.get_actor_bounds(False)
    return {"center_cm": as_list(center), "half_extent_cm": as_list(extent)}


def mesh_bounds(shape):
    kind = shape["kind"]
    if kind in {"box", "stairs"}:
        x, y, z = [v / 2 for v in shape["size_cm"]]
        return [-x, -y, 0 if kind == "stairs" else -z], [x, y, z * 2 if kind == "stairs" else z]
    if kind in {"sphere", "torus"}:
        z = shape["radius_cm"] if kind == "sphere" else shape["minor_radius_cm"]
        xy = z if kind == "sphere" else shape["major_radius_cm"] + z
        return [-xy, -xy, -z], [xy, xy, z]
    if kind == "mesh":
        axes = list(zip(*shape["vertices_cm"]))
        return [min(axis) for axis in axes], [max(axis) for axis in axes]
    points, height = profile_bounds(shape)
    xs, ys = zip(*points)
    return [min(xs), min(ys), 0], [max(xs), max(ys), height]


def check_dynamic(actor, obj, native_required=False):
    component = actor.get_dynamic_mesh_component()
    mesh = component.get_dynamic_mesh()
    ident = obj["id"]
    require(mesh.get_is_closed_mesh() and mesh.get_triangle_count() > 0, "GEOMETRY_FAILED", obj["label"], ident)
    expected_min, expected_max = mesh_bounds(obj["shape"])
    actual = mesh.get_mesh_bounding_box()
    require(
        matches(as_list(actual.min), expected_min) and matches(as_list(actual.max), expected_max),
        "GEOMETRY_BOUNDS", f'{obj["label"]}: actual {actual}, expected {expected_min} through {expected_max}.', ident,
    )
    native = solid_mesh.render_component(actor)
    if native:
        solid_mesh.verify(actor, obj, native)
        component = native
    else:
        require(not native_required and component.is_query_collision_enabled()
                and component.get_editor_property("collision_type") == u.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE,
                "COLLISION_FAILED", obj["label"], ident)
    tri = mesh.get_triangle_count()
    if obj["shape"]["kind"] == "torus":
        transform = actor.get_actor_transform()
        height = obj["shape"]["minor_radius_cm"] + 25
        ring_x = obj["shape"]["major_radius_cm"]

        def trace(x):
            start = u.MathLibrary.transform_location(transform, u.Vector(x, 0, height))
            end = u.MathLibrary.transform_location(transform, u.Vector(x, 0, -height))
            return component.line_trace_component(start, end, True, False)

        require(trace(ring_x) and not trace(0), "COLLISION_FAILED", "Torus ring or central opening failed trace.", ident)
    check_profile_collision(actor, component, obj["shape"], ident)
    return tri


def check_workspace(world, members, custom=False):
    settings = world.get_world_settings()
    prefix = PLAN + "geo_paper_" if custom else PLAN
    marks = {tag for tag in tags(settings) if tag.startswith(prefix)}
    require(marks == {PLAN + owner + ":" + hash_value for owner, hash_value in members.items()},
            "PLAN_MISMATCH", "The shared map membership differs from the verified index.")
    if custom:
        levels = u.EditorLevelUtils.get_levels(world)
        require(world_partition(world) == "unpartitioned" and len(levels) == 1
                and not levels[0].get_editor_property("use_external_actors"),
                "UNSUPPORTED_CAPABILITY", "Paper Layout requires a single level without external actor packages.")
        return
    if u.EditorAssetLibrary.does_asset_exist(GAME_MODE):
        require(default_pawn(world) == PAWN, "PLAYER_MISMATCH", "The shared map does not use the AGLS default pawn.")
    _, setup, others = discover(world, WORKSPACE_SETUP)
    require(set(setup) == {BASE + kind for kind in ("start", "sun", "sky", "atmosphere")},
            "OWNERSHIP_CONFLICT", "The shared map setup is incomplete.")
    owner_tags = {OWNER + name for name in members}
    for actor in others:
        identities = [tag for tag in tags(actor) if tag.startswith(OWNER)]
        require(len(identities) == 1 and identities[0] in owner_tags,
                "EXTERNAL_EDIT", f"Actor outside the shared ALCT map index: {actor.get_name()}.")


def check_world(world, plan, terrain=None, workspace=False, package=None, recorded_sha256=None):
    settings = world.get_world_settings()
    prefix = PLAN + (plan["plan_id"] + ":" if workspace else "")
    require(prefix + (recorded_sha256 or digest(plan)) in tags(settings),
            "PLAN_MISMATCH", "Map does not record this exact plan.")
    require(world_partition(world) == "unpartitioned", "UNSUPPORTED_CAPABILITY", "World Partition writes are unavailable.")
    geometry = plan.get("backend") == "geometry"
    if not geometry:
        require(default_pawn(world) == PAWN, "PLAYER_MISMATCH", "The map does not use the AGLS default test pawn.")
    actors, system, external = discover(world, plan["plan_id"])
    require(set(actors) == {x["id"] for x in plan["objects"]}, "OWNERSHIP_CONFLICT", "Map actor IDs differ from the plan.")
    require(workspace or not external, "EXTERNAL_EDIT", "The revision contains actors outside the ALCT plan.")
    start = system.get(TAG_START)
    require(geometry or (
        isinstance(start, u.PlayerStart)
        and matches(as_list(start.get_actor_location()), player_start(plan, terrain))),
        "PLAYER_MISMATCH", "Expected AGLS PlayerStart transform.",
    )
    triangles = 0
    torus_traces = 0
    asset_count = 0
    attachment_count = 0
    opening_count = 0
    recessed_count = 0
    loft_count = 0
    colored_count = 0
    native_count = 0
    native_required = solid_mesh.TAG + ":" + plan["plan_id"] in tags(settings)
    # Also wait in mixed-generation levels, before the plan has received its upgrade marker.
    u.SystemLibrary.execute_console_command(world, "Editor.AsyncStaticMeshCompilationFinishAll")
    for obj in plan["objects"]:
        ident = obj["id"]
        actor = actors[ident]
        require(isinstance(actor, mesh_class(obj)), "CLASS_MISMATCH", obj["label"], ident)
        parent = actor.get_attach_parent_actor()
        require(parent == actors.get(obj.get("parent_id")), "ATTACHMENT_FAILED", obj["label"], ident)
        if parent:
            attachment_count += 1
            root = actor.get_editor_property("root_component")
            location = root.get_editor_property("relative_location")
            rot = root.get_editor_property("relative_rotation")
        else:
            location = actor.get_actor_location()
            rot = actor.get_actor_rotation()
        require(
            actor.get_actor_label() == obj["label"]
            and matches(as_list(location), obj["location_cm"], 0.01)
            and same_rotation(rot, rotation(obj))
            and matches(as_list(actor.get_actor_scale3d()), [1, 1, 1], 0.001),
            "TRANSFORM_MISMATCH", obj["label"], ident,
        )
        if isinstance(actor, u.DynamicMeshActor):
            triangles += check_dynamic(actor, obj, native_required)
            native_count += solid_mesh.render_component(actor) is not None
            torus_traces += obj["shape"]["kind"] == "torus"
            opening_count += len(obj["shape"].get("holes_cm", []))
            recessed_count += len(obj["shape"].get("recesses", []))
            loft_count += obj["shape"]["kind"] == "profile_loft"
        elif isinstance(actor, u.StaticMeshActor):
            component = actor.static_mesh_component
            mesh = component.get_editor_property("static_mesh")
            require(
                mesh and mesh.get_path_name().split(".")[0] == obj["shape"]["path"],
                "ASSET_MISMATCH", obj["label"], ident,
            )
            asset_count += 1
        if material_path(obj):
            material = mesh_component(actor).get_material(0)
            matches_material = checked_color(material, obj["color_hex"]) if "color_hex" in obj else (
                material and material.get_path_name().split(".")[0] == obj["material_path"])
            require(matches_material,
                    "MATERIAL_MISMATCH", obj["label"], ident)
            colored_count += "color_hex" in obj
    result = {
        "map": package or (GEOMETRY_MAP if workspace else map_path(plan)),
        "actor_count": len(actors), "asset_instances": asset_count,
        "dynamic_triangles": triangles, "native_solid_instances": native_count, "torus_collision_traces": torus_traces,
        "profile_openings": opening_count, "profile_recesses": recessed_count,
        "profile_lofts": loft_count, "attachments": attachment_count,
        "external_loaded_actors": len(external) if package or not workspace else 0,
        "default_pawn": default_pawn(world),
        "pie": "not_run",
    }
    if colored_count:
        result["colored_actors"] = colored_count
    if terrain is not None:
        from terrain_backend import verify_terrain

        result["terrain"] = verify_terrain(world, terrain, system)
        result["spawn_floor_clearance_cm"] = verify_spawn_space(world, start)
    if geometry:
        from heightfield import TAG_HEIGHTFIELD, verify_heightfield

        verified = verify_heightfield(plan.get("heightfield"), system.get(TAG_HEIGHTFIELD))
        if verified is not None:
            result["heightfield"] = verified
    return result


def load_level(editor, package, *, inspect_only=False):
    path = editor.saved_level_file(package) if inspect_only else editor.level_file(package)
    require(path.is_file(), "MAP_NOT_FOUND", package)
    world = u.EditorLoadingAndSavingUtils.load_map(str(path))
    require(world and world.get_path_name().split(".")[0].lower() == package.lower(), "LOAD_FAILED", package)
    return world


def protected_actors(world, plan_id):
    _, _, external = discover(world, plan_id)
    return {
        actor.get_name(): (actor.get_class().get_name(), actor.get_actor_label(), str(actor.get_actor_transform()),
                           tuple(tags(actor)), actor.get_attach_parent_actor().get_name()
                           if actor.get_attach_parent_actor() else None)
        for actor in external
    }


def inspect_paper_changes(editor, job):
    source = editor.level_file(job["map"])
    require(source.is_file() and file_hash(source) == job["base_sha256"], "STALE_STATE", str(source))
    plan = validate_plan(job["plan"])
    world = load_level(editor, job["map"])
    check_workspace(world, job["workspace"], True)
    owner = OWNER + plan["plan_id"]
    expected = {obj["id"]: obj for obj in plan["objects"]}
    candidates = {}
    duplicates = []
    external = 0
    for actor in actor_subsystem().get_all_level_actors():
        if actor == world.get_world_settings():
            continue
        present = tags(actor)
        if owner not in present:
            external += 1
            continue
        keys = [tag[len(OBJECT):] for tag in present if tag.startswith(OBJECT)]
        if not keys and any(tag.startswith(BASE) for tag in present):
            continue
        require(len(keys) == 1 and keys[0] in expected, "MANUAL_EDIT_CONFLICT",
                f"Unrecognized ALCT ownership tags on {actor.get_actor_label()}.")
        candidates.setdefault(keys[0], []).append(actor)
    selected = {}
    for ident, actors in candidates.items():
        if len(actors) > 1:
            originals = [actor for actor in actors if actor.get_actor_label() == expected[ident]["label"]]
            require(len(originals) == 1, "MANUAL_EDIT_CONFLICT",
                    f"Choose a unique original among copies of {expected[ident]['label']}.", ident)
            actor = originals[0]
            duplicates.extend({"name": copy.get_name(), "id": ident} for copy in actors if copy != actor)
        else:
            actor = actors[0]
        selected[ident] = actor
    by_actor = {actor.get_name(): ident for ident, actor in selected.items()}
    overrides = {}
    for ident, obj in expected.items():
        actor = selected.get(ident)
        if actor is None:
            overrides[ident] = None
            continue
        require(isinstance(actor, mesh_class(obj)) and actor.get_actor_label() == obj["label"]
                and matches(as_list(actor.get_actor_scale3d()), [1, 1, 1], .001),
                "MANUAL_EDIT_CONFLICT", f"Unsupported class, rename or scaling on {obj['label']}.", ident)
        parent = actor.get_attach_parent_actor()
        parent_id = by_actor.get(parent.get_name()) if parent else None
        require(not parent or parent_id is not None, "MANUAL_EDIT_CONFLICT",
                f"Preserving this attachment requires an ALCT parent: {obj['label']}.", ident)
        if parent:
            root = actor.get_editor_property("root_component")
            loc = root.get_editor_property("relative_location")
            rot = root.get_editor_property("relative_rotation")
        else:
            loc, rot = actor.get_actor_location(), actor.get_actor_rotation()
        if (parent_id != obj.get("parent_id") or not matches(as_list(loc), obj["location_cm"], .005)
                or not same_rotation(rot, rotation(obj))):
            overrides[ident] = {"location_cm": [round(value, 5) for value in as_list(loc)],
                                "yaw_deg": rot.yaw, "pitch_deg": rot.pitch, "roll_deg": rot.roll,
                                "parent_uuid": parent_id}
    report = {"overrides": overrides, "duplicates": sorted(duplicates, key=lambda row: row["name"]),
              "external_actors": external}
    if "terrain_proposed" in job:
        report["terrain_edits"] = inspect_heightfield_changes(world, plan, job["terrain_proposed"])
    require(file_hash(source) == job["base_sha256"], "STALE_STATE", str(source))
    return report


def inspect_heightfield_changes(world, plan, proposed):
    from alct.heightfield import changed_region, manual_fingerprint
    from heightfield import TAG_HEIGHTFIELD, inspect_layered, layer_report

    _, support, _ = discover(world, plan["plan_id"])
    old = plan["heightfield"]
    report={**layer_report(inspect_layered(old, proposed, support.get(TAG_HEIGHTFIELD))), **changed_region(old, proposed)}
    expected=manual_fingerprint(proposed)
    if expected and expected!=report["manual_sha1"]:
        report["stale_manual_snapshot"]=True
    return report


def preserve_ue_copies(world, owner, duplicates):
    by_name = {actor.get_name(): actor for actor in actor_subsystem().get_all_level_actors()}
    for row in duplicates:
        actor = by_name.get(row["name"])
        key = OBJECT + row["id"]
        require(actor and actor != world.get_world_settings() and owner in tags(actor) and key in tags(actor),
                "STALE_STATE", f"UE copy changed after preview: {row['name']}.")
        actor.tags = [tag for tag in tags(actor) if tag not in (owner, key)]


def apply(editor, job):
    plan = validate_plan(job["plan"])
    geometry = plan.get("backend") == "geometry"
    members = job.get("workspace")
    workspace = members is not None
    previous = job["previous"]
    old_terrain, new_terrain = terrain_transition(previous, plan)
    if new_terrain is not None:
        require(digest(new_terrain) == job.get("terrain_sha256"), "STALE_STATE", "Landscape solve differs from preview.")
    custom_package = job.get("workspace_map")
    require(not custom_package or (workspace and geometry and plan["plan_id"].startswith("geo_paper_")),
            "INVALID_MAP", "Explicit targets are reserved for Paper Layout geometry.")
    package = custom_package or (GEOMETRY_MAP if workspace else map_path(plan))
    target = editor.level_file(package)
    base = job["base_sha256"]
    replacing = job.get("replace_paper", False)
    require(not replacing or (custom_package and base and members and previous is None and not job.get("reconcile")),
            "INVALID_TARGET", "Replacement requires an existing managed Paper Level.")
    expected_target_hash = base if workspace else None
    require((file_hash(target) if target.is_file() else None) == expected_target_hash,
            "STALE_STATE" if workspace else "MAP_EXISTS", package)
    source = None
    assets = preflight_assets(plan)
    if replacing:
        old_world = load_level(editor, package)
        check_workspace(old_world, members, True)
        world = u.EditorLoadingAndSavingUtils.new_blank_map(False)
        require(world is not None, "LOAD_FAILED", "UE could not create a replacement map.")
        members = {}
    elif base:
        source = target if workspace else editor.level_file(map_path(previous))
        require(file_hash(source) == base, "STALE_STATE", str(source))
        # Native Landscape creation and editing require an isolated temporary world.
        heightfield_changed = (previous or {}).get("heightfield") != plan.get("heightfield")
        reconcile = job.get("reconcile")
        if custom_package and not heightfield_changed and not reconcile:
            world = load_level(editor, package)
        else:
            world = u.EditorLoadingAndSavingUtils.new_map_from_template(str(source), False)
            require(world and world.get_path_name().startswith("/Temp/"), "LOAD_FAILED", str(source))
        if workspace:
            check_workspace(world, members, bool(custom_package))
        if custom_package and not previous:
            require(not discover(world, plan["plan_id"])[0], "OWNERSHIP_CONFLICT",
                    "The target already has objects with this layout ID.")
        if previous:
            if reconcile:
                require(custom_package, "MANUAL_EDIT_CONFLICT", "Manual reconciliation needs an existing Paper target.")
                preserve_ue_copies(world, OWNER + plan["plan_id"], reconcile["duplicates"])
            check_world(world, previous, old_terrain, workspace, custom_package,
                        members[plan["plan_id"]] if reconcile else None)
    else:
        world = u.EditorLoadingAndSavingUtils.new_blank_map(False)
        require(world is not None, "LOAD_FAILED", "UE could not create a blank map.")
    require(world_partition(world) == "unpartitioned", "UNSUPPORTED_CAPABILITY", "Expected a non-partitioned test map.")
    protected = protected_actors(world, plan["plan_id"]) if custom_package and base and not replacing else None
    with u.ScopedEditorTransaction("ALCT blockout revision") as transaction:
        try:
            if not previous and not geometry:
                init_world(world, plan, new_terrain)
            if workspace and (not base or replacing):
                init_world(world, {"plan_id": WORKSPACE_SETUP}, None)
            folder = "ALCT/" + plan["plan_id"].removeprefix("geo_")
            delta = change_summary(previous, plan)
            actors, support, _ = discover(world, plan["plan_id"])
            upgraded = []
            for key in ("unchanged", "update"):
                keep = []
                for ident in delta[key]:
                    actor = actors[ident]
                    if isinstance(actor, u.DynamicMeshActor) and solid_mesh.render_component(actor) is None:
                        upgraded.append(ident)
                    else:
                        keep.append(ident)
                delta[key] = keep
            delta["rebuild"].extend(upgraded)
            unchanged = set(delta["unchanged"])
            updated = set(delta["update"])
            rebuilt = set(delta["rebuild"])
            terrain_write = None
            heightfield_write = None
            if old_terrain is not None or new_terrain is not None:
                from terrain_backend import apply_terrain

                terrain_write = apply_terrain(
                    old_terrain, new_terrain, support, OWNER + plan["plan_id"], actor_subsystem(), spawn
                )
            if "heightfield" in plan or (previous and "heightfield" in previous):
                from heightfield import TAG_HEIGHTFIELD, apply_heightfield

                heightfield_write = apply_heightfield(
                    (previous or {}).get("heightfield"), plan.get("heightfield"), support.get(TAG_HEIGHTFIELD),
                    OWNER + plan["plan_id"], actor_subsystem()
                )
                if workspace and "heightfield" in plan:
                    _, updated_support, _ = discover(world, plan["plan_id"])
                    updated_support[TAG_HEIGHTFIELD].set_folder_path(folder)
            spawn_point = player_start(plan, new_terrain)
            if previous and not geometry and player_start(previous, old_terrain) != spawn_point:
                support[TAG_START].set_actor_location(u.Vector(*spawn_point), False, True)
            old_objects = {obj["id"]: obj for obj in previous["objects"]} if previous else {}
            write_batches = []
            for batch in object_write_batches(plan, delta):
                write_batches.append(len(batch))
                for ident, obj in batch:
                    if obj is None:
                        require(actor_subsystem().destroy_actor(actors.pop(ident)), "DELETE_FAILED", ident, ident)
                        continue
                    if ident in updated:
                        actor = actors[ident]
                        update_transform(actor, obj)
                        path = material_path(obj)
                        if path != material_path(old_objects[ident]):
                            if isinstance(actor, u.DynamicMeshActor):
                                actor.get_dynamic_mesh_component().set_material(0, assets.get(path))
                                if obj["shape"]["kind"] == "mesh":
                                    solid_mesh.preview_surface(actor.get_dynamic_mesh_component().get_dynamic_mesh(), obj["shape"])
                                solid_mesh.bake(actor, obj, assets.get(path))
                            else:
                                mesh_component(actor).set_material(0, assets.get(path))
                        continue
                    actor = actors.get(ident)
                    if actor is not None and not isinstance(actor, mesh_class(obj)):
                        require(actor_subsystem().destroy_actor(actor), "DELETE_FAILED", obj["label"], ident)
                        actor = None
                    if actor and not material_path(obj) and material_path(old_objects[ident]):
                        mesh_component(actor).set_material(0, None)
                    actors[ident] = build_actor(actor, obj, assets, plan["plan_id"])
                    if workspace:
                        actors[ident].set_folder_path(folder)
            # A parent can be written in a later batch than its children.
            attachments = [obj for obj in plan["objects"] if obj["id"] not in unchanged or obj.get("parent_id") in rebuilt]
            for batch in object_batches(attachments):
                for obj in batch:
                    apply_attachment(actors[obj["id"]], obj, actors)
            settings = world.get_world_settings()
            marker = PLAN + (plan["plan_id"] + ":" if workspace else "")
            solid_marker = solid_mesh.TAG + ":" + plan["plan_id"]
            settings.tags = [tag for tag in tags(settings) if not tag.startswith(marker) and tag != solid_marker
                             ] + [marker + digest(plan), solid_marker]
            if workspace:
                check_workspace(world, {**members, plan["plan_id"]: digest(plan)}, bool(custom_package))
            if protected is not None:
                require(protected_actors(world, plan["plan_id"]) == protected, "EXTERNAL_EDIT",
                        "A protected actor would change. This layout was not saved.")
            report = check_world(world, plan, new_terrain, workspace, custom_package)
            report["write_batches"] = write_batches
            report["upgraded_legacy_solids"] = len(upgraded)
            if terrain_write is not None:
                report["terrain_write"] = terrain_write
            if heightfield_write is not None:
                report["heightfield_write"] = heightfield_write
        except Exception:
            transaction.cancel()
            raise

    require((file_hash(target) if target.is_file() else None) == expected_target_hash,
            "STALE_STATE" if workspace else "MAP_EXISTS", package)
    if source:
        require(file_hash(source) == base, "STALE_STATE", str(source))
    target.parent.mkdir(parents=True, exist_ok=True)
    require(u.EditorLoadingAndSavingUtils.save_map(world, package), "SAVE_FAILED", package)
    if workspace:
        report["package_sha256"] = file_hash(target)
    return report


def inspect_world(world, job):
    rows = []
    actors = sorted(actor_subsystem().get_all_level_actors(), key=lambda actor: actor.get_path_name())
    counts = {"generated": 0, "protected": 0, "landscapes_loaded": 0}
    box = job["bounds_cm"]
    for actor in actors:
        actor_bounds = bounds(actor)
        if box and any(
            center + extent < lower or center - extent > upper
            for center, extent, lower, upper in zip(
                actor_bounds["center_cm"], actor_bounds["half_extent_cm"], box[:3], box[3:]
            )
        ):
            continue
        names = tags(actor)
        owned = any(tag.startswith(OWNER) for tag in names)
        counts["generated" if owned else "protected"] += 1
        counts["landscapes_loaded"] += isinstance(actor, u.LandscapeProxy)
        rows.append((actor, owned, actor_bounds))
    offset, limit = job["offset"], job["limit"]
    page = []
    for actor, owned, actor_bounds in rows[offset:offset + limit]:
        rot = actor.get_actor_rotation()
        primitives = actor.get_components_by_class(u.PrimitiveComponent)
        item = {
            "name": actor.get_actor_label(),
            "class": actor.get_class().get_name(),
            "path": actor.get_path_name(),
            "protection": "generated_tag" if owned else "protected",
            "bounds": actor_bounds,
            "transform": {
                "location_cm": as_list(actor.get_actor_location()),
                "rotation_deg": {"yaw": rot.yaw, "pitch": rot.pitch, "roll": rot.roll},
                "scale": as_list(actor.get_actor_scale3d()),
            },
            "collision": {
                "actor_enabled": actor.get_actor_enable_collision(),
                "modes": sorted({component.get_collision_enabled().name for component in primitives}),
                "profiles": sorted({str(component.get_collision_profile_name()) for component in primitives}),
            },
        }
        source_id = next((tag[len(OBJECT):] for tag in tags(actor) if tag.startswith(OBJECT)), None)
        if source_id:
            item["object_id"] = source_id
        document = geometry_owner(actor)
        if document:
            item["geometry_document"] = document
        meshes = set()
        for component in actor.get_components_by_class(u.StaticMeshComponent):
            mesh = component.get_editor_property("static_mesh")
            if mesh:
                meshes.add(mesh.get_path_name().split(".")[0])
        if meshes:
            item["static_meshes"] = sorted(meshes)[:4]
            item["static_mesh_count"] = len(meshes)
        parent = actor.get_attach_parent_actor()
        if parent:
            item["attached_to"] = parent.get_actor_label()
        page.append(item)
    partition = world_partition(world)
    return {
        "map": job["map"], "world_partition": partition,
        "world_coverage": "loaded_actors_only", "counts": counts, "actors": page,
        "query_bounds_cm": box,
        "next_offset": offset + limit if offset + limit < len(rows) else None,
    }


def geometry_owner(actor):
    prefix = OWNER + "geo_"
    return next((tag[len(prefix):] for tag in tags(actor) if tag.startswith(prefix)), None)


def prepare_geometry_traces():
    """Resolve LOD data on loaded Geometry assets before querying the shared world.

    The commandlet can see registered components before mesh post-load completes.
    Query each distinct generated mesh once. Other actors still participate in the
    actual visibility trace, including actors from other documents and Landscape.
    """
    ready = set()
    for actor in actor_subsystem().get_all_level_actors():
        if not geometry_owner(actor):
            continue
        for component in actor.get_components_by_class(u.StaticMeshComponent):
            mesh = component.static_mesh
            require(mesh is not None, "GEOMETRY_NOT_READY", f"Missing static mesh on {actor.get_name()}.")
            path = mesh.get_path_name()
            if path in ready:
                continue
            try:
                count = mesh.get_num_triangles(0)
            except Exception as exc:
                raise BlockoutError("GEOMETRY_NOT_READY", f"Cannot read LOD0 on {path}: {exc}") from exc
            require(count and count > 0, "GEOMETRY_NOT_READY", f"Empty LOD0 on {path}.")
            ready.add(path)
    return len(ready)


def trace_geometry(world, ray):
    hit = u.SystemLibrary.line_trace_single(
        world, u.Vector(*ray["start_cm"]), u.Vector(*ray["end_cm"]),
        u.TraceTypeQuery.ECC_VISIBILITY, True, [], u.DrawDebugTrace.NONE,
    )
    if hit is None:
        return None
    result = hit.to_tuple()
    actor = result[9]
    source_id = next((tag[len(OBJECT):] for tag in tags(actor) if tag.startswith(OBJECT)), None) if actor else None
    return {"object_id": source_id, "position_cm": as_list(result[5]), "normal": as_list(result[7]),
            "name": actor.get_actor_label() if actor else None,
            "geometry_document": geometry_owner(actor) if actor else None}


def dispatch(job):
    editor = Editor(job["project"], None)
    require(Path(u.Paths.get_project_file_path()).resolve() == editor.project, "WRONG_PROJECT", str(editor.project))
    action = job["action"]
    if action == "asset_source":
        from game_asset import source_parts
        from hero_mesh import export_source

        return export_source(job, source_parts(job, populate_mesh, rotation, raw=True))
    if action in ("asset_build", "asset_verify"):
        from game_asset import build, verify

        return build(job, populate_mesh, rotation) if action == "asset_build" else verify(job)
    if action == "library_mesh":
        from library_mesh import read_static_mesh
        return read_static_mesh(job["path"])
    if action == "photo_bake":
        from photo_asset import bake_photo_asset

        return bake_photo_asset(job, editor)
    if action == "apply":
        return apply(editor, job)
    if action == "verify":
        plan = validate_plan(job["plan"])
        _, terrain = terrain_transition(None, plan)
        members = job.get("workspace")
        custom_package = job.get("workspace_map")
        world = load_level(editor, custom_package or (GEOMETRY_MAP if members is not None else map_path(plan)))
        if members is not None:
            check_workspace(world, members, bool(custom_package))
        return check_world(world, plan, terrain, members is not None, custom_package)
    if action == "inspect":
        return inspect_world(load_level(editor, job["map"], inspect_only=True), job)
    if action == "read_landscape_heightmap":
        from heightfield import read_heightmap

        path=editor.level_file(job["map"])
        require(path.is_file() and file_hash(path)==job["base_sha256"], "STALE_STATE", str(path))
        world=load_level(editor,job["map"])
        require(world_partition(world)=="unpartitioned", "UNSUPPORTED_CAPABILITY", "Landscape readback requires a non-partitioned level.")
        landscapes=[a for a in actor_subsystem().get_all_level_actors() if isinstance(a,u.LandscapeProxy)]
        require(len(landscapes)==1 and isinstance(landscapes[0],u.Landscape), "TERRAIN_READ_FAILED",
                "Select a level with a single fully loaded native Landscape.")
        report=read_heightmap(landscapes[0])
        require(file_hash(path)==job["base_sha256"], "STALE_STATE", str(path))
        return report
    if action == "inspect_paper_changes":
        return inspect_paper_changes(editor, job)
    if action == "inspect_heightfield_changes":
        path = editor.level_file(job["map"])
        require(path.is_file() and file_hash(path) == job["base_sha256"], "STALE_STATE", str(path))
        world = load_level(editor, job["map"])
        members = job["workspace"]
        check_workspace(world, members, job["map"] != GEOMETRY_MAP)
        plan = validate_plan(job["plan"])
        if job["map"] == GEOMETRY_MAP:
            check_world(world, plan, workspace=True)
            for other in job.get("other_plans", ()):
                check_world(world, validate_plan(other), workspace=True)
        report = inspect_heightfield_changes(world, plan, job["terrain_proposed"])
        require(file_hash(path) == job["base_sha256"], "STALE_STATE", str(path))
        return report
    if action == "paper_metrics":
        pawn_path = job["pawn_path"]
        require(pawn_path.startswith(("/Game/", "/Script/")), "INVALID_ASSET", "Expected a project pawn class.")
        if pawn_path.startswith("/Game/"):
            pawn = u.EditorAssetLibrary.load_blueprint_class(pawn_path.split(".")[0])
        else:
            pawn = u.load_class(None, pawn_path)
        require(pawn is not None, "INVALID_ASSET", pawn_path)
        cdo = u.get_default_object(pawn)
        capsule = cdo.get_editor_property("capsule_component")
        movement = cdo.get_editor_property("character_movement")
        return {
            "source": pawn.get_path_name() + " defaults",
            "capsule_diameter_cm": 2*capsule.get_unscaled_capsule_radius(),
            "capsule_height_cm": 2*capsule.get_unscaled_capsule_half_height(),
            "step_cm": movement.get_editor_property("max_step_height"),
            "slope_deg": movement.get_editor_property("walkable_floor_angle"),
            "speed_cm_s": movement.get_editor_property("max_walk_speed"),
        }
    if action == "geometry_raycast":
        world = load_level(editor, job["map"])
        ready = prepare_geometry_traces()
        return {"source": "ue_visibility_collision", "prepared_meshes": ready,
                "hits": [trace_geometry(world, ray) for ray in job["rays"]]}
    if action == "probe":
        require(hasattr(u, "ALCTEditorProbe"), "NATIVE_MODULE_UNAVAILABLE", "Build the optional ALCTEditor plugin.")
        world = u.EditorLoadingAndSavingUtils.new_blank_map(False)
        require(world is not None, "LOAD_FAILED", "UE could not create a temporary probe world.")
        result = u.ALCTEditorProbe.probe_transient_world()
        return {
            "engine": u.SystemLibrary.get_engine_version(),
            "landscape": result.landscape_status,
            "layer_write_readback": result.layer_write_readback,
            "base_layer_preserved": result.base_layer_preserved,
            "undo_restored_actor": result.undo_restored_actor,
        }
    raise BlockoutError("UNKNOWN_JOB", action)


def main():
    request = Path(os.environ["ALCT_JOB"])
    try:
        response = {"ok": True, "data": dispatch(read_path(request))}
    except BlockoutError as exc:
        u.log_warning(str(exc))
        response = {"ok": False, "error": exc.details}
    except Exception as exc:
        u.log_warning(traceback.format_exc())
        response = {"ok": False, "error": {"code": "EDITOR_EXCEPTION", "message": str(exc)}}
    write_json(request.with_name("response.json"), response)


if __name__ == "__main__":
    main()
