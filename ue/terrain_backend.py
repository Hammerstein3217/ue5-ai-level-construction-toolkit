"""Materialize deterministic terrain plans as stock Landscape and road Actors."""

import math

import unreal as u

from alct.blockout import BlockoutError
from alct.terrain import HEIGHT_ZERO, ROAD_SKIRT_CM, ribbon_offsets, terrain_changes
from heightfield import native, grid_args


TAG_TERRAIN = "alct:base:terrain"
TAG_ROAD = "alct:base:road:"
ROAD_MATERIAL = "/BlockoutToolsPlugin/Materials/M_BlockoutTools_Grid"


def road_buffers(road):
    points = road["points"]
    offsets = ribbon_offsets(points, road["width_cm"], road["id"])
    vertices, uv0, faces = [], [], []
    run_cm = 0.0
    for i, ((x, y, z), (sx, sy)) in enumerate(zip(points, offsets)):
        if i:
            run_cm += math.dist(points[i - 1][:2], (x, y))
        vertices.extend((u.Vector(x + sx, y + sy, z), u.Vector(x, y, z), u.Vector(x - sx, y - sy, z),
                         u.Vector(x - sx, y - sy, z - ROAD_SKIRT_CM), u.Vector(x, y, z - ROAD_SKIRT_CM),
                         u.Vector(x + sx, y + sy, z - ROAD_SKIRT_CM)))
        # A real center edge keeps both adjacent top triangles on the same grade.
        uv0.extend(u.Vector2D(run_cm / 100, lateral * road["width_cm"] / 100) for lateral in (0, 0.5, 1, 1, 0.5, 0))
        if i:
            a, b = 6 * (i - 1), 6 * i
            for j in range(6):
                k = (j + 1) % 6
                faces.extend((u.IntVector(a + j, b + k, a + k), u.IntVector(a + j, b + j, b + k)))
    last = 6 * (len(points) - 1)
    for a, b, c in ((0, 1, 4), (0, 4, 5), (1, 2, 3), (1, 3, 4)):
        faces.extend((u.IntVector(a, b, c), u.IntVector(last + a, last + c, last + b)))
    result = u.GeometryScriptSimpleMeshBuffers()
    result.set_editor_property("vertices", vertices)
    result.set_editor_property("uv0", uv0)
    result.set_editor_property("triangles", faces)
    return result


def build_road(actor, road, owner, spawn, material):
    ident = road["id"]
    if actor is None:
        actor = spawn(u.DynamicMeshActor)
    actor.set_actor_label(ident)
    actor.set_folder_path("ALCT/Roads")
    actor.tags = [owner, TAG_ROAD + ident]
    component = actor.get_dynamic_mesh_component()
    component.set_deferred_collision_updates_enabled(True, False)
    mesh = component.get_dynamic_mesh()
    mesh.reset()
    mesh.append_buffers_to_mesh(road_buffers(road))
    u.GeometryScript_Normals.set_per_face_normals(mesh)
    if not mesh.get_is_closed_mesh():
        raise BlockoutError("GEOMETRY_FAILED", "Road mesh is not closed.", ident)
    if material:
        component.set_material(0, material)
    component.set_collision_profile_name("BlockAll")
    component.enable_complex_as_simple_collision()
    component.set_deferred_collision_updates_enabled(False, True)
    component.update_collision(False)
    if not native().set_road_spline(actor, [u.Vector(*p) for p in road["points"]]):
        raise BlockoutError("ROAD_SPLINE_FAILED", "Could not create the native road spline.", ident)


def apply_terrain(old, solved, support, owner, actors, spawn):
    if solved is None:
        return None
    delta = terrain_changes(old, solved)
    terrain_actor = support.get(TAG_TERRAIN)
    if old is None:
        material = u.load_asset(solved["material"]) if solved["material"] else None
        if solved["material"] and not isinstance(material, u.MaterialInterface):
            raise BlockoutError("INVALID_ASSET", f"Landscape material not found at {solved['material']}.")
        terrain_actor = native().create_terrain(*grid_args(solved, solved["heights"]), material)
        if not terrain_actor:
            raise BlockoutError("LANDSCAPE_FAILED", "Could not create a native ALCT Landscape.")
        terrain_actor.tags = [owner, TAG_TERRAIN]
        terrain_actor.set_actor_label("Landscape | ALCT")
        terrain_actor.set_folder_path("ALCT/Terrain")
        updated = {"changed_samples": delta["samples"], "written_regions": None, "mode": "native_import"}
    else:
        result = native().update_terrain(terrain_actor, *grid_args(solved, solved["heights"]))
        if result.error or result.changed_vertices != delta["changed_samples"]:
            raise BlockoutError("LANDSCAPE_FAILED", result.error or "Native changed sample count differs from preview.")
        updated = {"changed_samples": result.changed_vertices, "written_regions": result.written_regions,
                   "updated_components": result.updated_components,
                   "mode": "edit_layer_regions"}

    road_delta = delta["roads"]
    for ident in road_delta["remove"]:
        if not actors.destroy_actor(support[TAG_ROAD + ident]):
            raise BlockoutError("DELETE_FAILED", "Could not remove the ALCT road.", ident)
    if road_delta["create"] or road_delta["rebuild"]:
        material = u.load_asset(ROAD_MATERIAL)
        for ident in road_delta["create"] + road_delta["rebuild"]:
            build_road(support.get(TAG_ROAD + ident), solved["roads"][ident], owner, spawn, material)
    return updated


