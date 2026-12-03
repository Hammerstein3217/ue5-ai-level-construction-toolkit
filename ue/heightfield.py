"""Geometry-only Landscape adapter for the native ALCT editor module."""

import unreal as u

from alct.blockout import BlockoutError, canonical
from alct.heightfield import HEIGHT_ZERO, heights


# The native writer verifies this ownership tag before touching the edit layer.
TAG_HEIGHTFIELD = "alct:base:terrain"


def native():
    cls = getattr(u, "ALCTTerrain", None)
    if cls is None:
        raise BlockoutError("NATIVE_MODULE_UNAVAILABLE", "Build the ALCTEditor terrain module.")
    return cls


def grid_args(source, samples):
    return u.IntPoint(*source["quads"]), u.Vector(*source["origin_cm"]), source["cell_cm"], samples


def apply_heightfield(old, new, actor, owner, actors):
    if new == old:
        return None
    if new is None:
        if not actors.destroy_actor(actor):
            raise BlockoutError("DELETE_FAILED", "Could not remove the ALCT heightfield.")
        return {"mode": "removed"}
    samples = heights(canonical(new))
    if old is None:
        path = new.get("material_path")
        material = u.load_asset(path) if path else None
        if path and not isinstance(material, u.MaterialInterface):
            raise BlockoutError("INVALID_ASSET", f"Could not load Landscape material {path}.")
        landscape = native().create_terrain(*grid_args(new, samples), material)
        if not landscape:
            raise BlockoutError("LANDSCAPE_FAILED", "Could not import the ALCT heightfield.")
        landscape.tags = [owner, TAG_HEIGHTFIELD]
        landscape.set_actor_label("ALCT Heightfield")
        return {"mode": "native_import", "changed_samples": len(samples)}
    before = heights(canonical(old))
    changed = sum(a != b for a, b in zip(before, samples))
    result = native().update_terrain(actor, *grid_args(new, samples))
    if result.error or result.changed_vertices != changed:
        raise BlockoutError("LANDSCAPE_FAILED", result.error or "Native patch sample count differs.")
    return {"mode": "edit_layer_regions", "changed_samples": changed, "written_regions": result.written_regions,
            "updated_components": result.updated_components}


def verify_heightfield(source, actor):
    if (source is None) != (actor is None):
        raise BlockoutError("OWNERSHIP_CONFLICT", "The ALCT heightfield Actor differs from the source.")
    if source is None:
        return None
    path = source.get("material_path")
    if path:
        material = actor.get_editor_property("landscape_material")
        if not material or material.get_path_name().split(".")[0] != path:
            raise BlockoutError("MATERIAL_MISMATCH", "The shared Landscape material differs from its source.")
    samples = heights(canonical(source))
    qw, qh = source["quads"]
    ox, oy, oz = source["origin_cm"]
    cell = source["cell_cm"]
    points = {(1, 1), (qw // 2, qh // 2), (qw - 1, qh - 1)}
    for patch in source["patches"]:
        x0, y0, x1, y1 = patch["bounds"]
        points.add((max(1, min(qw - 1, (x0 + x1) // 2)), max(1, min(qh - 1, (y0 + y1) // 2))))
    expected = [u.Vector(ox + x * cell, oy + y * cell, oz + samples[y * (qw + 1) + x] - HEIGHT_ZERO)
                for x, y in sorted(points)]
    result = native().check_terrain(actor, *grid_args(source, samples), expected)
    if result.error:
        raise BlockoutError("LANDSCAPE_VERIFICATION_FAILED", result.error)
    return {"vertices": len(samples), "edit_layer": "ALCT_Terrain", "collision_samples": result.collision_samples,
            "max_collision_error_cm": result.max_collision_error_cm}
