"""Parametric sweep and bicubic patch evaluators. Lengths are centimetres."""

import math
from itertools import pairwise

from .blockout import (BlockoutError, bounded, check_holes, check_outline, cross as turn,
                       edges, fields, outline_area, vector)
from .mesh_data import checked_shell


def fail(message, code="INVALID_SHAPE"):
    raise BlockoutError(code, message)


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def unit(a):
    length = math.hypot(*a)
    if length <= 1e-8:
        fail("Degenerate direction, path frame or patch normal.")
    return tuple(x / length for x in a)


def mesh(vertices, triangles):
    return {"kind": "mesh", "vertices_cm": [list(point) for point in vertices], "triangles": triangles}


def _finish(shape, vertices, faces):
    # Build CCW outward surfaces, then use UE's clockwise winding throughout.
    result = mesh(vertices, [[a, c, b] for a, b, c in faces])
    try:
        shells = checked_shell(result["vertices_cm"], result["triangles"])
    except ValueError as exc:
        fail(f"{shape['kind']} generated an invalid shell: {exc}")
    if len(shells) != 1 or shells[0][1] >= 0:
        fail(f"{shape['kind']} must form a single shell with outward UE winding.")
    if "normal_angle_deg" in shape:
        if not bounded(shape["normal_angle_deg"], 1, 175):
            fail("normal_angle_deg must be between 1 and 175.")
        result["normal_angle_deg"] = shape["normal_angle_deg"]
    return result


def frames(path, first_axis=None):
    """Parallel transport, preserving the original tube orientation by default."""
    segments = [sub(b, a) for a, b in pairwise(path)]
    if any(math.fsum(x * y for x, y in zip(a, b)) < -8 * math.ulp(math.hypot(*a) * math.hypot(*b))
           for a, b in pairwise(segments)):
        fail("Path turns above 90 degrees require a separate joint.")
    directions = [unit(segment) for segment in segments]
    tangents = directions[:1] + [unit(tuple(x + y for x, y in zip(a, b)))
                                  for a, b in pairwise(directions)] + directions[-1:]
    if first_axis is None:
        axes = [(1, 0, 0), (0, 1, 0), (0, 0, 1)]
        axis = min(axes, key=lambda a: abs(dot(a, tangents[0])))
        normal = unit(cross(tangents[0], axis))
    else:
        along = dot(first_axis, tangents[0])
        normal = unit(tuple(x - along * t for x, t in zip(first_axis, tangents[0])))
    previous = None
    for point, tangent in zip(path, tangents):
        if previous is not None:
            axis = cross(previous, tangent)
            correction = cross(axis, normal)
            correction2 = cross(axis, correction)
            factor = 1 / (1 + dot(previous, tangent))
            normal = unit(tuple(n + c + v * factor for n, c, v in zip(normal, correction, correction2)))
        previous = tangent
        yield point, normal, cross(tangent, normal)


def _fillets(specs, count):
    if not isinstance(specs, list) or len(specs) > count:
        fail("Use at most one fillet per profile corner.")
    by_corner = {}
    for item in specs:
        if not fields(item, {"index", "radius_cm", "segments"}):
            fail("Fillets require index, radius_cm and segments.")
        i, n, r = item["index"], item["segments"], item["radius_cm"]
        if (type(i) is not int or not 0 <= i < count or i in by_corner or
                type(n) is not int or not 1 <= n <= 32 or not bounded(r, .05, 100000)):
            fail("Use a unique valid corner index, radius >= 0.05 cm and 1 to 32 fillet segments.")
        by_corner[i] = (r, n)
    if count + sum(n for _, n in by_corner.values()) > 192:
        fail("The rounded profile exceeds 192 points.", "BUDGET_EXCEEDED")
    return by_corner


