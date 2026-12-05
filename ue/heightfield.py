"""Geometry-only Landscape adapter for the native ALCT editor module."""

import unreal as u

from alct.blockout import BlockoutError, canonical
from alct.heightfield import HEIGHT_ZERO, heights, manual_fingerprint, manual_samples, same_grid, terrain_source


# The native writer verifies this ownership tag before touching the edit layer.
TAG_HEIGHTFIELD = "alct:base:terrain"


def native(*, r16=False):
    cls = getattr(u, "ALCTTerrain", None)
    if cls is None:
        raise BlockoutError("NATIVE_MODULE_UNAVAILABLE", "Build the ALCTEditor terrain module.")
    if r16 and not hasattr(cls, "inspect_layered_terrain"):
        raise BlockoutError("NATIVE_MODULE_UNAVAILABLE", "Install ALCTEditor 0.5.0 or later for R16 and manual sculpt layers.")
    return cls


def grid_args(source, samples):
    return u.IntPoint(*source["quads"]), u.Vector(*source["origin_cm"]), source["cell_cm"], samples


def layered(source):
    return bool(source and "heightmap_r16" in source)


def layer_report(result):
    return {"manual_vertices": result.manual_vertices, "overlap_vertices": result.overlap_vertices,
            "manual_sha1": result.manual_sha1}


def read_heightmap(actor):
    backend=native(r16=True)
    if not hasattr(backend,"export_heightmap"):
        raise BlockoutError("NATIVE_MODULE_UNAVAILABLE", "Install ALCTEditor 0.6.0 or later to read saved terrain.")
    snap=backend.export_heightmap(actor)
    if snap.error:
        raise BlockoutError("TERRAIN_READ_FAILED", snap.error)
    source={"origin_cm":[snap.origin.x,snap.origin.y,snap.origin.z], "quads":[snap.quads.x,snap.quads.y],
            "cell_cm":snap.cell_cm, "base_cm":0, "patches":[], "heightmap_r16":snap.managed_r16}
    if snap.manual_r16:
        source["manual_heightmap_r16"]=snap.manual_r16
    material=actor.get_editor_property("landscape_material")
    if material:
        source["material_path"]=material.get_path_name().split(".")[0]
    terrain_source(source)
    return {"heightfield":source,"source_mode":snap.source_mode,"max_quantization_error_cm":snap.max_quantization_error_cm,
            "manual_vertices":sum(s!=HEIGHT_ZERO for s in manual_samples(source)),"manual_sha1":manual_fingerprint(source)}


def inspect_layered(old, new, actor, points=()):
    if not layered(new) or not same_grid(old, new):
        raise BlockoutError("TERRAIN_GRID_CHANGED", "The R16 grid and its manual edit layer must stay in the same location and scale.")
    expected = heights(canonical(old))
    proposed = heights(canonical(new))
    result = native(r16=True).inspect_layered_terrain(actor, *grid_args(old, expected), proposed,
                                                      [u.IntPoint(*point) for point in points])
    if result.error:
        raise BlockoutError("LANDSCAPE_VERIFICATION_FAILED", result.error)
    return result


def apply_heightfield(old, new, actor, owner, actors):
    if new == old:
        return None
    if new is None:
        if layered(old):
            raise BlockoutError("TERRAIN_PROTECTED", "Removing this Landscape would also remove its manual edit layer.")
        if not actors.destroy_actor(actor):
            raise BlockoutError("DELETE_FAILED", "Could not remove the ALCT heightfield.")
        return {"mode": "removed"}
    samples = heights(canonical(new))
    if old is None:
        path = new.get("material_path")
        material = u.load_asset(path) if path else None
        if path and not isinstance(material, u.MaterialInterface):
            raise BlockoutError("INVALID_ASSET", f"Could not load Landscape material {path}.")
        backend = native(r16=layered(new))
        create = backend.create_layered_terrain if layered(new) else backend.create_terrain
        landscape = create(*grid_args(new, samples), material)
        if not landscape:
            raise BlockoutError("LANDSCAPE_FAILED", "Could not import the ALCT heightfield.")
        landscape.tags = [owner, TAG_HEIGHTFIELD]
        landscape.set_actor_label("ALCT Heightfield")
        report={"mode": "native_r16_import" if layered(new) else "native_import", "changed_samples": len(samples)}
        if manual:=manual_samples(new):
            if not hasattr(backend,"restore_manual_heightmap"):
                raise BlockoutError("NATIVE_MODULE_UNAVAILABLE", "Install ALCTEditor 0.6.0 or later to rebuild a saved sculpt layer.")
            restored=backend.restore_manual_heightmap(landscape,*grid_args(new,samples),manual)
            if restored.error or restored.changed_vertices!=sum(s!=HEIGHT_ZERO for s in manual):
                raise BlockoutError("LANDSCAPE_FAILED",restored.error or "Manual R16 sample count differs.")
            report.update(restored_manual_samples=restored.changed_vertices,manual_sha1=manual_fingerprint(new))
        return report
    if layered(old) != layered(new) or not same_grid(old, new):
        raise BlockoutError("TERRAIN_GRID_CHANGED", "Use the existing Landscape grid, material and coordinates for a revision.")
    before = heights(canonical(old))
    changed = sum(a != b for a, b in zip(before, samples))
    if layered(new):
        inspection = inspect_layered(old, new, actor)
        if (stamp:=manual_fingerprint(new)) and stamp!=inspection.manual_sha1:
            raise BlockoutError("TERRAIN_MANUAL_SNAPSHOT_CHANGED", "Read this Level's saved manual sculpt again before rebuilding it.")
        if inspection.overlap_vertices:
            raise BlockoutError("TERRAIN_MANUAL_OVERLAP",
                                f"The proposed change overlaps {inspection.overlap_vertices} manually sculpted samples. Refine the change bounds to keep their saved elevations.")
        if not changed:
            return {"mode":"manual_snapshot_recorded","changed_samples":0, **layer_report(inspection)}
        result = native().update_layered_terrain(actor, *grid_args(old, before), samples)
    else:
        result = native().update_terrain(actor, *grid_args(new, samples))
    if result.error or result.changed_vertices != changed:
        raise BlockoutError("LANDSCAPE_FAILED", result.error or "Native patch sample count differs.")
    return {"mode": "edit_layer_regions", "changed_samples": changed, "written_regions": result.written_regions,
            "updated_components": result.updated_components, **(layer_report(result) if layered(new) else {})}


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
    result = (inspect_layered(source, source, actor, sorted(points)) if layered(source) else
              native().check_terrain(actor, *grid_args(source, samples), expected))
    if result.error:
        raise BlockoutError("LANDSCAPE_VERIFICATION_FAILED", result.error)
    return {"vertices": len(samples), "edit_layer": "ALCT_Terrain", "collision_samples": result.collision_samples,
            "max_collision_error_cm": result.max_collision_error_cm,
            **({"manual_edit_layer": "ALCT_Manual", **layer_report(result)} if layered(source) else {})}
