"""Validate and compare complete single-map AGLS blockout plans."""

import hashlib
import json
import math
import re
import uuid


MAP_ROOT = "/Game/Levels/Testing/ALCT"
GEOMETRY_MAP = MAP_ROOT + "/ALCT_Objects"
OBJECT_BATCH_SIZE = 200
SLUG = re.compile(r"[a-z][a-z0-9_]{0,47}")
ASSET_PATH = re.compile(r"/[A-Za-z0-9_]+(?:/[A-Za-z0-9_]+)+")
COLOR_HEX = re.compile(r"#[0-9A-Fa-f]{6}")
SHAPES = {
    "box": {"size_cm"},
    "stairs": {"size_cm", "steps"},
    "sphere": {"radius_cm"},
    "torus": {"major_radius_cm", "minor_radius_cm"},
    "extrusion": {"outline_cm", "height_cm"},
    "profile_loft": {"sections"},
    "asset": {"path"},
    "anchor": set(),
    "mesh": {"vertices_cm", "triangles"},
}


class BlockoutError(ValueError):
    def __init__(self, code, message, object_id=None):
        super().__init__(message)
        self.details = {"code": code, "message": message}
        if object_id is not None:
            self.details["object_id"] = object_id


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def load_json(file):
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"Duplicate JSON key: {key}")
            obj[key] = value
        return obj

    def reject_constant(value):
        raise ValueError(f"Non-finite JSON value: {value}")

    return json.load(file, object_pairs_hook=unique, parse_constant=reject_constant)


def map_path(plan, revision=None):
    number = plan["revision"] if revision is None else revision
    return f'{MAP_ROOT}/{plan["plan_id"]}_r{number:03d}'


def bounded(value, low, high):
    return type(value) in (float, int) and low <= value <= high


def vector(value, count, low, high):
    return isinstance(value, list) and len(value) == count and all(
        bounded(x, low, high) for x in value
    )


def fields(value, required, optional=()):
    return isinstance(value, dict) and required <= value.keys() <= required.union(optional)


def cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def outline_area(points):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in edges(points)) / 2


def edges(points):
    return list(zip(points, points[1:] + points[:1]))


def edges_overlap(a, b, c, d):
    return (
        all(max(min(a[i], b[i]), min(c[i], d[i])) <= min(max(a[i], b[i]), max(c[i], d[i]))
            for i in range(2))
        and cross(a, b, c) * cross(a, b, d) <= 0
        and cross(c, d, a) * cross(c, d, b) <= 0
    )


def check_outline(points):
    if not isinstance(points, list) or not 3 <= len(points) <= 192:
        return False
    if not all(vector(p, 2, -100000, 100000) for p in points):
        return False

    segments = edges(points)
    for i, (a, b) in enumerate(segments):
        if math.dist(a, b) < 0.05 or abs(cross(points[i - 1], a, b)) < 0.000001:
            return False
        for j in range(i + 2, len(segments)):
            if i == 0 and j == len(segments) - 1:
                continue
            if edges_overlap(a, b, *segments[j]):
                return False
    return True


def horizontal_crossings(vertices, y):
    return [ax + (y - ay) * (bx - ax) / (by - ay)
            for (ax, ay), (bx, by) in edges(vertices) if (ay > y) != (by > y)]


def contains(vertices, point):
    x, y = point
    return sum(crossing > x for crossing in horizontal_crossings(vertices, y)) % 2 == 1


def outline_witness(outline, holes=()):
    loops = [outline, *holes]
    heights = sorted({y for loop in loops for _, y in loop})
    best_width = 0.0
    sample = None
    for low, high in zip(heights, heights[1:]):
        y = (low + high) / 2
        crossings = sorted(x for loop in loops for x in horizontal_crossings(loop, y))
        for left, right in zip(crossings[::2], crossings[1::2]):
            if right - left > best_width:
                best_width = right - left
                sample = ((left + right) / 2, y)
    return sample


def check_holes(outline, holes):
    if not isinstance(holes, list) or len(holes) > 24 or not all(check_outline(loop) for loop in holes):
        return False
    for i, hole in enumerate(holes):
        if not contains(outline, hole[0]):
            return False
        for other in [outline, *holes[:i]]:
            if any(edges_overlap(*a, *b) for a in edges(hole) for b in edges(other)):
                return False
        if any(contains(other, hole[0]) or contains(hole, other[0]) for other in holes[:i]):
            return False
    return True