def _round_corners(loop, specs):
    """Tangent circular arcs at selected corners, before the inner offset."""
    if not specs:
        return loop
    result, trims = [], [0.] * len(loop)
    for i, p in enumerate(loop):
        if i not in specs:
            result.append(p)
            continue
        r, n = specs[i]
        a, b = unit(sub(p, loop[i-1])), unit(sub(loop[(i+1) % len(loop)], p))
        angle = math.atan2(a[0]*b[1] - a[1]*b[0], dot(a, b))
        trims[i] = r * math.tan(abs(angle) / 2)
        signed = math.copysign(r, angle)
        cx = p[0] - trims[i]*a[0] - signed*a[1]
        cy = p[1] - trims[i]*a[1] + signed*a[0]
        start = math.atan2(-signed*a[0], signed*a[1])
        result.extend([[cx + r*math.cos(start + angle*k/n), cy + r*math.sin(start + angle*k/n)]
                       for k in range(n + 1)])
    if any(math.dist(loop[i-1], p) - trims[i-1] - trims[i] < .05 for i, p in enumerate(loop)):
        fail("Fillet tangency consumes a neighbouring edge. Reduce its radius.")
    if not check_outline(result):
        fail("Fillet produced a crossing, degenerate or too short edge.")
    return result


def _inset(loop, wall):
    """Intersect consecutive offset edge lines, keeping one inner point per outer point."""
    normals = [unit((a[1] - b[1], b[0] - a[0])) for a, b in edges(loop)]
    inner = []
    for i, p in enumerate(loop):
        left, right = normals[i-1], normals[i]
        denom = 1 + dot(left, right)
        if denom < 1e-8:
            fail("Shell corner has no stable offset.")
        inner.append([x + wall*(a + b)/denom for x, a, b in zip(p, left, right)])
    if (any(dot(sub(b, a), sub(d, c)) <= 0 for (a, b), (c, d) in zip(edges(loop), edges(inner)))
            or not check_holes(loop, [inner])):
        fail("wall_cm collapses an edge or intersects the profile. Reduce the wall or widen the section.")
    return inner


def _cap(loop, ring):
    """Clip ears in the section plane, including for concave profiles."""
    todo = list(range(len(loop)))
    while len(todo) > 3:
        for i, b in enumerate(todo):
            a, c = todo[i-1], todo[(i+1) % len(todo)]
            triangle = (a, b, c)
            if turn(loop[a], loop[b], loop[c]) <= 1e-6:
                continue
            if any(j not in triangle and all(turn(loop[u], loop[v], loop[j]) >= -1e-9
                                            for u, v in ((a, b), (b, c), (c, a))) for j in todo):
                continue
            yield [ring[j] for j in triangle]
            todo.pop(i)
            break
        else:
            fail("No non-degenerate triangulation for the sweep end cap.")
    yield [ring[j] for j in todo]


def _quad(faces, a, b, c, d):
    faces.extend(((a, b, c), (a, c, d)))


