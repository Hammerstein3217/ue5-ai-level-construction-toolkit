"""Validation for the closed, explicit triangle-mesh fallback."""

import math


def ue_faces(vertices, triangles):
    """Orient disconnected solids for UE; retain relative winding of enclosed cavity shells."""
    adjacent = [[] for _ in vertices]
    for i, face in enumerate(triangles):
        for v in face:
            adjacent[v].append(i)

    pending = set(range(len(triangles)))
    shells = []
    while pending:
        faces = [pending.pop()]
        used = set()
        for i in faces:
            for v in triangles[i]:
                if v not in used:
                    used.add(v)
                    for j in adjacent[v]:
                        if j in pending:
                            pending.remove(j)
                            faces.append(j)
        origin = vertices[triangles[faces[0]][0]]
        volume = math.fsum(determinant(*(relative(vertices[v], origin) for v in triangles[i])) for i in faces)
        if volume == 0:
            raise ValueError("A closed mesh shell has zero signed volume.")
        bounds = [(min(axis), max(axis)) for axis in zip(*(vertices[v] for v in used))]
        shells.append((abs(volume), volume > 0, bounds, faces, origin))

    result = list(triangles)
    enclosing = []
    for _, reverse, bounds, faces, origin in sorted(shells, key=lambda row: -row[0]):
        for outer_bounds, outer_faces, outer_reverse in reversed(enclosing):
            if all(a <= c and d <= b for (a, b), (c, d) in zip(outer_bounds, bounds)):
                # Bounding boxes alone misclassify islands in a concave shell or in a through-hole.
                angles = []
                for i in outer_faces:
                    a, b, c = (relative(vertices[v], origin) for v in triangles[i])
                    la, lb, lc = math.hypot(*a), math.hypot(*b), math.hypot(*c)
                    denominator = la*lb*lc + dot(a,b)*lc + dot(b,c)*la + dot(c,a)*lb
                    angles.append(2 * math.atan2(determinant(a,b,c), denominator))
                if abs(math.fsum(angles)) > 2 * math.pi:
                    reverse = outer_reverse
                    break
        enclosing.append((bounds, faces, reverse))
        if reverse:
            for i in faces:
                a, b, c = triangles[i]
                result[i] = [a, c, b]
    return result


def relative(point, origin):
    return tuple(a-b for a, b in zip(point, origin))


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def determinant(a, b, c):
    return (a[0]*(b[1]*c[2]-b[2]*c[1]) + a[1]*(b[2]*c[0]-b[0]*c[2])
            + a[2]*(b[0]*c[1]-b[1]*c[0]))


def split_face(vertices, triangles, index):
    a, b, c = triangles[index]
    center = [sum(values) / 3 for values in zip(vertices[a], vertices[b], vertices[c])]
    n = len(vertices)
    return {"vertices_cm": vertices + [center],
            "triangles": triangles[:index] + [[a, b, n]] + triangles[index + 1:] + [[b, c, n], [c, a, n]]}


def valid_shell(vertices, triangles):
    if not isinstance(vertices, list) or len(vertices) < 4:
        return False
    if not isinstance(triangles, list) or len(triangles) < 4:
        return False
    if not all(isinstance(point, list) and len(point) == 3 and
               all(type(value) in (float, int) and -100000 <= value <= 100000 for value in point)
               for point in vertices):
        return False
    if len(set(map(tuple, vertices))) != len(vertices):
        return False
    # Keep one integer key per undirected edge even on dense meshes.
    # The two low-valued flags record which directions have been used.
    size = len(vertices)
    edges = {}
    used = bytearray(size)
    for face in triangles:
        if not isinstance(face, list) or len(face) != 3 or not all(type(i) is int and 0 <= i < size for i in face):
            return False
        if len(set(face)) != 3:
            return False
        a, b, c = (vertices[i] for i in face)
        p, q = [b[i] - a[i] for i in range(3)], [c[i] - a[i] for i in range(3)]
        if math.hypot(*(p[i - 1] * q[i - 2] - p[i - 2] * q[i - 1] for i in range(3))) < 1e-6:
            return False
        for u, v in zip(face, face[1:] + face[:1]):
            used[u] = 1
            key, direction = (u * size + v, 1) if u < v else (v * size + u, 2)
            seen = edges.get(key, 0)
            if seen & direction:
                return False
            edges[key] = seen | direction
    return all(used) and all(seen == 3 for seen in edges.values())
