"""Editable geometry-only source for a single ALCT-owned Landscape."""

import base64
import binascii
from copy import deepcopy
from functools import lru_cache
from hashlib import sha1
import json
import math
import struct

from .blockout import ASSET_PATH, BlockoutError, canonical, fields, vector


HEIGHT_ZERO = 32768
GRID_SIZES = tuple(range(63, 505, 63))
PATCH_LIMIT = 128
MIN_CELL_CM = 25
MAX_CELL_CM = 1000


def fail(message):
    raise BlockoutError("INVALID_HEIGHTFIELD", message)


def decode_heightmap(encoded, quads):
    count = (quads[0] + 1) * (quads[1] + 1)
    if not isinstance(encoded, str) or len(encoded) != 4 * ((count * 2 + 2) // 3):
        fail("R16 must match the grid dimensions exactly (quads + 1 samples on each axis).")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        fail("The R16 payload must be valid base64.")
    if len(raw) != count * 2:
        fail("R16 must contain one little-endian uint16 per sample.")
    return raw


def encode_heightmap(samples):
    raw = struct.pack(f"<{len(samples)}H", *samples)
    return base64.b64encode(raw).decode("ascii")


def manual_samples(source):
    if "manual_heightmap_r16" not in source:
        return ()
    raw = decode_heightmap(source["manual_heightmap_r16"], source["quads"])
    return struct.unpack(f"<{len(raw)//2}H", raw)


def manual_fingerprint(source):
    if source and "manual_heightmap_r16" in source:
        return sha1(decode_heightmap(source["manual_heightmap_r16"],source["quads"])).hexdigest().upper()
    return None


def generate(recipe):
    """Turn a compact list of control heights into a reproducible 16-bit base."""
    if not fields(recipe, {"origin_cm", "extent_cm", "controls_cm"}, {"target_cell_cm", "material_path"}):
        fail("Provide origin_cm, extent_cm, controls_cm and optionally target_cell_cm.")
    if not vector(recipe["origin_cm"], 3, -1000000, 1000000):
        fail("Invalid terrain origin_cm.")
    extents = recipe["extent_cm"]
    if not vector(extents, 2, 1, GRID_SIZES[-1] * MAX_CELL_CM):
        fail("Invalid terrain extents in centimeters.")
    longest = max(extents)
    default = 50 if longest <= 15000 else 100 if longest <= 50000 else 200
    target = recipe.get("target_cell_cm", default)
    if not vector([target], 1, MIN_CELL_CM, MAX_CELL_CM):
        fail("Target spacing must be 25–1000 cm.")
    quads = [min(GRID_SIZES[-1], 63 * math.ceil(extent / target / 63)) for extent in extents]
    cell = round(max(MIN_CELL_CM, max(extent / count for extent, count in zip(extents, quads))), 5)
    # Round upwards so the generated grid always covers the requested extents.
    if any(count * cell < extent for extent, count in zip(extents, quads)):
        cell = round(cell + .00001, 5)
    controls = recipe["controls_cm"]
    if (not isinstance(controls, list) or not 1 <= len(controls) <= 64
            or not all(vector(p, 3, -32768, 504000) and 0 <= p[0] <= extents[0]
                       and 0 <= p[1] <= extents[1] and -32768 <= p[2] <= 32767 for p in controls)
            or len({tuple(p[:2]) for p in controls}) != len(controls)):
        fail("Supply 1–64 unique local [x, y, height above origin] controls in centimeters, inside the extent.")

    def at(x, y):
        numerator = denominator = 0.0
        for cx, cy, height in controls:
            squared = (x-cx)**2 + (y-cy)**2
            if squared < 1e-8:
                return HEIGHT_ZERO + round(height)
            weight = 1.0 / squared
            numerator += height * weight
            denominator += weight
        return HEIGHT_ZERO + round(numerator / denominator)

    values = [at(x*cell, y*cell) for y in range(quads[1]+1) for x in range(quads[0]+1)]
    raw = struct.pack(f"<{len(values)}H", *values)
    wrote = {"origin_cm": recipe["origin_cm"], "quads": quads, "cell_cm": cell, "base_cm": 0,
             "heightmap_r16": base64.b64encode(raw).decode("ascii")}
    if "material_path" in recipe:
        wrote["material_path"] = recipe["material_path"]
    content = {}
    edit(content, "terrain.create", wrote)
    return content["heightfield"], raw


def import_r16(raw, quads, origin_cm, cell_cm):
    content = {}
    edit(content, "terrain.create", {"origin_cm": origin_cm, "quads": quads, "cell_cm": cell_cm, "base_cm": 0,
                                    "heightmap_r16": base64.b64encode(raw).decode("ascii")})
    return content["heightfield"]


def edit(content, kind, arguments):
    source = content.get("heightfield")
    if kind == "terrain.create":
        if source is not None:
            fail("A document can contain one heightfield.")
        if not fields(arguments, {"origin_cm", "quads", "cell_cm", "base_cm"},
                      {"heightmap_r16", "manual_heightmap_r16", "material_path"}):
            fail("Invalid heightfield source fields.")
        if not vector(arguments["origin_cm"], 3, -1000000, 1000000):
            fail("Invalid terrain origin_cm.")
        quads = arguments["quads"]
        if not isinstance(quads, list) or len(quads) != 2 or not all(
            type(size) is int and size in GRID_SIZES for size in quads
        ):
            fail("Each axis needs 63–504 quads in multiples of 63.")
        if not vector([arguments["cell_cm"]], 1, MIN_CELL_CM, MAX_CELL_CM):
            fail("Expected cell_cm from 25 to 1000.")
        if type(arguments["base_cm"]) is not int or not -32768 <= arguments["base_cm"] <= 32767:
            fail("Expected an integer base height from -32768 to 32767 cm.")
        if "material_path" in arguments:
            path = arguments["material_path"]
            if not isinstance(path, str) or len(path) > 240 or not ASSET_PATH.fullmatch(path):
                fail("Expected a UE Landscape material package path.")
        if "heightmap_r16" in arguments:
            if arguments["base_cm"] != 0:
                fail("Use origin_cm Z for the elevation datum of an R16 source.")
            decode_heightmap(arguments["heightmap_r16"], quads)
        if "manual_heightmap_r16" in arguments:
            if "heightmap_r16" not in arguments:
                fail("A manual edit layer needs an R16 base grid.")
            decode_heightmap(arguments["manual_heightmap_r16"], quads)
        content["heightfield"] = {**deepcopy(arguments), "patches": []}
        return
    if source is None:
        fail("Create a heightfield before editing it.")
    if kind == "terrain.replace_base":
        if "heightmap_r16" not in source:
            fail("The current Landscape must already have an R16 base and a manual edit layer.")
        decode_heightmap(arguments["heightmap_r16"], source["quads"])
        updated = {**source, **arguments}
        if not all(0 <= z <= 65535 for z in heights(canonical(updated))):
            fail("The new base and existing patches exceed the 16-bit height range.")
        content["heightfield"] = updated
        return
    if len(source["patches"]) >= PATCH_LIMIT:
        fail("This heightfield reached its 128-patch budget.")
    x_count, y_count = source["quads"]
    box = arguments["bounds"]
    if not isinstance(box, list) or len(box) != 4 or not all(type(value) is int for value in box):
        fail("Expected inclusive sample bounds [min_x,min_y,max_x,max_y].")
    x0, y0, x1, y1 = box
    if not (0 <= x0 <= x1 <= x_count and 0 <= y0 <= y1 <= y_count):
        fail("Terrain bounds lie outside the source grid.")
    span = arguments.get("falloff_cells", 0)
    if type(span) is not int or not 0 <= span <= max(x1 - x0, y1 - y0):
        fail("Invalid integer falloff_cells for this patch.")
    if arguments["mode"] not in ("raise", "flatten") or type(arguments["value_cm"]) is not int:
        fail("Expected raise or flatten with an integer value_cm.")
    if not -32768 <= arguments["value_cm"] <= 32767:
        fail("Terrain patch value must be within -32768 to 32767 cm.")
    source["patches"].append(deepcopy(arguments))
    if any(not 0 <= height <= 65535 for height in heights(canonical(source))):
        fail("Terrain patch exceeds the native Landscape height range.")


@lru_cache(maxsize=8)
def heights(payload):
    source = json.loads(payload)
    width, length = (size + 1 for size in source["quads"])
    result = (list(struct.unpack(f"<{width*length}H", decode_heightmap(source["heightmap_r16"], source["quads"])))
              if "heightmap_r16" in source else [HEIGHT_ZERO + source["base_cm"]] * (width * length))
    for patch in source["patches"]:
        x0, y0, x1, y1 = patch["bounds"]
        value = patch["value_cm"]
        falloff = patch.get("falloff_cells", 0)
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                index = y * width + x
                weight = min(1, min(x - x0, x1 - x, y - y0, y1 - y) / falloff) if falloff else 1
                delta = value if patch["mode"] == "raise" else HEIGHT_ZERO + value - result[index]
                result[index] += round(weight * delta)
    return tuple(result)


@lru_cache(maxsize=8)
def visible_heights(payload):
    source=json.loads(payload)
    managed=heights(payload)
    manual=manual_samples(source)
    if not manual:
        return managed
    return tuple(min(65535,max(0,a+b-HEIGHT_ZERO)) for a,b in zip(managed,manual))


@lru_cache(maxsize=8)
def checked_terrain(encoded):
    source = json.loads(encoded)
    content = {}
    edit(content, "terrain.create", {k: v for k, v in source.items() if k != "patches"})
    for row in source["patches"]:
        if not fields(row, {"mode", "bounds", "value_cm"}, {"falloff_cells"}):
            fail("Invalid terrain patch fields.")
        edit(content, "terrain.patch", row)
    return content["heightfield"]


def terrain_source(source):
    if not fields(source, {"origin_cm", "quads", "cell_cm", "base_cm", "patches"},
                  {"heightmap_r16", "manual_heightmap_r16", "material_path"}) or not isinstance(source["patches"], list):
        fail("Invalid source grid, anchor or patch list.")
    return checked_terrain(canonical(source))


def same_grid(before, after):
    keys = ("origin_cm", "quads", "cell_cm", "material_path")
    return all(before.get(key) == after.get(key) for key in keys)


def changed_region(before, after):
    stride = before["quads"][0] + 1
    old, new = heights(canonical(before)), heights(canonical(after))
    changed = [divmod(i, stride) for i, (a, b) in enumerate(zip(old, new)) if a != b]
    if not changed:
        return {"changed_samples": 0, "sample_bounds": None}
    ys, xs = zip(*changed)
    return {"changed_samples": len(changed), "sample_bounds": [min(xs), min(ys), max(xs), max(ys)]}


def sample(source, xy_cm):
    from .blockout import BlockoutError, canonical, vector

    if source is None or not vector(xy_cm, 2, -2000000, 2000000):
        raise BlockoutError("INVALID_HEIGHTFIELD", "Expected a heightfield and two finite world coordinates.")
    ox, oy, oz = source["origin_cm"]
    cell = source["cell_cm"]
    x, y = (xy_cm[0] - ox) / cell, (xy_cm[1] - oy) / cell
    qw, qh = source["quads"]
    if not (0 <= x <= qw and 0 <= y <= qh):
        raise BlockoutError("INVALID_HEIGHTFIELD", "The world coordinates are outside the heightfield.")
    ix, iy = min(qw - 1, math.floor(x)), min(qh - 1, math.floor(y))
    dx, dy = x - ix, y - iy
    stride = qw + 1
    grid = visible_heights(canonical(source))
    index = iy * stride + ix
    a, b = grid[index:index + 2]
    c, d = grid[index + stride:index + stride + 2]
    south, north = a + (b - a) * dx, c + (d - c) * dx
    gx = ((b - a) * (1 - dy) + (d - c) * dy) / cell
    gy = (north - south) / cell
    length = math.hypot(gx, gy, 1)
    return {"source": "heightfield_bilinear_source", "xy_cm": xy_cm,
            "height_cm": oz + south + (north - south) * dy - HEIGHT_ZERO,
            "normal": [-gx / length, -gy / length, 1 / length],
            "slope_deg": math.degrees(math.atan(math.hypot(gx, gy)))}


def ground_sampler(source):
    if not source:
        return lambda p:None
    ox,oy,oz=source['origin_cm']; w,h=source['quads']; cell=source['cell_cm']
    stride=w+1; grid=visible_heights(canonical(source))
    def at(p):
        x,y=(p[0]-ox)/cell,(p[1]-oy)/cell
        if not(0<=x<=w and 0<=y<=h):
            return None
        ix,iy=min(w-1,math.floor(x)),min(h-1,math.floor(y))
        dx,dy=x-ix,y-iy; i=iy*stride+ix
        a,b,c,d=grid[i],grid[i+1],grid[i+stride],grid[i+stride+1]
        # Match the split grid triangles used by the Landscape surface.
        value=a+dx*(b-a)+dy*(d-b) if dx>=dy else a+dy*(c-a)+dx*(d-c)
        # The alternative diagonal can differ at excavation edges. Return its conservative upper bound too.
        other=a+dx*(b-a)+dy*(c-a) if dx+dy<=1 else d+(1-dx)*(c-d)+(1-dy)*(b-d)
        return max(value,other)+oz-HEIGHT_ZERO
    return at
