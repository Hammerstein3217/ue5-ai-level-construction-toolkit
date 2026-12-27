"""Reproducible contact, level-surface, and empty-volume checks on ALCT source meshes."""

from functools import lru_cache

from .blockout import BlockoutError, bounded, check_loft, check_profile_cuts, fields, vector
from .heightfield import ground_sampler
from .mesh_data import checked_shell
from .solid_check import winding_contains
from .tessellation import preview_mesh
from .transform import axes, transform


QUALITY_KINDS = {"contact": ("support", 2), "level": ("elevation_cm", 2), "clearance": (None, 3)}


def validate_checks(checks):
    seen = set()
    if not isinstance(checks, list) or not checks:
        raise BlockoutError("INVALID_QUALITY_CHECK", "Provide at least one geometry check.")
    for row in checks:
        if not isinstance(row, dict) or not isinstance(row.get("kind"), str) or row["kind"] not in QUALITY_KINDS:
            raise BlockoutError("INVALID_QUALITY_CHECK", "Expected contact, level, or clearance.")
        extra, dimensions = QUALITY_KINDS[row["kind"]]
        required = {"id", "kind", "subject", "points_cm"} | ({extra} if extra else set())
        optional = {"tolerance_cm"} if dimensions == 2 else set()
        if (not fields(row, required, optional) or
                any(not isinstance(row[k], str) or not row[k].strip() for k in ("id", "subject")) or
                row["id"] in seen or
                not isinstance(row["points_cm"], list) or not row["points_cm"] or
                not all(vector(p, dimensions, -100000, 100000) for p in row["points_cm"]) or
                not bounded(row.get("tolerance_cm", 2), .01, 20) or
                (extra == "support" and (not isinstance(row[extra], str) or not row[extra])) or
                (extra == "elevation_cm" and not bounded(row[extra], -100000, 100000))):
            raise BlockoutError("INVALID_QUALITY_CHECK", "Invalid sample points, ID, or tolerance.", row.get("id"))
        seen.add(row["id"])
    return checks


def heights_at(triangles, x, y):
    hits = set()
    for ((ax, ay, az), (bx, by, bz), (cx, cy, cz)) in triangles:
        if not (min(ax,bx,cx)-1e-5 <= x <= max(ax,bx,cx)+1e-5 and
                min(ay,by,cy)-1e-5 <= y <= max(ay,by,cy)+1e-5):
            continue
        det = (by-cy)*(ax-cx) + (cx-bx)*(ay-cy)
        if abs(det) < 1e-8:
            continue
        a = ((by-cy)*(x-cx)+(cx-bx)*(y-cy)) / det
        b = ((cy-ay)*(x-cx)+(ax-cx)*(y-cy)) / det
        c = 1-a-b
        if min(a,b,c) >= -1e-7:
            hits.add(round(a*az+b*bz+c*cz, 5))
    return sorted(hits)


def evaluate_checks(plan, checks, *, resolve=None):
    validate_checks(checks)
    resolve = resolve or (lambda reference: reference)
    by_id = {row["id"]: row for row in plan["objects"]}
    terrain = ground_sampler(plan.get("heightfield"))

    @lru_cache(maxsize=None)
    def pose(ident):
        row = by_id[ident]
        location, basis = row["location_cm"], axes(row)
        if parent := row.get("parent_id"):
            center, frame = pose(parent)
            location = transform(location, frame, center)
            basis = tuple(transform(axis, frame, (0,0,0)) for axis in basis)
        return location, basis

    @lru_cache(maxsize=None)
    def triangles(reference):
        ident = resolve(reference)
        if ident not in by_id:
            raise BlockoutError("INVALID_QUALITY_CHECK", f"Unknown component {reference}.")
        shape = by_id[ident]["shape"]
        if shape["kind"] in {"asset", "anchor"}:
            raise BlockoutError("INVALID_QUALITY_CHECK",
                                f"{reference} needs authored geometry or a UE collision trace.")
        if shape["kind"] == "mesh":
            shell_info(reference)
        if shape["kind"] == "profile_loft" and (
                not check_loft(shape.get("sections")) or not check_profile_cuts(shape)):
            raise BlockoutError("INVALID_QUALITY_CHECK", f"{reference}: invalid loft walls or cuts.", reference)
        limits = None
        if shape["kind"] == "box":
            half = [value/2 for value in shape["size_cm"]]
            limits = ([-value for value in half], half)
        mesh = preview_mesh(shape, limits)
        center, frame = pose(ident)
        vertices = [transform(p, frame, center) for p in mesh["vertices"]]
        return [tuple(vertices[i] for i in indices) for indices in mesh["triangles"]]

    @lru_cache(maxsize=None)
    def section(reference, x, y):
        if reference == "landscape":
            value = terrain((x,y))
            return [] if value is None else [value]
        return heights_at(triangles(reference), x, y)

    @lru_cache(maxsize=None)
    def shell_info(reference):
        # Standalone callers can supply a raw plan. Never let a malformed
        # overlap cancel its own crossings and masquerade as an empty cavity.
        shape = by_id[resolve(reference)]["shape"]
        try:
            return checked_shell(shape.get("vertices_cm"), shape.get("triangles"))
        except ValueError as exc:
            raise BlockoutError("INVALID_QUALITY_CHECK", f"{reference}: {exc}", reference) from exc

    @lru_cache(maxsize=None)
    def surfaces(reference):
        faces = triangles(reference)
        if by_id[resolve(reference)]["shape"]["kind"] != "mesh":
            return [(0, faces)]
        return [(depth, [faces[i] for i in indices]) for indices, _, depth in shell_info(reference)]

    def occupied(reference, point):
        deepest = -1
        for depth, surface in surfaces(reference):
            inside = winding_contains(point, surface, boundary=True)
            if inside is None:  # The wall itself never counts as free space.
                return True
            if inside:
                deepest = max(deepest, depth)
        return deepest >= 0 and deepest % 2 == 0

    results = []
    for row in checks:
        samples = []
        kind = row["kind"]
        if kind == "contact" and row["subject"] == row["support"]:
            raise BlockoutError("INVALID_QUALITY_CHECK", "Contact requires two distinct surfaces.", row["id"])
        if row["subject"] == "landscape" and kind != "level":
            raise BlockoutError("INVALID_QUALITY_CHECK", "Use Landscape as a support or level surface.", row["id"])
        for point in row["points_cm"]:
            x, y = point[:2]
            measured = None
            if kind == "clearance":
                passed = not occupied(row["subject"], point)
            else:
                hits = section(row["subject"], x, y)
                if kind == "level":
                    measured = hits[-1] - row["elevation_cm"] if hits else None
                else:
                    supports = section(row["support"], x, y)
                    measured = hits[0] - supports[-1] if hits and supports else None
                passed = measured is not None and abs(measured) <= row.get("tolerance_cm", 2)
            samples.append({"point_cm":point,"passed":passed,**({"deviation_cm":None if measured is None
                            else round(measured,4)} if kind != "clearance" else {})})
        results.append({"id":row["id"],"kind":kind,"passed":all(s["passed"] for s in samples),"samples":samples})
    return {"passed":all(row["passed"] for row in results),"checks":results}