def paired_sections(sections):
    """Keep authored indices unless every ring explicitly names its features."""
    if not any("point_ids" in section for section in sections):
        return sections
    result = []
    for level, section in enumerate(sections):
        names = section.get("point_ids")
        loop = section["outline_cm"]
        if (not isinstance(names, list) or len(names) != len(loop)
                or not all(isinstance(s, str) and s.strip() and len(s) <= 80 for s in names)
                or len(set(names)) != len(names)):
            raise ValueError(f"Section {level} needs a unique point_ids entry for each outline point.")
        if level == 0:
            order = names
        if order[0] not in names:
            raise ValueError(f"Section {level} is missing the first point_ids feature.")
        offset = names.index(order[0])
        if names[offset:] + names[:offset] != order:
            raise ValueError(f"Section {level} must preserve the cyclic order of point_ids.")
        result.append({**section, "point_ids": order, "outline_cm": loop[offset:] + loop[:offset]})
    return result


def wall_triangles(low, high):
    """The same diagonal and vertex correspondence for preflight, preview and UE."""
    for i in range(len(low)):
        j = (i+1) % len(low)
        yield low[i], high[j], low[j]
        yield low[i], high[i], high[j]


def _loft_surface(sections, holes=(), recesses=()):
    """Use exactly UE's ring orientation, index correspondence and diagonal.

    The end caps are planar simple polygons checked separately. For a cut,
    test the entire wall down to the actual floor. Looking only at authored
    levels, middle slices or a centre ray can miss a partially blocked hole.
    """
    from .solid_check import check_surface

    points, faces = [], []

    def ring(loop, z, outer):
        start = len(points)
        order = 1 if (outline_area(loop) > 0) == outer else -1
        points.extend((x, y, z) for x, y in loop[::order])
        return range(start, len(points))

    rings = [ring(s["outline_cm"], s["z_cm"], True) for s in sections]
    for lower, upper in zip(rings, rings[1:]):
        faces.extend(wall_triangles(lower, upper))
    if not holes and not recesses:
        check_surface(points, faces)
        return
    wall_count = len(faces)
    height = sections[-1]["z_cm"]
    for loop in holes:
        faces.extend(wall_triangles(ring(loop, 0, False), ring(loop, height, False)))
    for recess in recesses:
        loop, depth = recess["outline_cm"], recess["depth_cm"]
        low, high = (0, depth) if recess["side"] == "start" else (height-depth, height)
        faces.extend(wall_triangles(ring(loop, low, False), ring(loop, high, False)))
    # Outer wall pairs were checked by check_loft. Straight cut walls are
    # mutually disjoint by check_holes and only need testing against the loft.
    check_surface(points, faces, groups=[0]*wall_count + [1]*(len(faces)-wall_count))


def check_loft(sections, *, diagnose=False):
    if not isinstance(sections, list) or not 2 <= len(sections) <= 16:
        return False
    if not all(fields(s, {"z_cm", "outline_cm"}, {"point_ids"}) and bounded(s["z_cm"], 0, 100000)
               and check_outline(s["outline_cm"]) for s in sections):
        return False
    try:
        sections = paired_sections(sections)
    except ValueError:
        if diagnose:
            raise
        return False
    first = sections[0]["outline_cm"]
    if sections[0]["z_cm"] != 0:
        return False
    for lower, upper in zip(sections, sections[1:]):
        a, b = lower["outline_cm"], upper["outline_cm"]
        if upper["z_cm"] - lower["z_cm"] < 0.049999 or len(b) != len(first) or outline_area(a) * outline_area(b) <= 0:
            return False
    try:
        _loft_surface(sections)
    except ValueError:
        if diagnose:
            raise
        return False
    return True


def check_profile_cuts(shape, *, diagnose=False):
    holes = shape.get("holes_cm", [])
    recesses = shape.get("recesses", [])
    if not isinstance(holes, list) or not isinstance(recesses, list) or len(holes) + len(recesses) > 24:
        return False
    if not holes and not recesses:
        return True
    loft = shape["kind"] == "profile_loft"
    height = shape["sections"][-1]["z_cm"] if loft else shape["height_cm"]
    if not all(fields(r, {"outline_cm", "depth_cm", "side"}) and r["side"] in ("start", "end")
               and bounded(r["depth_cm"], 0.05, height - 0.05) for r in recesses):
        return False
    outlines = [s["outline_cm"] for s in shape["sections"]] if loft else [shape["outline_cm"]]
    if not all(check_holes(outline, holes + [r["outline_cm"] for r in recesses]) for outline in outlines):
        return False
    if loft:
        try:
            _loft_surface(paired_sections(shape["sections"]), holes, recesses)
        except ValueError:
            if diagnose:
                raise
            return False
    return True


