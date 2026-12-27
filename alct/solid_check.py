"""Closed solids and triangulated surfaces, shared by ALCT and the Blender worker.

The broad phase uses axis-aligned bounds. Narrow-phase determinants are computed
on the *exact* dyadic values of the input coordinates, with no snapping or
minimum separation. Legal neighbouring faces may meet on their common simplex.
"""

import math


def _integer_points(points):
    # Python floats all have power-of-two denominators. A common scale lets
    # tests of orientation and coplanarity use exact integer arithmetic.
    scale = max(x.as_integer_ratio()[1] for p in points for x in p)

    def lift(x):
        n, d = x.as_integer_ratio()
        return n * (scale // d)

    return [(lift(x), lift(y), lift(z)) for x, y, z in points], scale


def _sub(a, b):
    return a[0]-b[0], a[1]-b[1], a[2]-b[2]


def _dot(a, b):
    return a[0]*b[0] + a[1]*b[1] + a[2]*b[2]


def _cross(a, b):
    return a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]


def _normal(a, b, c):
    return _cross(_sub(b, a), _sub(c, a))


def _bounds(points):
    x, y, z = zip(*points)
    return min(x), min(y), min(z), max(x), max(y), max(z)


def _overlap(a, b):
    return (a[0] <= b[3] and b[0] <= a[3] and a[1] <= b[4] and b[1] <= a[4]
            and a[2] <= b[5] and b[2] <= a[5])


def _candidates(boxes):
    """Visit overlapping pairs once, without an N x N temporary or fixed grid."""
    def tree(ids):
        bounds = tuple(min(boxes[i][k] for i in ids) if k < 3 else max(boxes[i][k] for i in ids)
                       for k in range(6))
        if len(ids) <= 8:
            return bounds, ids, None
        axis = max(range(3), key=lambda k: bounds[k+3]-bounds[k])
        ids.sort(key=lambda i: boxes[i][axis] + boxes[i][axis+3])
        mid = len(ids) // 2
        return bounds, tree(ids[:mid]), tree(ids[mid:])

    def pairs(left, right):
        if left is right:
            if left[2] is not None:
                yield from pairs(left[1], left[1])
                yield from pairs(left[2], left[2])
                yield from pairs(left[1], left[2])
            else:
                for off, i in enumerate(left[1]):
                    for j in left[1][:off]:
                        if _overlap(boxes[i], boxes[j]):
                            yield i, j
        elif _overlap(left[0], right[0]):
            if left[2] is not None:
                yield from pairs(right, left[1])
                yield from pairs(right, left[2])
            elif right[2] is not None:
                yield from pairs(left, right[1])
                yield from pairs(left, right[2])
            else:
                for i in left[1]:
                    for j in right[1]:
                        if _overlap(boxes[i], boxes[j]):
                            yield i, j

    if len(boxes) > 1:
        root = tree(list(range(len(boxes))))
        yield from pairs(root, root)


def _coplanar(p, q, a, b, c, normal):
    """Inclusive segment/triangle intersection in the dominant 2-D projection."""
    k = max(range(3), key=lambda i: abs(normal[i]))
    i, j = (k+1) % 3, (k+2) % 3

    def turn(u, v, w):
        return (v[i]-u[i])*(w[j]-u[j]) - (v[j]-u[j])*(w[i]-u[i])

    # Separating axes of the two convex sets are the four edge normals.
    if all(turn(p, q, u) > 0 for u in (a, b, c)) or all(turn(p, q, u) < 0 for u in (a, b, c)):
        return False
    sign = 1 if normal[k] > 0 else -1
    return not any(sign*turn(u, v, p) < 0 and sign*turn(u, v, q) < 0 for u, v in ((a, b), (b, c), (c, a)))


def _segment(p, q, a, b, c, n, s, t):
    if (s > 0 and t > 0) or (s < 0 and t < 0):
        return False
    if s == t == 0:
        return _coplanar(p, q, a, b, c, n)
    # Oriented volumes relative to the segment give the signs of the three
    # barycentric coordinates, without constructing a rounded crossing point.
    d = _sub(q, p)
    x, y, z = _dot(d, _normal(p, a, b)), _dot(d, _normal(p, b, c)), _dot(d, _normal(p, c, a))
    return (x >= 0 and y >= 0 and z >= 0) or (x <= 0 and y <= 0 and z <= 0)


def _edges_hit(a, b, c, p, q, r, normal, s, t, u):
    return (_segment(a, b, p, q, r, normal, s, t) or _segment(b, c, p, q, r, normal, t, u)
            or _segment(c, a, p, q, r, normal, u, s))


