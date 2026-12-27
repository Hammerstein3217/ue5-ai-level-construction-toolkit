"""Validation and UE winding for closed explicit triangle meshes."""

from collections import OrderedDict
import hashlib
import json
import math
from threading import Lock

from .solid_check import validate_solid


# A definition is inspected during evaluation, compilation, per instance and
# again by UE. Cache only immutable shell metadata, never mutable coordinates.
# Content keys protect mesh edits and independent copies of the same source.
_checked = OrderedDict()
_cache_lock = Lock()
_CACHE_FACES = 500000


def _fingerprint(vertices, triangles):
    key = hashlib.sha256()
    for rows in (vertices, triangles):
        key.update(len(rows).to_bytes(8, "little"))
        for index in range(0, len(rows), 8192):
            key.update(json.dumps(rows[index:index+8192], separators=(",", ":")).encode("ascii"))
    return key.digest()


def checked_shell(vertices, triangles):
    """Raise a diagnostic for invalid input, otherwise return immutable shell metadata."""
    if not isinstance(vertices, list) or len(vertices) < 4 or not isinstance(triangles, list) or len(triangles) < 4:
        raise ValueError("A closed mesh needs at least four vertices and four triangles.")
    if not all(isinstance(point, list) and len(point) == 3 and
               all(type(value) in (float, int) and -100000 <= value <= 100000 for value in point)
               for point in vertices):
        raise ValueError("Expected finite XYZ vertices within ±100000 cm.")
    size = len(vertices)
    if not all(isinstance(face, list) and len(face) == 3 and
               all(type(i) is int and 0 <= i < size for i in face) for face in triangles):
        raise ValueError("Expected triangles with valid integer indices.")
    key = _fingerprint(vertices, triangles)
    with _cache_lock:
        if key in _checked:
            _checked.move_to_end(key)
            return _checked[key][1]
    if len(set(map(tuple, vertices))) != size:
        raise ValueError("Coincident vertices in explicit mesh.")
    for i, face in enumerate(triangles):
        a, b, c = (vertices[j] for j in face)
        p, q = [b[k]-a[k] for k in range(3)], [c[k]-a[k] for k in range(3)]
        if math.hypot(*(p[k-1]*q[k-2] - p[k-2]*q[k-1] for k in range(3))) < 1e-6:
            raise ValueError(f"Degenerate triangle {i}.")
    result = tuple((tuple(faces), volume, depth) for faces, volume, depth in validate_solid(vertices, triangles))
    if len(triangles) <= _CACHE_FACES:
        with _cache_lock:
            _checked[key] = (len(triangles), result)
            while len(_checked) > 512 or sum(item[0] for item in _checked.values()) > _CACHE_FACES:
                _checked.popitem(last=False)
    return result


def valid_shell(vertices, triangles):
    try:
        checked_shell(vertices, triangles)
        return True
    except ValueError:
        return False


def ue_faces(vertices, triangles):
    """Orient exterior shells for UE and alternate the sign for each level of containment."""
    result = list(triangles)
    for faces, volume, depth in checked_shell(vertices, triangles):
        if (volume > 0) != bool(depth % 2):
            for i in faces:
                a, b, c = triangles[i]
                result[i] = [a, c, b]
    return result


def split_face(vertices, triangles, index):
    a, b, c = triangles[index]
    center = [sum(values) / 3 for values in zip(vertices[a], vertices[b], vertices[c])]
    n = len(vertices)
    return {"vertices_cm": vertices + [center],
            "triangles": triangles[:index] + [[a, b, n]] + triangles[index + 1:] + [[b, c, n], [c, a, n]]}