def collision_stations(solved):
    qw, qh = solved["quads"]
    cell = solved["cell_cm"]
    ox, oy, oz = solved["origin_cm"]
    sample_cells = set()
    for x, y, _ in solved["camps"].values():
        cx, cy = round((x - ox) / cell), round((y - oy) / cell)
        sample_cells.update((cx + ix, cy + iy) for ix in (-1, 0, 1) for iy in (-1, 0, 1))
    for road in solved["roads"].values():
        for x, y, _ in road["points"][::8]:
            sample_cells.add((round((x - ox) / cell), round((y - oy) / cell)))
    # Include the undisturbed heightfield even for a plan with zero roads or camps.
    sample_cells.update(((1, 1), (qw - 1, qh - 1), (qw // 2, qh // 2)))
    return [
        u.Vector(ox + x * cell, oy + y * cell, oz + solved["heights"][y * (qw + 1) + x] - HEIGHT_ZERO)
        for x, y in sorted(sample_cells)
    ]


def world_trace(world, x, y, top, bottom, ignored):
    return u.SystemLibrary.line_trace_single(
        world, u.Vector(x, y, top), u.Vector(x, y, bottom),
        u.TraceTypeQuery.ECC_VISIBILITY, True, ignored, u.DrawDebugTrace.NONE,
    )


def verify_road(world, actor, road, ignore_except_landscape, trace_top):
    ident = road["id"]
    points = road["points"]
    spline = actor.get_component_by_class(u.SplineComponent) if actor else None
    if not spline or spline.get_number_of_spline_points() != len(points):
        raise BlockoutError("ROAD_SPLINE_FAILED", "Saved spline point count differs from the solve.", ident)
    space = u.SplineCoordinateSpace.WORLD
    for i, a in enumerate(points):
        actual = spline.get_location_at_spline_point(i, space)
        if math.dist((actual.x, actual.y, actual.z), a) > 0.05:
            raise BlockoutError("ROAD_SPLINE_FAILED", f"Saved spline point {i} differs from plan.", ident)

    component = actor.get_dynamic_mesh_component()
    mesh = component.get_dynamic_mesh()
    if not (mesh.get_is_closed_mesh() and mesh.get_triangle_count() == 12 * (len(points) - 1) + 8
            and component.is_query_collision_enabled()):
        raise BlockoutError("COLLISION_FAILED", "Road mesh or query collision differs from plan.", ident)

    max_grade = 0.0
    clear_stations = 0
    margin_cm = 40
    for index, (a, b) in enumerate(zip(points, points[1:])):
        hits = []
        for t in (0.25, 0.75):
            x, y, z = (p + (q - p) * t for p, q in zip(a, b))
            hit = component.line_trace_component(u.Vector(x, y, z + margin_cm), u.Vector(x, y, z - margin_cm), True, False)
            if not hit or abs(hit[0].z - z) > 1.0:
                height = f"{hit[0].z:.1f}" if hit else "no hit"
                raise BlockoutError("COLLISION_FAILED", f"Road surface at {x:.0f},{y:.0f} gives {height}, expected {z:.1f}.", ident)
            hits.append(hit[0].z)
        max_grade = max(max_grade, abs(hits[1] - hits[0]) / (math.dist(a[:2], b[:2]) / 2))
        if index % 4 == 0:
            x, y, z = ((p + q) / 2 for p, q in zip(a, b))
            hit = world_trace(world, x, y, trace_top, z + 2.0, ignore_except_landscape)
            if hit is not None:
                raise BlockoutError("ROAD_SURFACE_BLOCKED", f"Landscape covers the road at {x:.0f},{y:.0f}.", ident)
            clear_stations += 1
    if max_grade > road["max_grade"] + 0.0005:
        raise BlockoutError("ROAD_GRADE_FAILED", f"Road collision grade {max_grade:.5f} exceeds limit.", ident)
    return {"spline_points": len(points), "collision_probes": 2 * (len(points) - 1),
            "clear_surface_stations": clear_stations,
            "collision_max_grade": round(max_grade, 6), "max_grade": road["max_grade"],
            "length_cm": round(road["length_cm"])}


def verify_terrain(world, solved, support):
    owned_terrain_tags = {tag for tag in support if tag == TAG_TERRAIN or tag.startswith(TAG_ROAD)}
    if solved is None:
        if owned_terrain_tags:
            raise BlockoutError("OWNERSHIP_CONFLICT", "The map contains terrain from a different plan.")
        return None
    expected = {TAG_TERRAIN} | {TAG_ROAD + ident for ident in solved["roads"]}
    if owned_terrain_tags != expected:
        raise BlockoutError("OWNERSHIP_CONFLICT", "Landscape or road identities differ from the solve.")
    landscape = support[TAG_TERRAIN]
    if solved["material"]:
        material = landscape.get_editor_property("landscape_material")
        if not material or material.get_path_name().split(".")[0] != solved["material"]:
            raise BlockoutError("ASSET_MISMATCH", "Landscape material differs from the plan.")
    result = native().check_terrain(landscape, *grid_args(solved, solved["heights"]), collision_stations(solved))
    if result.error:
        raise BlockoutError("LANDSCAPE_VERIFICATION_FAILED", result.error)
    colliders = [
        actor for actor in u.get_editor_subsystem(u.EditorActorSubsystem).get_all_level_actors()
        if actor != landscape
    ]
    trace_top = solved["origin_cm"][2] + max(solved["heights"]) - HEIGHT_ZERO + 1000
    roads = {ident: verify_road(world, support[TAG_ROAD + ident], road, colliders, trace_top)
             for ident, road in solved["roads"].items()}
    return {
        "vertices": len(solved["heights"]), "edit_layer": "ALCT_Terrain", "camp_centers_cm": solved["camps"],
        "landscape_collision_samples": result.collision_samples,
        "landscape_max_collision_error_cm": result.max_collision_error_cm,
        "roads": roads,
    }
