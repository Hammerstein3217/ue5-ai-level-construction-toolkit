"""Bounded deterministic evaluators for geometric source definitions."""

import math
from itertools import product

from .blockout import BlockoutError, bounded, check_outline, fields, vector
from .mesh_data import valid_shell


KINDS = {"section_frame", "revolve", "tube_sweep", "sdf", "radial_deform"}
ENGINE_VERSION = 1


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
        fail("A path frame is degenerate.")
    return tuple(x / length for x in a)


def mesh(vertices, triangles):
    if len(vertices) > 8192 or len(triangles) > 16384:
        fail("The generated mesh exceeds the vertex or triangle budget.", "BUDGET_EXCEEDED")
    return {"kind": "mesh", "vertices_cm": [list(point) for point in vertices], "triangles": triangles}


def tube(shape):
    if not fields(shape, {"kind", "path_cm", "outer_radius_cm", "inner_radius_cm", "sides"}):
        fail("Provide path_cm, outer_radius_cm, inner_radius_cm and sides.")
    path, outer, inner, sides = (shape[key] for key in ("path_cm", "outer_radius_cm", "inner_radius_cm", "sides"))
    if not isinstance(path, list) or not 2 <= len(path) <= 64 or not all(vector(p, 3, -90000, 90000) for p in path):
        fail("A tube path needs 2 to 64 finite points.")
    if not bounded(outer, 0.1, 1000) or not bounded(inner, 0.05, outer - 0.05) or type(sides) is not int or not 8 <= sides <= 48:
        fail("Invalid tube radii, wall thickness or side count.")
    if any(math.dist(a, b) <= 2 * outer for a, b in zip(path, path[1:])):
        fail("A tube segment is too short for the requested radius.")
    segments = [sub(b, a) for a, b in zip(path, path[1:])]
    # Check before normalization, allowing only roundoff at the right-angle boundary.
    if any(math.fsum(x * y for x, y in zip(a, b)) < -8 * math.ulp(math.hypot(*a) * math.hypot(*b))
           for a, b in zip(segments, segments[1:])):
        fail("Path turns above 90 degrees require a separate joint.")
    directions = [unit(segment) for segment in segments]
    tangents = directions[:1] + [unit(tuple(x + y for x, y in zip(a, b)))
                                  for a, b in zip(directions, directions[1:])] + directions[-1:]
    axes = [(1, 0, 0), (0, 1, 0), (0, 0, 1)]
    axis = min(axes, key=lambda a: abs(dot(a, tangents[0])))
    normal = unit(cross(tangents[0], axis))
    vertices, triangles = [], []
    for point, tangent in zip(path, tangents):
        # Rotate the previous frame by the shortest arc between tangents.
        if vertices:
            axis = cross(previous, tangent)
            correction = cross(axis, normal)
            correction2 = cross(axis, correction)
            factor = 1 / (1 + dot(previous, tangent))
            normal = unit(tuple(n + c + v * factor for n, c, v in zip(normal, correction, correction2)))
        previous = tangent
        binormal = cross(tangent, normal)
        for radius in (outer, inner):
            for i in range(sides):
                angle = math.tau * i / sides
                vertices.append(tuple(p + radius * (math.cos(angle) * n + math.sin(angle) * b)
                                      for p, n, b in zip(point, normal, binormal)))

    def quad(a, b, c, d):
        triangles.extend(([a, b, c], [a, c, d]))

    for level in range(len(path) - 1):
        a = 2 * sides * level
        b = a + 2 * sides
        for i in range(sides):
            j = (i + 1) % sides
            quad(a + i, b + i, b + j, a + j)
            quad(a + sides + j, b + sides + j, b + sides + i, a + sides + i)
    end = 2 * sides * (len(path) - 1)
    for i in range(sides):
        j = (i + 1) % sides
        quad(i, j, sides + j, sides + i)
        quad(end + j, end + i, end + sides + i, end + sides + j)
    return mesh(vertices, triangles)


