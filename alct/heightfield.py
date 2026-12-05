"""Editable geometry-only source for a single ALCT-owned Landscape."""

from copy import deepcopy
from functools import lru_cache
import json
import math

from .blockout import canonical


HEIGHT_ZERO = 32768
GRID_SIZES = (63, 126, 189, 252)
PATCH_LIMIT = 128


def edit(content, kind, arguments):
    from .blockout import ASSET_PATH, BlockoutError, canonical, vector

    def fail(message):
        raise BlockoutError("INVALID_HEIGHTFIELD", message)

    source = content.get("heightfield")
    if kind == "terrain.create":
        if source is not None:
            fail("A document can contain one heightfield.")
        if not vector(arguments["origin_cm"], 3, -1000000, 1000000):
            fail("Invalid terrain origin_cm.")
        quads = arguments["quads"]
        if not isinstance(quads, list) or len(quads) != 2 or not all(
            type(size) is int and size in GRID_SIZES for size in quads
        ):
            fail("Both terrain quad counts must be 63, 126, 189 or 252.")
        if not vector([arguments["cell_cm"]], 1, 100, 1000):
            fail("Expected cell_cm from 100 to 1000.")
        if type(arguments["base_cm"]) is not int or not -32768 <= arguments["base_cm"] <= 32767:
            fail("Expected an integer base height from -32768 to 32767 cm.")
        if "material_path" in arguments:
            path = arguments["material_path"]
            if not isinstance(path, str) or len(path) > 240 or not ASSET_PATH.fullmatch(path):
                fail("Expected a UE Landscape material package path.")
        content["heightfield"] = {**deepcopy(arguments), "patches": []}
        return
    if source is None:
        fail("Create a heightfield before editing it.")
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
    result = [HEIGHT_ZERO + source["base_cm"]] * (width * length)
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
    grid = heights(canonical(source))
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
    stride=w+1; grid=heights(canonical(source))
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