def validate_plan(plan):
    def fail(message, object_id=None):
        raise BlockoutError("INVALID_BLOCKOUT_PLAN", message, object_id)

    if not fields(plan, {"schema_version", "plan_id", "revision", "objects"},
                  {"player_start_cm", "terrain", "backend", "heightfield"}):
        fail("Invalid blockout plan fields.")
    if plan["schema_version"] != "1.0":
        raise BlockoutError("UNSUPPORTED_SCHEMA", "Expected blockout schema version 1.0.")
    if not isinstance(plan["plan_id"], str) or not SLUG.fullmatch(plan["plan_id"]):
        fail("plan_id must be a lowercase ASCII slug (maximum 48 characters).")
    if type(plan["revision"]) is not int or not 1 <= plan["revision"] <= 999:
        fail("revision must be an integer from 1 to 999.")
    if not vector(plan.get("player_start_cm", [0, 0, 100]), 3, -1000000, 1000000):
        fail("Invalid player_start_cm.")
    geometry = plan.get("backend") == "geometry"
    if "backend" in plan and (not geometry or "terrain" in plan or "player_start_cm" in plan):
        fail("The geometry backend accepts standalone geometry documents.")
    if "heightfield" in plan and not geometry:
        fail("A generic heightfield requires the geometry backend.")
    if "heightfield" in plan:
        from .heightfield import terrain_source

        terrain_source(plan["heightfield"])
    if not isinstance(plan["objects"], list):
        fail("objects must be an array.")
    if not plan["objects"] and not ("terrain" in plan or geometry):
        fail("A blockout plan without terrain must contain at least one object.")
    if "terrain" in plan:
        from .terrain import validate_terrain

        validate_terrain(plan["terrain"])

    ids = set()
    for obj in plan["objects"]:
        if not fields(obj, {"id", "label", "location_cm", "shape"},
                      {"yaw_deg", "pitch_deg", "roll_deg", "parent_id", "material_path", "color_hex"}):
            fail("Invalid object fields.")
        ident = obj["id"]
        if not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f-]{36}", ident):
            fail("Object id must be a canonical UUID.")
        try:
            valid_id = str(uuid.UUID(ident)) == ident and uuid.UUID(ident).int != 0
        except ValueError:
            valid_id = False
        if not valid_id or ident in ids:
            fail("Object id must be a unique, nonzero canonical UUID.", ident)
        ids.add(ident)
        if not isinstance(obj["label"], str) or not obj["label"].strip() or not 1 <= len(obj["label"]) <= 80 or any(
            not c.isprintable() for c in obj["label"]
        ):
            fail("label must be printable and 1 to 80 characters.", ident)
        if not vector(obj["location_cm"], 3, -1000000, 1000000) or not all(
            bounded(obj.get(axis + "_deg", 0), -180, 180) for axis in ("yaw", "pitch", "roll")
        ):
            fail("Expected bounded location_cm and rotation angles between -180 and 180.", ident)
        if "parent_id" in obj and not isinstance(obj["parent_id"], str):
            fail("parent_id must reference another object UUID.", ident)
        if "material_path" in obj and not (
            isinstance(obj["material_path"], str)
            and len(obj["material_path"]) <= 240
            and ASSET_PATH.fullmatch(obj["material_path"])
        ):
            fail("material_path must be a UE material package path.", ident)
        if "color_hex" in obj and (not isinstance(obj["color_hex"], str)
                                   or not COLOR_HEX.fullmatch(obj["color_hex"]) or "material_path" in obj):
            fail("color_hex must be an sRGB #RRGGBB value and cannot be combined with material_path.", ident)

        shape = obj["shape"]
        kind = shape.get("kind") if isinstance(shape, dict) else None
        if not isinstance(kind, str) or kind not in SHAPES:
            raise BlockoutError("UNSUPPORTED_CAPABILITY", f"Unsupported shape: {kind!r}.", ident)
        profile_fields = {"holes_cm", "recesses"} if kind in {"extrusion", "profile_loft"} else set()
        mesh_fields = {"normal_angle_deg"} if kind == "mesh" else set()
        if not fields(shape, SHAPES[kind] | {"kind"}, profile_fields | mesh_fields):
            fail(f"Invalid fields for {kind}.", ident)
        if kind == "anchor" and ("material_path" in obj or "color_hex" in obj):
            fail("An anchor has no material slot.", ident)
        if kind in {"box", "stairs"} and not vector(shape["size_cm"], 3, 1, 100000):
            fail("size_cm requires three lengths from 1 to 100000 cm.", ident)
        if kind == "stairs" and not (
            type(shape["steps"]) is int and 1 <= shape["steps"] <= 64
            and min(shape["size_cm"][0], shape["size_cm"][2]) >= shape["steps"]
        ):
            fail("stairs needs 1 to 64 steps, each at least 1 cm deep and high.", ident)
        if kind == "sphere" and not bounded(shape["radius_cm"], 1, 50000):
            fail("radius_cm must be between 1 and 50000.", ident)
        if kind == "torus" and not (
            bounded(shape["minor_radius_cm"], 1, 49999)
            and bounded(shape["major_radius_cm"], shape["minor_radius_cm"] + 1, 50000)
        ):
            fail("major_radius_cm must exceed minor_radius_cm by at least 1 cm and be at most 50000.", ident)
        if kind == "extrusion" and not (
            bounded(shape["height_cm"], 0.05, 100000) and check_outline(shape["outline_cm"])
        ):
            fail("extrusion needs a simple 3- to 192-point XY outline and height of 0.05 to 100000 cm.", ident)
        if kind == "profile_loft":
            try:
                valid = check_loft(shape["sections"], diagnose=True)
            except ValueError as exc:
                fail(f"profile_loft corresponding side walls are invalid. {exc}", ident)
            if not valid:
                fail("profile_loft needs 2 to 16 ordered sections with simple corresponding outlines.", ident)
        if profile_fields:
            try:
                valid = check_profile_cuts(shape, diagnose=True)
            except ValueError as exc:
                fail(f"Loft side obstructs an opening or recess. {exc}", ident)
            if not valid:
                fail("profile openings and recesses must be disjoint, inside the outline and within the depth.", ident)
        if kind == "asset" and not (
            isinstance(shape["path"], str) and len(shape["path"]) <= 240 and ASSET_PATH.fullmatch(shape["path"])
        ):
            fail("asset needs a UE package path, for example /Engine/BasicShapes/Cube.", ident)
        if kind == "mesh":
            from .mesh_data import checked_shell

            if "normal_angle_deg" in shape and not bounded(shape["normal_angle_deg"], 1, 175):
                fail("normal_angle_deg must be between 1 and 175.", ident)
            try:
                checked_shell(shape["vertices_cm"], shape["triangles"])
            except ValueError as exc:
                fail(f"Invalid closed mesh. {exc}", ident)
    parents = {obj["id"]: obj.get("parent_id") for obj in plan["objects"]}
    for ident, parent in parents.items():
        visited = {ident}
        while parent is not None:
            if parent not in parents:
                fail("parent_id must reference an object in this plan.", ident)
            if parent in visited:
                fail("Object attachments cannot form a cycle.", ident)
            visited.add(parent)
            parent = parents[parent]
    return plan