def field(node, depth=0):
    if depth > 4 or not isinstance(node, dict):
        fail("An SDF tree may have at most five levels.")
    op = node.get("op")
    if op in ("sphere", "box"):
        size = "radius_cm" if op == "sphere" else "half_size_cm"
        if not fields(node, {"op", "center_cm", size}) or not vector(node["center_cm"], 3, -10000, 10000):
            fail("Invalid SDF primitive center or fields.")
        if op == "sphere" and bounded(node[size], 0.1, 10000):
            return lambda p: math.dist(p, node["center_cm"]) - node[size]
        if op == "box" and vector(node[size], 3, 0.1, 10000):
            def distance(p):
                q = [abs(a - b) - half for a, b, half in zip(p, node["center_cm"], node[size])]
                return math.hypot(*(max(x, 0) for x in q)) + min(max(q), 0)
            return distance
        fail("Invalid SDF primitive size.")
    if op not in ("union", "subtract", "intersect", "smooth_union"):
        fail("Unsupported SDF node.", "UNSUPPORTED_CAPABILITY")
    required = {"op", "a", "b"}
    if op == "smooth_union":
        required.add("radius_cm")
    if not fields(node, required):
        fail("Invalid SDF combination fields.")
    a, b = field(node["a"], depth + 1), field(node["b"], depth + 1)
    if op == "union":
        return lambda p: min(a(p), b(p))
    if op == "subtract":
        return lambda p: max(a(p), -b(p))
    if op == "intersect":
        return lambda p: max(a(p), b(p))
    radius = node["radius_cm"]
    if not bounded(radius, 0.1, 1000):
        fail("Invalid smooth union radius.")

    def blend(p):
        left, right = a(p), b(p)
        h = max(0, radius - abs(left - right)) / radius
        return min(left, right) - radius * h * h / 4
    return blend


def sdf(shape, stabilize=False):
    if not fields(shape, {"kind", "field", "bounds_cm", "cell_cm"}):
        fail("Provide field, bounds_cm and cell_cm.")
    box, cell = shape["bounds_cm"], shape["cell_cm"]
    if not vector(box, 6, -10000, 10000) or not bounded(cell, 0.1, 1000):
        fail("Invalid SDF bounds or cell_cm.")
    dimensions = [math.ceil((hi - lo) / cell) + 1 for lo, hi in zip(box[:3], box[3:])]
    sample_count = math.prod(dimensions)
    if min(dimensions) < 3:
        fail(f"SDF grid {dimensions} needs at least three stations per axis.", "BUDGET_EXCEEDED")
    if sample_count > 64000:
        fail(f"SDF grid {dimensions} needs {sample_count} samples. Increase cell_cm to fit the 64000-sample limit.",
             "BUDGET_EXCEEDED")
    distance = field(shape["field"])
    ranges = [range(n) for n in dimensions]
    stations = list(product(*ranges))
    points = [tuple(lo + (hi - lo) * index / (n - 1) for lo, hi, index, n in zip(box[:3], box[3:], at, dimensions))
              for at in stations]
    values = [distance(p) - cell * 1e-6 for p in points]
    if stabilize:
        # Keep each sample's sign while moving near-grid intersections off the vertices.
        values = [math.copysign(max(abs(value), cell * 0.001), value) for value in values]
    if any(value <= 0 and any(i in (0, n - 1) for i, n in zip(at, dimensions))
           for at, value in zip(stations, values)):
        fail("Surface reaches the sample boundary. Enlarge the SDF bounds.", "SDF_CLIPPED")
    vertices, triangles, intersections = [], [], {}

    def edge(a, b):
        key = tuple(sorted((a, b)))
        if key not in intersections:
            t = values[a] / (values[a] - values[b])
            intersections[key] = len(vertices)
            vertices.append(tuple(p + t * (q - p) for p, q in zip(points[a], points[b])))
        return intersections[key]

    def face(a, b, c, outside):
        p, q, r = (vertices[i] for i in (a, b, c))
        if dot(cross(sub(q, p), sub(r, p)), sub(points[outside], p)) > 0:
            b, c = c, b
        triangles.append([a, b, c])

    nx, ny, nz = dimensions
    strides = (ny * nz, nz, 1)
    corners = [sum(a * b for a, b in zip(at, strides)) for at in product(range(2), repeat=3)]
    tetrahedra = ((0, 4, 6, 7), (0, 4, 5, 7), (0, 2, 6, 7), (0, 2, 3, 7), (0, 1, 5, 7), (0, 1, 3, 7))
    for x, y, z in product(range(nx - 1), range(ny - 1), range(nz - 1)):
        origin = x * strides[0] + y * strides[1] + z
        cube = [origin + corner for corner in corners]
        occupied = [values[i] < 0 for i in cube]
        if not any(occupied) or all(occupied):
            continue
        for tetra in tetrahedra:
            inside = [cube[i] for i in tetra if occupied[i]]
            outside = [cube[i] for i in tetra if not occupied[i]]
            if len(inside) == 1:
                face(*(edge(inside[0], b) for b in outside), outside[0])
            elif len(outside) == 1:
                face(*(edge(a, outside[0]) for a in inside), outside[0])
            elif len(inside) == 2:
                a, b, c, d = (edge(i, j) for i in inside for j in outside)
                face(a, b, d, outside[0])
                face(a, d, c, outside[0])
    if not triangles:
        fail("The sample grid did not resolve any surface.", "SDF_EMPTY")
    result = mesh(vertices, triangles)
    if valid_shell(result["vertices_cm"], triangles):
        return result
    if not stabilize:
        return sdf(shape, stabilize=True)
    fail("The sample grid produced degenerate triangles or an invalid shell. Adjust bounds_cm or cell_cm.",
         "SDF_INVALID_MESH")


