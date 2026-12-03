"""Compile a compact landscape plan into integer heights and graded road geometry."""

import heapq
import math
import random

from ..blockout import ASSET_PATH, SLUG, BlockoutError, bounded, fields, vector


HEIGHT_ZERO = 32768
SECTION_QUADS = 63
ROAD_LIFT_CM = 18
ROAD_SKIRT_CM = 30
NEIGHBORS = ((1, 0), (0, 1), (-1, 0), (0, -1), (1, 1), (-1, 1), (-1, -1), (1, -1))


def validate_terrain(spec):
    def fail(message, ident=None):
        raise BlockoutError("INVALID_TERRAIN_PLAN", message, ident)

    required = {"origin_cm", "quads", "cell_cm", "seed", "elevation_cm", "noise_cm", "camps", "roads"}
    if not fields(spec, required, {"material", "avoid_cells"}):
        fail("Expected terrain origin_cm, quads, cell_cm, seed, elevation_cm, noise_cm, camps and roads.")
    if not vector(spec["origin_cm"], 3, -1000000, 1000000) or not all(type(v) is int for v in spec["origin_cm"]):
        fail("origin_cm must contain three integer world coordinates.")
    if not vector(spec["quads"], 2, 63, 252) or any(
        type(q) is not int or q % SECTION_QUADS for q in spec["quads"]
    ):
        fail("quads must contain two multiples of 63 between 63 and 252.")
    qw, qh = spec["quads"]
    ox, oy, oz = spec["origin_cm"]
    cell = spec["cell_cm"]
    if type(cell) is not int or not 100 <= cell <= 1000:
        fail("cell_cm must be an integer between 100 and 1000.")
    if not -1000000 <= ox + qw * cell <= 1000000 or not -1000000 <= oy + qh * cell <= 1000000:
        fail("Terrain bounds exceed the supported coordinates.")
    if type(spec["seed"]) is not int or not 0 <= spec["seed"] < 2**32:
        fail("seed must be an unsigned 32-bit integer.")
    if not bounded(spec["noise_cm"], 0, 4000) or not vector(spec["elevation_cm"], 2, oz - 30000, oz + 30000):
        fail("Invalid elevation_cm or noise_cm.")
    if spec["elevation_cm"][0] > spec["elevation_cm"][1]:
        fail("elevation_cm must be ordered from southwest to northeast.")
    material = spec.get("material")
    if "material" in spec and not (isinstance(material, str) and len(material) <= 240 and ASSET_PATH.fullmatch(material)):
        fail("material must be a UE material package path.")
    avoids = spec.get("avoid_cells", [])
    if not isinstance(avoids, list) or len(avoids) > 16:
        fail("avoid_cells allows up to 16 rectangles.")
    for rect in avoids:
        if not (isinstance(rect, list) and len(rect) == 4 and all(type(v) is int for v in rect)
                and 0 <= rect[0] <= rect[2] <= qw and 0 <= rect[1] <= rect[3] <= qh):
            fail("avoid_cells entries must be inclusive rectangles [min_x,min_y,max_x,max_y] inside the grid.")

    if not isinstance(spec["camps"], list) or len(spec["camps"]) > 12:
        fail("camps allows up to 12 plateaus.")
    camps = {}
    for camp in spec["camps"]:
        if not fields(camp, {"id", "cell", "elevation_cm", "radius_cm", "blend_cm"}):
            fail("Invalid camp fields.")
        ident = camp["id"]
        if not isinstance(ident, str) or not SLUG.fullmatch(ident) or ident in camps:
            fail("Camp IDs must be unique lowercase ASCII slugs.")
        if not vector(camp["cell"], 2, 0, 252) or not all(type(v) is int for v in camp["cell"]):
            fail("Camp cell must contain integer grid coordinates.", ident)
        if type(camp["elevation_cm"]) is not int or not oz - 30000 <= camp["elevation_cm"] <= oz + 30000:
            fail("Camp elevation must be an integer within 30000 cm of origin Z.", ident)
        if not bounded(camp["radius_cm"], 2 * cell, 20000) or not bounded(camp["blend_cm"], cell, 20000):
            fail("Camp radius must be at least two cells and blend at least one.", ident)
        x, y = camp["cell"]
        bound = camp["radius_cm"] + camp["blend_cm"]
        if min(x, y, qw - x, qh - y) * cell < bound:
            fail("Camp influence extends beyond the landscape.", ident)
        for existing in camps.values():
            if math.dist(camp["cell"], existing["cell"]) * cell <= bound + existing["radius_cm"] + existing["blend_cm"]:
                fail(f"Camp influence overlaps {existing['id']}.", ident)
        camps[ident] = camp

    if not isinstance(spec["roads"], list) or len(spec["roads"]) > 16:
        fail("roads allows up to 16 roads.")
    road_ids = set()
    connections = set()
    for road in spec["roads"]:
        if not fields(road, {"id", "from", "to", "width_cm", "max_grade", "blend_cm"}, {"cut_fill_cm"}):
            fail("Invalid road fields.")
        ident = road["id"]
        if not isinstance(ident, str) or not SLUG.fullmatch(ident) or ident in road_ids:
            fail("Road IDs must be unique lowercase ASCII slugs.")
        start, end = road["from"], road["to"]
        if not isinstance(start, str) or not isinstance(end, str) or start == end or start not in camps or end not in camps:
            fail("Road endpoints must name two different camps.", ident)
        edge = frozenset((start, end))
        if edge in connections:
            fail("The camp pair already has a road.", ident)
        if not bounded(road["width_cm"], 200, 2000) or not bounded(road["blend_cm"], cell, 8000):
            fail("Road width must be 200–2000 cm and blend at least one cell.", ident)
        if not bounded(road["max_grade"], 0.01, 0.5):
            fail("max_grade must be a ratio between 0.01 and 0.5.", ident)
        if not bounded(road.get("cut_fill_cm", 250), 0, 1500):
            fail("cut_fill_cm must be between 0 and 1500.", ident)
        road_ids.add(ident)
        connections.add(edge)