def change_summary(previous, plan):
    old = {obj["id"]: obj for obj in previous["objects"]} if previous else {}
    new = {obj["id"]: obj for obj in plan["objects"]}
    delta = {key: [] for key in ("create", "rebuild", "update", "remove", "unchanged")}
    for ident in sorted(old.keys() | new.keys()):
        if ident not in old:
            operation = "create"
        elif ident not in new:
            operation = "remove"
        elif old[ident]["shape"] != new[ident]["shape"]:
            operation = "rebuild"
        elif old[ident] != new[ident]:
            operation = "update"
        else:
            operation = "unchanged"
        delta[operation].append(ident)
    return delta


def object_batches(rows):
    for start in range(0, len(rows), OBJECT_BATCH_SIZE):
        yield rows[start:start + OBJECT_BATCH_SIZE]


def object_write_batches(plan, changes):
    unchanged = set(changes["unchanged"])
    writes = [(ident, None) for ident in changes["remove"]]
    writes.extend((obj["id"], obj) for obj in plan["objects"] if obj["id"] not in unchanged)
    return object_batches(writes)


def compact_changes(delta, details=False):
    return {
        "counts": {key: len(ids) for key, ids in delta.items()},
        "ids": {
            key: ids if details else ids[:6]
            for key, ids in delta.items() if ids and (details or key != "unchanged")
        },
        "all_ids_included": details,
    }