def profile_sweep(shape):
    if not fields(shape, {"kind", "path_cm", "profiles_cm"},
                  {"first_axis", "wall_cm", "fillets", "normal_angle_deg"}):
        fail("Provide path_cm and profiles_cm for a profile sweep.")
    path, profiles = shape["path_cm"], shape["profiles_cm"]
    if (not isinstance(path, list) or not 2 <= len(path) <= 64
            or not all(vector(p, 3, -90000, 90000) for p in path)
            or any(math.dist(a, b) < .05 for a, b in pairwise(path))):
        fail("Use 2 to 64 path points with at least 0.05 cm spacing.")
    if (not isinstance(profiles, list) or len(profiles) not in (1, len(path))
            or not all(check_outline(p) for p in profiles)
            or any(len(p) != len(profiles[0]) or outline_area(p)*outline_area(profiles[0]) <= 0 for p in profiles)):
        fail("Supply one simple profile or one per path point. Match vertex counts, indices and winding.")
    if "first_axis" in shape and not vector(shape["first_axis"], 3, -100000, 100000):
        fail("first_axis must be a non-parallel 3D vector.")
    if "wall_cm" in shape and not bounded(shape["wall_cm"], .05, 100000):
        fail("wall_cm must be at least 0.05 cm.")
    specs = _fillets(shape.get("fillets", []), len(profiles[0]))
    wall = shape.get("wall_cm")
    sections = []
    for profile in profiles:
        outer = _round_corners(profile, specs)
        if outline_area(outer) < 0:
            outer = outer[::-1]
        sections.append([outer, _inset(outer, wall)] if wall else [outer])
    if len(sections) == 1:
        sections *= len(path)
    vertices, faces, rings = [], [], []
    for (p, x, y), section in zip(frames(path, shape.get("first_axis")), sections):
        station = []
        for loop in section:
            station.append(list(range(len(vertices), len(vertices) + len(loop))))
            vertices.extend([[o + u*s + v*t for o, s, t in zip(p, x, y)] for u, v in loop])
        rings.append(station)

    for k, (low, high) in enumerate(pairwise(rings)):
        step = sub(path[k+1], path[k])
        for layer, (a, b) in enumerate(zip(low, high)):
            for i in range(len(a)):
                if dot(step, sub(vertices[b[i]], vertices[a[i]])) <= 0:
                    fail(f"Sweep folds back between stations {k} and {k+1}. Adjust bend radius or profile.")
                if layer == 0:
                    _quad(faces, a[i-1], a[i], b[i], b[i-1])
                else:
                    # Reverse winding, keeping the SAME diagonal on both skins.
                    # Opposite diagonals can cross on a thin, twisting section.
                    _quad(faces, a[i-1], b[i-1], b[i], a[i])
    if wall:
        for k in (0, -1):
            outer, inner = rings[k]
            for i in range(len(outer)):
                a, b = (i, i-1) if k == 0 else (i-1, i)
                _quad(faces, outer[a], outer[b], inner[b], inner[a])
    else:
        faces.extend(t[::-1] for t in _cap(sections[0][0], rings[0][0]))
        faces.extend(_cap(sections[-1][0], rings[-1][0]))
    return _finish(shape, vertices, faces)


def _basis(t):
    s = 1 - t
    return (s**3, 3*s*s*t, 3*s*t*t, t**3), (-3*s*s, 3*s*(s-2*t), 3*t*(2*s-t), 3*t*t)


def _bisect(net):
    """Split all rows halfway by de Casteljau, transposing for the next axis."""
    halves = ([], [])
    for row in net:
        left, right = [row[0]], [row[-1]]
        while len(row) > 1:
            row = [tuple((a+b)*.5 for a, b in zip(p, q)) for p, q in pairwise(row)]
            left.append(row[0])
            right.append(row[-1])
        halves[0].append(left)
        halves[1].append(right[::-1])
    return (tuple(zip(*half)) for half in halves)


def _check_derivatives(net, depth=0):
    # Each partial derivative is a convex combination of directional control
    # differences. If all their cross products face a common hemisphere, the
    # normal cannot vanish inside this patch, even between very coarse samples.
    du = [sub(q, p) for row in net for p, q in pairwise(row)]
    dv = [sub(q, p) for col in zip(*net) for p, q in pairwise(col)]
    ref = unit(cross(du[0], dv[0]))
    if all(dot(cross(x, y), ref) > 1.e-10 for x in du for y in dv):
        return
    if depth >= 7:
        fail("Cannot certify a regular patch normal. Check the control grid for folds or singularities.")
    for half in _bisect(net):
        for quarter in _bisect(half):
            _check_derivatives(quarter, depth+1)


def _sample(net, u, v):
    # Rows are constant v. U cross V points out of the front face.
    bu, du = _basis(u)
    bv, dv = _basis(v)

    def blend(x, y):
        return tuple(sum(a*b*p[k] for b, row in zip(y, net) for a, p in zip(x, row)) for k in range(3))

    return blend(bu, bv), unit(cross(blend(du, bv), blend(bu, dv)))