def smoothstep(t):
    return t * t * (3 - 2 * t)


def lerp(a, b, t):
    return a + (b - a) * t


def noise_grid(rng, qw, qh, period):
    lattice = [[rng.uniform(-1, 1) for _ in range(qw // period + 2)] for _ in range(qh // period + 2)]
    for y in range(qh + 1):
        j, remainder_y = divmod(y, period)
        ty = smoothstep(remainder_y / period)
        for x in range(qw + 1):
            i, remainder_x = divmod(x, period)
            tx = smoothstep(remainder_x / period)
            yield lerp(lerp(lattice[j][i], lattice[j][i + 1], tx),
                       lerp(lattice[j + 1][i], lattice[j + 1][i + 1], tx), ty)


def base_heights(spec):
    qw, qh = spec["quads"]
    stride = qw + 1
    cell = spec["cell_cm"]
    low, high = spec["elevation_cm"]
    rng = random.Random(spec["seed"])
    coarse = noise_grid(rng, qw, qh, 42)
    detail = noise_grid(rng, qw, qh, 18)
    heights = [
        lerp(low, high, (index % stride / qw + index // stride / qh) / 2)
        + spec["noise_cm"] * (0.8 * broad + 0.2 * fine)
        for index, (broad, fine) in enumerate(zip(coarse, detail))
    ]
    camp_cores = set()
    for camp in spec["camps"]:
        cx, cy = camp["cell"]
        radius, blend = camp["radius_cm"] / cell, camp["blend_cm"] / cell
        edge = math.ceil(radius + blend)
        for y in range(cy - edge, cy + edge + 1):
            for x in range(cx - edge, cx + edge + 1):
                length = math.hypot(x - cx, y - cy)
                if length >= radius + blend:
                    continue
                index = y * stride + x
                weight = smoothstep(max(0, length - radius) / blend)
                heights[index] = lerp(camp["elevation_cm"], heights[index], weight)
                if length <= radius:
                    camp_cores.add(index)
    return [round(z) for z in heights], camp_cores


def terrain_height(heights, quads, x, y):
    """Interpolate heights at a fractional grid coordinate."""
    qw, qh = quads
    ix, iy = min(math.floor(x), qw - 1), min(math.floor(y), qh - 1)
    fx, fy = x - ix, y - iy
    i = iy * (qw + 1) + ix
    return lerp(lerp(heights[i], heights[i + 1], fx),
                lerp(heights[i + qw + 1], heights[i + qw + 2], fx), fy)


def road_domain(spec, camps, road):
    qw, qh = spec["quads"]
    cell = spec["cell_cm"]
    # Keep road grading clear of exclusions, unrelated camps and the Landscape edge.
    border = (road["width_cm"] / 2 + road["blend_cm"] + cell) / cell
    avoid = spec.get("avoid_cells", [])
    other_camps = [camp for ident, camp in camps.items() if ident not in (road["from"], road["to"])]

    def allowed(x, y):
        return (
            border <= x <= qw - border and border <= y <= qh - border
            and all(not (a - border <= x <= c + border and b - border <= y <= d + border) for a, b, c, d in avoid)
            and all(math.hypot(x - camp["cell"][0], y - camp["cell"][1])
                    > (camp["radius_cm"] + camp["blend_cm"]) / cell + border for camp in other_camps)
        )

    return allowed


def search_grid(start, end, size, heights, cell, limit, allowed, ident):
    stride = size[0] + 1
    if not (allowed(*start) and allowed(*end)):
        raise BlockoutError("ROAD_INFEASIBLE", "A road endpoint is inside its exclusion margin.", ident)
    queue = [(math.dist(start, end), 0.0, start)]
    distances = {start: 0.0}
    parents = {}
    while queue:
        _, cost, node = heapq.heappop(queue)
        if cost != distances[node]:
            continue
        if node == end:
            path = [end]
            while path[-1] != start:
                path.append(parents[path[-1]])
            return path[::-1]
        x, y = node
        z = heights[y * stride + x]
        for dx, dy in NEIGHBORS:
            nxt = x + dx, y + dy
            if not allowed(*nxt) or (dx and dy and not (allowed(x + dx, y) and allowed(x, y + dy))):
                continue
            distance = math.hypot(dx, dy)
            grade = abs(heights[nxt[1] * stride + nxt[0]] - z) / (distance * cell)
            if grade > limit:
                continue
            score = cost + distance * (1 + grade * 2)
            if score < distances.get(nxt, math.inf):
                distances[nxt] = score
                parents[nxt] = node
                heapq.heappush(queue, (score + math.dist(nxt, end), score, nxt))
    raise BlockoutError("ROAD_INFEASIBLE", "No route meets grade and exclusion constraints.", ident)


def segment_samples(start, end, spacing):
    steps = max(1, math.ceil(math.dist(start[:2], end[:2]) / spacing))
    for i in range(steps + 1):
        yield tuple(lerp(a, b, i / steps) for a, b in zip(start, end))


def smooth_route(nodes, allowed, heights, quads, cell, limit):
    def segment(a, b):
        points = list(segment_samples(a, b, 0.5))
        if not all(allowed(*point) for point in points):
            return None
        z = [terrain_height(heights, quads, *point) for point in points]
        step = math.dist(a, b) * cell / (len(points) - 1)
        if any(abs(v - u) > limit * step for u, v in zip(z, z[1:])):
            return None
        return [(x, y, elevation) for (x, y), elevation in zip(points, z)]

    smooth = []
    start = 0
    while start < len(nodes) - 1:
        for end in range(min(start + 35, len(nodes) - 1), start, -1):
            section = segment(nodes[start], nodes[end])
            if section:
                smooth.extend(section[:-1])
                break
        else:
            # A native heightfield has a piecewise planar surface. Diagonal lattice
            # edges can cross the alternate triangle; keep the legal endpoint grade.
            end = start + 1
            x, y = nodes[start]
            smooth.append((x, y, terrain_height(heights, quads, x, y)))
        start = end
    x, y = nodes[-1]
    return smooth + [(x, y, terrain_height(heights, quads, x, y))]


def grade_profile(grid, span, limit, road, camps):
    """Project the sampled elevations into feasible cut/fill and grade intervals."""
    budget = road.get("cut_fill_cm", 250)
    starts = camps[road["from"]]
    ends = camps[road["to"]]
    intervals, rises = [], []
    for i, point in enumerate(grid):
        x, y, z = point
        low, high = z - budget, z + budget
        for camp in (starts, ends):
            if math.dist((x, y), camp["cell"]) * span <= camp["radius_cm"] - span:
                low = high = camp["elevation_cm"]
        if i:
            rise = math.dist(grid[i - 1][:2], point[:2]) * span * limit
            rises.append(rise)
            low, high = max(low, intervals[-1][0] - rise), min(high, intervals[-1][1] + rise)
        if low > high:
            return None
        intervals.append((low, high))

    profile = [intervals[-1][0]]
    for i in range(len(grid) - 2, -1, -1):
        low = max(intervals[i][0], profile[-1] - rises[i])
        high = min(intervals[i][1], profile[-1] + rises[i])
        profile.append(max(low, min(high, grid[i][2])))
    return profile[::-1]


def ribbon_offsets(points, width_cm, ident):
    directions = []
    for a, b in zip(points, points[1:]):
        length = math.dist(a[:2], b[:2])
        directions.append(((b[0] - a[0]) / length, (b[1] - a[1]) / length))
    normals = [(-dy, dx) for dx, dy in directions]
    offsets = []
    for index in range(len(points)):
        a = normals[max(0, index - 1)]
        b = normals[min(index, len(normals) - 1)]
        scale = 1 + a[0] * b[0] + a[1] * b[1]
        if scale < 0.35:
            raise BlockoutError("ROAD_INFEASIBLE", "A turn doubles back within the road width.", ident)
        offsets.append(((a[0] + b[0]) * width_cm / (2 * scale), (a[1] + b[1]) * width_cm / (2 * scale)))
    for index, (dx, dy) in enumerate(directions):
        ax, ay = offsets[index]
        bx, by = offsets[index + 1]
        if math.dist(points[index][:2], points[index + 1][:2]) <= abs(dx * (bx - ax) + dy * (by - ay)):
            raise BlockoutError("ROAD_INFEASIBLE", "A turn is too tight for the requested road width.", ident)
    return offsets


def road_centerline(spec, camps, road, heights):
    limit = road["max_grade"] - min(0.003, road["max_grade"] / 8)
    cell = spec["cell_cm"]
    quads = spec["quads"]
    allowed = road_domain(spec, camps, road)
    start, end = (tuple(camps[road[k]]["cell"]) for k in ("from", "to"))
    profile = None
    for search_limit in (min(0.65, limit + 0.13), limit):
        nodes = search_grid(start, end, quads, heights, cell, search_limit, allowed, road["id"])
        grid = smooth_route(nodes, allowed, heights, quads, cell, search_limit)
        profile = grade_profile(grid, cell, limit, road, camps)
        if profile is not None:
            break
    if profile is None or len(grid) > 4096:
        raise BlockoutError("ROAD_INFEASIBLE", "No road profile meets grade and cut/fill limits.", road["id"])
    ox, oy, _ = spec["origin_cm"]
    points = [(x * cell + ox, y * cell + oy, z + ROAD_LIFT_CM) for (x, y, _), z in zip(grid, profile)]
    ribbon_offsets(points, road["width_cm"], road["id"])
    grades = [abs(b[2] - a[2]) / math.dist(a[:2], b[:2]) for a, b in zip(points, points[1:])]
    measured = max(grades)
    if measured > road["max_grade"]:
        raise BlockoutError("ROAD_INFEASIBLE", "Road smoothing exceeded its maximum road grade.", road["id"])
    return {
        "id": road["id"], "from": road["from"], "to": road["to"],
        "width_cm": road["width_cm"], "blend_cm": road["blend_cm"],
        "max_grade": road["max_grade"], "actual_max_grade": measured,
        "peak_cut_fill_cm": round(max(abs(node[2] - z) for node, z in zip(grid, profile)), 2),
        "length_cm": sum(math.dist(a[:2], b[:2]) for a, b in zip(points, points[1:])),
        "points": points,
    }


def grade_terrain(spec, heights, camp_cores, roads):
    qw, qh = spec["quads"]
    ox, oy, _ = spec["origin_cm"]
    cell = spec["cell_cm"]
    result = heights[:]
    closest = {}
    for road in roads.values():
        # An extra cell of graded shoulder keeps the ribbon clear of coarse heightfield triangles.
        shoulder = road["width_cm"] / 2 + cell
        reach = shoulder + road["blend_cm"]
        for a, b in zip(road["points"], road["points"][1:]):
            dx, dy = b[0] - a[0], b[1] - a[1]
            x0, x1 = sorted((a[0], b[0]))
            y0, y1 = sorted((a[1], b[1]))
            xs = range(max(0, math.ceil((x0 - reach - ox) / cell)), min(qw, math.floor((x1 + reach - ox) / cell)) + 1)
            ys = range(max(0, math.ceil((y0 - reach - oy) / cell)), min(qh, math.floor((y1 + reach - oy) / cell)) + 1)
            denom = dx * dx + dy * dy
            for y in ys:
                py = oy + y * cell - a[1]
                for x in xs:
                    index = y * (qw + 1) + x
                    if index in camp_cores:
                        continue
                    px = ox + x * cell - a[0]
                    t = min(1.0, max(0.0, (px * dx + py * dy) / denom))
                    distance = math.hypot(px - t * dx, py - t * dy)
                    if distance >= reach or distance >= closest.get(index, math.inf):
                        continue
                    closest[index] = distance
                    weight = smoothstep(max(0, distance - shoulder) / road["blend_cm"])
                    result[index] = round(lerp(lerp(a[2], b[2], t) - ROAD_LIFT_CM, heights[index], weight))
    return result


def solve_terrain(spec):
    validate_terrain(spec)
    heights, camp_cores = base_heights(spec)
    camps = {camp["id"]: camp for camp in spec["camps"]}
    roads = {road["id"]: road_centerline(spec, camps, road, heights)
             for road in sorted(spec["roads"], key=lambda road: road["id"])}
    final = grade_terrain(spec, heights, camp_cores, roads)
    ox, oy, oz = spec["origin_cm"]
    cell = spec["cell_cm"]
    raw = [height - oz + HEIGHT_ZERO for height in final]
    if min(raw) < 0 or max(raw) > 65535:
        raise BlockoutError("HEIGHT_OUT_OF_RANGE", "Terrain heights exceed the native 16-bit range at origin Z.")
    points = {}
    for ident, camp in camps.items():
        x, y = camp["cell"]
        i = y * (spec["quads"][0] + 1) + x
        points[ident] = (ox + x * cell, oy + y * cell, final[i])

    return {"quads": spec["quads"], "origin_cm": spec["origin_cm"], "cell_cm": cell,
            "material": spec.get("material"), "heights": raw, "camps": points, "roads": roads}


def terrain_changes(old, new):
    if old is not None and any(old[key] != new[key] for key in ("quads", "origin_cm", "cell_cm", "material")):
        raise BlockoutError("UNSUPPORTED_CAPABILITY", "Changing native grid, transform or terrain material requires a new plan.")
    changes = {key: [] for key in ("create", "rebuild", "remove", "unchanged")}
    before = old["roads"] if old else {}
    after = new["roads"]
    for ident in sorted(before.keys() | after.keys()):
        if ident not in before:
            action = "create"
        elif ident not in after:
            action = "remove"
        elif any(before[ident][field] != after[ident][field] for field in ("points", "width_cm")):
            action = "rebuild"
        else:
            action = "unchanged"
        changes[action].append(ident)
    samples = len(new["heights"])
    changed = sum(a != b for a, b in zip(old["heights"], new["heights"])) if old else samples
    return {"samples": samples, "changed_samples": changed, "roads": changes}


def solve_transition(previous, plan):
    current_spec = plan.get("terrain")
    previous_spec = previous.get("terrain") if previous else None
    if previous and (previous_spec is None) != (current_spec is None):
        raise BlockoutError("UNSUPPORTED_CAPABILITY", "Adding or removing Landscape on an existing series requires a new plan.")
    if current_spec is None:
        return None, None
    return solve_terrain(previous_spec) if previous_spec else None, solve_terrain(current_spec)


def summarize_terrain(old, solved, details=False):
    changes = terrain_changes(old, solved)
    roads = {}
    for ident, road in solved["roads"].items():
        roads[ident] = {key: road[key] for key in ("from", "to", "width_cm", "max_grade", "peak_cut_fill_cm")}
        roads[ident]["actual_max_grade"] = round(road["actual_max_grade"], 6)
        roads[ident]["length_cm"] = round(road["length_cm"])
        if details:
            roads[ident]["points_cm"] = road["points"]
    return {**changes, "camp_centers_cm": solved["camps"], "road_metrics": roads}
