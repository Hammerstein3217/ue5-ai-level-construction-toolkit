"""Validation for the closed, explicit triangle-mesh fallback."""

import math
from collections import Counter


def split_face(vertices, triangles, index):
    a, b, c = triangles[index]
    center = [sum(values) / 3 for values in zip(vertices[a], vertices[b], vertices[c])]
    n = len(vertices)
    return {"vertices_cm": vertices + [center],
            "triangles": triangles[:index] + [[a, b, n]] + triangles[index + 1:] + [[b, c, n], [c, a, n]]}


def valid_shell(vertices, triangles):
    if not isinstance(vertices, list) or not 4 <= len(vertices) <= 8192:
        return False
    if not isinstance(triangles, list) or not 4 <= len(triangles) <= 16384:
        return False
    if not all(isinstance(point, list) and len(point) == 3 and
               all(type(value) in (float, int) and -100000 <= value <= 100000 for value in point)
               for point in vertices):
        return False
    if len(set(map(tuple, vertices))) != len(vertices):
        return False
    edges = Counter()
    used = set()
    for face in triangles:
        if not isinstance(face, list) or len(face) != 3 or not all(type(i) is int and 0 <= i < len(vertices) for i in face):
            return False
        if len(set(face)) != 3:
            return False
        a, b, c = (vertices[i] for i in face)
        p, q = [b[i] - a[i] for i in range(3)], [c[i] - a[i] for i in range(3)]
        if math.hypot(*(p[i - 1] * q[i - 2] - p[i - 2] * q[i - 1] for i in range(3))) < 1e-6:
            return False
        used.update(face)
        edges.update(zip(face, face[1:] + face[:1]))
    return len(used) == len(vertices) and all(count == 1 and edges[b, a] == 1 for (a, b), count in edges.items())