def _cut_grid(cuts, segments, thickness):
    if not isinstance(cuts, list) or len(cuts) > 12:
        fail("A patch supports up to 12 separate cuts.")
    us, vs = ({i / n for i in range(n + 1)} for n in segments)
    regions = []
    for cut in cuts:
        if not fields(cut, {"kind", "uv_bounds"}, {"depth_cm"}) or not vector(cut["uv_bounds"], 4, 0, 1):
            fail("Use a cut kind and uv_bounds [u0,v0,u1,v1].")
        u0, v0, u1, v1 = cut["uv_bounds"]
        if not (0 < u0 < u1 < 1 and 0 < v0 < v1 < 1):
            fail("Each cut must lie strictly inside the patch.")
        if any(not (u1 < a or b < u0 or v1 < c or d < v0) for a, b, c, d, _ in regions):
            fail("Patch cuts must not touch or overlap.")
        if cut["kind"] == "hole" and "depth_cm" not in cut:
            depth = thickness
        elif cut["kind"] == "recess" and bounded(cut.get("depth_cm"), .05, thickness - .05 + math.ulp(thickness)):
            depth = cut["depth_cm"]
        else:
            fail("Use hole without depth_cm or recess with depth and remaining thickness >= 0.05 cm.")
        regions.append((u0, u1, v0, v1, depth))
        us.update((u0, u1))
        vs.update((v0, v1))
    # Insert exact parameter boundaries rather than rounding or dropping a small cut.
    us, vs = sorted(us), sorted(vs)
    depths = {}
    for j, (v, w) in enumerate(pairwise(vs)):
        for i, (u, t) in enumerate(pairwise(us)):
            depths[i, j] = next((h for a, b, c, d, h in regions if a <= u < t <= b and c <= v < w <= d), 0.)
    return us, vs, depths


def bezier_patch(shape):
    if not fields(shape, {"kind", "control_points_cm", "segments", "thickness_cm"}, {"cuts", "normal_angle_deg"}):
        fail("Provide control_points_cm, segments and thickness_cm for a Bezier patch.")
    net, segments, thickness = shape["control_points_cm"], shape["segments"], shape["thickness_cm"]
    if (not isinstance(net, list) or len(net) != 4 or
            not all(isinstance(row, list) and len(row) == 4 and
                    all(vector(p, 3, -100000, 100000) for p in row) for row in net)):
        fail("Use a 4 by 4 grid of 3D Bezier control points.")
    if not vector(segments, 2, 1, 64) or any(type(n) is not int for n in segments):
        fail("Use two integer segment counts from 1 to 64.")
    if not bounded(thickness, .05, 100000):
        fail("thickness_cm must be at least 0.05 cm.")
    us, vs, depths = _cut_grid(shape.get("cuts", []), segments, thickness)
    _check_derivatives(net)
    vertices, faces, samples, indices = [], [], {}, {}

    def vertex(key, depth):
        index = (key, depth)
        if index not in indices:
            if key not in samples:
                i, j = key
                samples[key] = _sample(net, us[i], vs[j])
            point, normal = samples[key]
            indices[index] = len(vertices)
            vertices.append([a - depth*b for a, b in zip(point, normal)])
        return indices[index]

    for (i, j), depth in depths.items():
        if depth == thickness:
            continue
        keys = [(i, j), (i+1, j), (i+1, j+1), (i, j+1)]
        front = [vertex(key, depth) for key in keys]
        back = [vertex(key, thickness) for key in keys]
        for layer in (front, back):
            for a, b, c in ((0, 1, 2), (0, 2, 3)):
                p, q, r = (vertices[layer[k]] for k in (a, b, c))
                normal = cross(sub(q, p), sub(r, p))
                if any(dot(normal, samples[keys[k]][1]) <= 0 for k in (a, b, c)):
                    fail(f"Patch folds at cell ({i},{j}). Check controls, offset and sampling.")
        _quad(faces, *front)
        _quad(faces, back[0], back[3], back[2], back[1])
        neighbours = ((i, j-1), (i+1, j), (i, j+1), (i-1, j))
        for a, neighbour in enumerate(neighbours):
            b = (a+1) % 4
            edge = sub(samples[keys[b]][0], samples[keys[a]][0])
            if dot(edge, sub(vertices[back[b]], vertices[back[a]])) <= 0:
                fail(f"thickness_cm reverses a patch edge at cell ({i},{j}).")
            other = depths.get(neighbour, thickness)
            if other > depth:
                _quad(faces, front[a], vertex(keys[a], other), vertex(keys[b], other), front[b])
    return _finish(shape, vertices, faces)