def deform(shape):
    if not fields(shape, {"kind", "base", "controls"}):
        fail("Provide base and controls for a radial deformation.")
    base, controls = shape["base"], shape["controls"]
    if not isinstance(base, dict) or base.get("kind") not in ("mesh", "tube_sweep", "sdf"):
        fail("A radial deformation accepts an explicit mesh, sweep or SDF base.")
    if not isinstance(controls, list) or not 1 <= len(controls) <= 16:
        fail("Use 1 to 16 deformation controls.")
    for control in controls:
        if not fields(control, {"center_cm", "radius_cm", "delta_cm"}) or not (
            vector(control["center_cm"], 3, -100000, 100000) and bounded(control["radius_cm"], 0.1, 100000)
            and vector(control["delta_cm"], 3, -100000, 100000)
        ):
            fail("Invalid radial center, radius or displacement.")
    if sum(math.hypot(*control["delta_cm"]) / control["radius_cm"] for control in controls) >= 0.64:
        fail("Combined radial displacement is too large relative to its influence radius.")
    result = evaluate(base)
    if not valid_shell(result.get("vertices_cm"), result.get("triangles")):
        fail("The deformation base must be a valid closed triangle mesh.")
    vertices = []
    for point in result["vertices_cm"]:
        moved = list(point)
        for control in controls:
            ratio = math.dist(point, control["center_cm"]) / control["radius_cm"]
            if ratio < 1:
                weight = (1 - ratio * ratio) ** 2
                moved = [value + delta * weight for value, delta in zip(moved, control["delta_cm"])]
        vertices.append(moved)
    deformed = mesh(vertices, result["triangles"])
    if "normal_angle_deg" in result:
        deformed["normal_angle_deg"] = result["normal_angle_deg"]
    return deformed


def profile_solid(shape):
    """Sweep a simple closed cross-section around a rectangle or the Z axis."""
    frame = shape["kind"] == "section_frame"
    required = {"kind", "profile_cm"} | ({"size_cm"} if frame else set())
    if not fields(shape, required, () if frame else {"sides"}) or not check_outline(shape["profile_cm"]):
        fail("Expected a closed simple profile_cm polygon without a repeated endpoint.")
    profile = shape["profile_cm"]
    if any(r < 0 for r, _ in profile):
        fail("Inset or radius may not be negative.")
    if frame:
        size = shape["size_cm"]
        if not vector(size, 2, .2, 100000) or max(r for r, _ in profile) > min(size)/2-.05:
            fail("The profile must leave an opening inside size_cm.")
        sides = 4
    else:
        sides = shape.get("sides", 48)
        if type(sides) is not int or not 8 <= sides <= 96:
            fail("Use 8 to 96 sides for a revolved profile.")
        poles = [i for i, (r, _) in enumerate(profile) if r == 0]
        if poles and (len(poles) != 2 or poles[1]-poles[0] not in (1, len(profile)-1)):
            fail("A solid profile must touch the axis along one edge, or stay entirely clear.")
        if (len(profile)-len(poles))*sides + len(poles) > 8192:
            fail("Reduce profile points or revolution sides.", "BUDGET_EXCEEDED")
    signed = math.fsum(r*z2-r2*z for (r,z),(r2,z2) in zip(profile, profile[1:]+profile[:1]))
    if (signed > 0) == frame:  # inset increases inward, radius increases outward
        profile = profile[::-1]
    vertices, rings, triangles = [], [], []
    for r, z in profile:
        start = len(vertices)
        if frame:
            x, y = (a/2-r for a in size)
            vertices.extend([(-x,-y,z), (x,-y,z), (x,y,z), (-x,y,z)])
        elif r == 0:
            vertices.append((0,0,z))
        else:
            vertices.extend((r*math.cos(math.tau*i/sides), r*math.sin(math.tau*i/sides), z)
                            for i in range(sides))
        rings.append(list(range(start, len(vertices))))
    for lower, upper in zip(rings, rings[1:]+rings[:1]):
        for i in range(sides):
            a, b = lower[i % len(lower)], lower[(i+1) % len(lower)]
            c, d = upper[(i+1) % len(upper)], upper[i % len(upper)]
            if a != b:
                triangles.append([a,b,c])
            if c != d:
                triangles.append([a,c,d])
    result = mesh(vertices, triangles)
    if not frame:
        result["normal_angle_deg"] = 36
    return result


def evaluate(shape):
    if shape["kind"] in {"section_frame", "revolve"}:
        return profile_solid(shape)
    if shape["kind"] == "tube_sweep":
        return tube(shape)
    if shape["kind"] == "sdf":
        return sdf(shape)
    if shape["kind"] == "radial_deform":
        return deform(shape)
    return shape