def _conflict(points, first, second, n, m):
    i, j, k = first
    common = (i in second) + (j in second) + (k in second)
    if common == 2:
        # Two planes meet only along this edge unless coplanar. In the latter
        # case the opposite corners must be on opposite sides of the edge.
        other = i if i not in second else j if j not in second else k
        if _dot(m, _sub(points[other], points[second[0]])):
            return False
        x, y = (points[t] for t in first if t != other)
        z = next(points[t] for t in second if t not in first)
        return _dot(_normal(x, y, points[other]), _normal(x, y, z)) >= 0
    if common == 3:
        return True
    if common:
        h = i if i in second else j if j in second else k
        o = points[h]
        # Any overlap beyond the shared vertex reaches at least one of the
        # opposite edges. Preserve each triangle's original orientation.
        x, y = first.index(h), second.index(h)
        a, b = points[first[x-2]], points[first[x-1]]
        c, d = points[second[y-2]], points[second[y-1]]
        return (_segment(a, b, o, c, d, m, _dot(m, _sub(a, o)), _dot(m, _sub(b, o)))
                or _segment(c, d, o, a, b, n, _dot(n, _sub(c, o)), _dot(n, _sub(d, o))))
    a, b, c = points[i], points[j], points[k]
    p, q, r = (points[t] for t in second)
    s, t, u = _dot(n, _sub(p, a)), _dot(n, _sub(q, a)), _dot(n, _sub(r, a))
    if (s > 0 and t > 0 and u > 0) or (s < 0 and t < 0 and u < 0):
        return False
    x, y, z = _dot(m, _sub(a, p)), _dot(m, _sub(b, p)), _dot(m, _sub(c, p))
    if (x > 0 and y > 0 and z > 0) or (x < 0 and y < 0 and z < 0):
        return False
    return (_edges_hit(p, q, r, a, b, c, n, s, t, u) or _edges_hit(a, b, c, p, q, r, m, x, y, z))


def _surface(vertices, triangles):
    points, scale = _integer_points(vertices)
    normals = [_normal(points[a], points[b], points[c]) for a, b, c in triangles]
    if (0, 0, 0) in normals:
        raise ValueError(f"Degenerate triangle {normals.index((0, 0, 0))}.")
    return points, normals, scale


def _check_pairs(vertices, triangles, points, normals, groups, candidate_pairs):
    if candidate_pairs is None:
        candidate_pairs = _candidates([_bounds((vertices[a], vertices[b], vertices[c])) for a, b, c in triangles])
    for i, j in candidate_pairs:
        if i != j and (groups is None or groups[i] != groups[j]):
            if _conflict(points, triangles[i], triangles[j], normals[i], normals[j]):
                raise ValueError(f"Surface intersection or contact between triangles {i} and {j}.")


def check_surface(vertices, triangles, *, groups=None, candidate_pairs=None):
    """Reject intersections and non-topological contacts, including coplanar overlap.

    Accepts open triangulations (e.g. a loft's sides before capping). When
    groups are supplied, only pairs between distinct groups are examined.
    """
    points, normals, _ = _surface(vertices, triangles)
    _check_pairs(vertices, triangles, points, normals, groups, candidate_pairs)


