"""Part-aware topology and sampled surface deviation in Blender's local centimetres."""

import numpy as np
from mathutils.bvhtree import BVHTree


def _read(collection, field, width, dtype=np.int32):
    a = np.empty(len(collection) * width, dtype=dtype)
    collection.foreach_get(field, a)
    return a.reshape(-1, width)


def _parts(obj, labels):
    mesh = obj.data
    owners = mesh.attributes.get("alct_part")
    if owners is None or owners.domain != "POINT" or owners.data_type != "INT":
        raise ValueError(f"{obj.name}: expected integer alct_part vertex ownership")
    if not mesh.polygons or len(mesh.loops) != 3 * len(mesh.polygons):
        raise ValueError(f"{obj.name}: expected nonempty triangle mesh")
    if 2 * len(mesh.edges) != len(mesh.loops):
        raise ValueError(f"{obj.name}: open, loose or non-manifold edges")
    xyz = _read(mesh.vertices, "co", 3, np.float32).astype(np.float64)
    tri = _read(mesh.loops, "vertex_index", 1).reshape(-1, 3)
    ids = _read(owners.data, "value", 1).ravel()
    if not np.isfinite(xyz).all() or len(np.unique(tri)) != len(xyz):
        raise ValueError(f"{obj.name}: non-finite or loose vertices")
    if not np.array_equal(np.unique(ids), np.arange(len(labels))):
        raise ValueError(f"{obj.name}: missing or unexpected part IDs")
    face_ids = ids[tri[:, 0]]
    if np.any(ids[tri[:, 1:]] != face_ids[:, None]):
        raise ValueError(f"{obj.name}: triangle spans multiple parts")
    order = np.argsort(face_ids, kind="stable")
    groups = np.split(order, np.cumsum(np.bincount(face_ids))[:-1])
    for group in groups:
        vertices, inverse = np.unique(tri[group].ravel(), return_inverse=True)
        yield xyz[vertices], inverse.reshape(-1, 3)


_verified = {}


def _topology(xyz, faces, label):
    """Check all triangle pairs whose bounds overlap, even incident and coplanar faces.

    Retopology retries repeatedly inspect unchanged pieces. Only cache passed
    reports keyed by the exact arrays, never by label or by triangle count.
    """
    import hashlib
    import math
    from solid_check import validate_solid

    xyz, faces = np.asarray(xyz, np.float64), np.asarray(faces, np.int32)
    key = hashlib.sha256(xyz.tobytes()).digest(), hashlib.sha256(faces.tobytes()).digest()
    if key in _verified:
        return _verified[key]
    if not len(faces) or not np.isfinite(xyz).all() or len(np.unique(xyz, axis=0)) != len(xyz):
        raise ValueError(f"{label}: empty mesh, coincident or non-finite vertices")
    try:
        components = validate_solid(xyz.tolist(), faces.tolist())
    except ValueError as exc:
        raise ValueError(f"{label}: {exc}") from exc
    shells, volumes = [], []
    for indices, volume, depth in components:
        if not math.isfinite(volume) or volume * (-1 if depth % 2 else 1) <= 0:
            raise ValueError(f"{label}: inward winding or invalid volume at depth {depth}")
        vertices = len(np.unique(faces[indices]))
        euler = vertices - len(indices) // 2
        if len(indices) % 2 or euler % 2 or euler > 2:
            raise ValueError(f"{label}: invalid Euler characteristic")
        shells.append((depth, 1 - euler // 2))
        volumes.append(volume)
    total = math.fsum(volumes)
    if total <= 0:
        raise ValueError(f"{label}: nonpositive net solid volume")
    genera = sorted(g for _, g in shells)
    result = dict(components=len(shells), euler=sum(2 - 2*g for g in genera), genera=genera,
                  shells=sorted(shells), self_intersections=0,
                  volume_cm3=total, component_volumes_cm3=volumes)
    _verified[key] = result
    return result


def check_surface(verts, triangles, label):
    """Check buffers at the exact precision used by Blender mesh storage."""
    return _topology(np.asarray(verts, np.float32), triangles, label)


def bevel_deviation(source, refined):
    """Use one origin for both surfaces. A displaced part must stay displaced."""
    a = np.asarray(source[0], dtype=np.float64)
    center = a.mean(axis=0)
    raw = a - center, np.asarray(source[1])
    built = np.asarray(refined[0]) - center, np.asarray(refined[1])
    return max(_directed(raw, built)["max_distance_cm"], _directed(built, raw)["max_distance_cm"])


def _sample(count, limit):
    return np.linspace(0, count - 1, min(count, limit), dtype=np.int64)


def _directed(source, target):
    xyz, faces = source
    tree = BVHTree.FromPolygons(target[0].tolist(), target[1].tolist(), all_triangles=True)
    # Keep every vertex for typical 130k-triangle assets. Bound larger jobs
    # deterministically and retain extrema on all six sides of the part.
    verts = np.unique(np.concatenate((_sample(len(xyz), 131072), xyz.argmin(0), xyz.argmax(0))))
    centers = xyz[faces[_sample(len(faces), 65536)]].mean(axis=1)
    probes = np.concatenate((xyz[verts], centers))
    distances = np.fromiter((tree.find_nearest(p)[3] for p in probes.tolist()), float, len(probes))
    if not np.isfinite(distances).all():
        raise ValueError("Invalid nearest-surface result")
    return dict(vertex_samples=len(verts), centroid_samples=len(centers),
                max_distance_cm=float(distances.max()), p95_distance_cm=float(np.percentile(distances, 95)))


def measure(high, low, labels):
    """Compare corresponding closed parts. P95 uses the worse directional percentile.

    Both meshes must already be in the same local centimetre space. Distances
    are sampled point-to-triangle estimates, not a continuous Hausdorff bound.
    """
    if not labels or any(not isinstance(s, str) or not s for s in labels) or len(set(labels)) != len(labels):
        raise ValueError("Expected distinct nonempty part labels")
    parts = {}
    for label, h, l in zip(labels, _parts(high, labels), _parts(low, labels)):
        ht = _topology(*h, f"{label} high")
        lt = _topology(*l, f"{label} low")
        if ht["shells"] != lt["shells"]:
            raise ValueError(f"{label}: connected components, shell nesting or genus changed")
        size = np.ptp(h[0], axis=0)
        # A shared origin protects BVH float precision on offset pivots. Never
        # re-centre the meshes independently, which would mask displacement.
        center = h[0].mean(axis=0)
        h[0][:] -= center
        l[0][:] -= center
        forward, backward = _directed(h, l), _directed(l, h)
        parts[label] = dict(high_triangles=len(h[1]), low_triangles=len(l[1]),
                            extent_cm=float(size.max()), min_extent_cm=float(size.min()),
                            high_topology=ht, low_topology=lt, high_to_low=forward, low_to_high=backward,
                            max_distance_cm=max(forward["max_distance_cm"], backward["max_distance_cm"]),
                            p95_distance_cm=max(forward["p95_distance_cm"], backward["p95_distance_cm"]))
    return dict(parts=parts, high_triangles=len(high.data.polygons), low_triangles=len(low.data.polygons),
                max_distance_cm=max(p["max_distance_cm"] for p in parts.values()),
                p95_distance_cm=max(p["p95_distance_cm"] for p in parts.values()))