def _components(n, faces):
    """Opposite half-edges must pair exactly once and every vertex has one fan."""
    opposite = [-1] * (3*len(faces))
    pending = {}
    for f, (a, b, c) in enumerate(faces):
        if not (0 <= a < n and 0 <= b < n and 0 <= c < n):
            raise ValueError(f"Vertex index out of range at triangle {f}.")
        for i, u, v in ((3*f, a, b), (3*f+1, b, c), (3*f+2, c, a)):
            key = u*n+v if u < v else v*n+u
            prev = pending.get(key)
            if prev is None:
                pending[key] = i
            elif opposite[prev] != -1 or faces[prev//3][prev % 3] == u:
                raise ValueError(f"Non-manifold edge or inconsistent winding at triangle {f}.")
            else:
                opposite[prev], opposite[i] = i, prev
    del pending
    if -1 in opposite:
        raise ValueError(f"Open boundary at triangle {opposite.index(-1)//3}.")
    seen = bytearray(len(opposite))
    fans = bytearray(n)
    for i in range(len(opposite)):
        if not seen[i]:
            vertex = faces[i//3][i % 3]
            if fans[vertex]:
                raise ValueError(f"Non-manifold vertex {vertex} has multiple face fans.")
            fans[vertex] = 1
            while not seen[i]:
                seen[i] = 1
                i = opposite[i-1 if i % 3 else i+2]
    if not all(fans):
        raise ValueError("Unused vertex.")
    components, owner = [], [-1]*len(faces)
    for start in range(len(faces)):
        if owner[start] != -1:
            continue
        faces_in_shell = [start]
        owner[start] = len(components)
        for f in faces_in_shell:
            for h in (3*f, 3*f+1, 3*f+2):
                other = opposite[h]//3
                if owner[other] == -1:
                    owner[other] = len(components)
                    faces_in_shell.append(other)
        components.append(faces_in_shell)
    return components, owner


def winding_contains(point, triangles, *, boundary=False):
    """Classify a point against one closed oriented surface via signed solid angle."""
    def angles():
        for p, q, r in triangles:
            a, b, c = _sub(p, point), _sub(q, point), _sub(r, point)
            det = _dot(a, _cross(b, c))
            if boundary:
                n = _normal(p, q, r)
                if abs(det) <= 1e-8 * math.hypot(*n) and _coplanar(point, point, p, q, r, n):
                    raise _Boundary
            la, lb, lc = math.hypot(*a), math.hypot(*b), math.hypot(*c)
            denom = la*lb*lc + _dot(a, b)*lc + _dot(b, c)*la + _dot(c, a)*lb
            yield math.atan2(det, denom)
    try:
        return abs(math.fsum(angles())) > math.pi
    except _Boundary:
        return None


class _Boundary(Exception):
    pass


def _encloses(point, shell, points, faces, normals):
    """Test an off-surface vertex against one shell in exact integer coordinates.

    Check a +Z ray. A symbolic (epsilon, epsilon²) XY shift breaks ties on
    projected vertices and edges, so an edge shared by two faces is counted
    exactly once for a crossing, and zero or twice at a tangent.
    """
    def side(a, b):
        x, y = b[0]-a[0], b[1]-a[1]
        return x*(point[1]-a[1]) - y*(point[0]-a[0]) or -y or x

    inside = False
    for i in shell:
        n = normals[i]
        if not n[2]:
            continue
        ia, ib, ic = faces[i]
        a = points[ia]
        distance = _dot(n, _sub(point, a))
        if not distance or (distance > 0) == (n[2] > 0):
            continue
        b, c = (points[ib], points[ic]) if n[2] > 0 else (points[ic], points[ib])
        if side(a, b) > 0 and side(b, c) > 0 and side(c, a) > 0:
            inside = not inside
    return inside


def validate_solid(vertices, triangles, *, check_self=True, candidate_pairs=None):
    """Return (face indices, signed cm³, depth) per shell of an indexed mesh.

    Inputs must already be finite XYZ points and valid triangle indices. An
    exterior may have either sign. Enclosed surfaces alternate signs at every
    depth, so cavities and islands remain distinct when a whole tree reverses.
    """
    if not len(vertices) or not len(triangles):
        raise ValueError("Empty solid.")
    components, owner = _components(len(vertices), triangles)
    points, normals, scale = _surface(vertices, triangles)
    volumes, boxes = [], []
    for faces in components:
        total = sum(_dot(points[triangles[i][0]], normals[i]) for i in faces)
        if not total:
            raise ValueError(f"Zero signed volume for shell at triangle {faces[0]}.")
        volumes.append(total)
        if len(components) > 1:
            boxes.append(_bounds(vertices[j] for i in faces for j in triangles[i]))

    if check_self or len(components) > 1:
        _check_pairs(vertices, triangles, points, normals, None if check_self else owner, candidate_pairs)
    parents = [[] for _ in components]
    for i, j in _candidates(boxes):
        if abs(volumes[i]) < abs(volumes[j]):
            i, j = j, i
        if all(boxes[i][k] <= boxes[j][k] and boxes[j][k+3] <= boxes[i][k+3] for k in range(3)):
            origin = points[triangles[components[j][0]][0]]
            if _encloses(origin, components[i], points, triangles, normals):
                parents[j].append(i)
    result = []
    for i, faces in enumerate(components):
        if parents[i]:
            parent = min(parents[i], key=lambda j: abs(volumes[j]))
            if (volumes[parent] > 0) == (volumes[i] > 0):
                raise ValueError(f"Nested shells must have opposite winding at triangle {faces[0]}.")
        result.append((faces, volumes[i] / (6*scale**3), len(parents[i])))
    return result
