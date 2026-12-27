"""Reproject grazing samples on the same part in the actual low UV tangent frame."""
import numpy as np
from mathutils.bvhtree import BVHTree

from hero_distance import _read


class ProjectionDefect(ValueError):
    def __init__(self, message, labels, attempts):
        super().__init__(message)
        self.labels = sorted(set(labels))
        self.attempts = attempts


def _unit(v):
    length = np.linalg.norm(v)
    if not np.isfinite(length) or length <= 1e-12:
        raise ValueError("Degenerate tangent frame")
    return v / length


def _weights(triangle, point):
    a, b, c = triangle
    u, v = np.linalg.lstsq(np.stack((b - a, c - a), axis=1), point - a, rcond=None)[0]
    return np.array([1 - u - v, u, v])


def _sample(triangle, center):
    """Cycles can cover a subpixel sliver whose center lies outside its chart."""
    w = _weights(triangle, center)
    if w.min() >= -1e-6:
        return w, 0.
    # Intersect the actual raster footprint with the low triangle and use
    # the centroid of its clipped vertices. Never extrapolate across a seam.
    polygon = list(triangle)
    for axis in (0, 1):
        for side in (-1, 1):
            output = []
            for a, b in zip(polygon, polygon[1:] + polygon[:1]):
                da = side * (a[axis] - center[axis]) - .5
                db = side * (b[axis] - center[axis]) - .5
                if da <= 0:
                    output.append(a)
                if (da <= 0) != (db <= 0):
                    output.append(a + (b - a) * (da / (da - db)))
            polygon = output
    if not polygon:
        return None, None
    p = np.mean(polygon, axis=0)
    return _weights(triangle, p), np.linalg.norm(p - center)


def _triangles(mesh):
    loops = _read(mesh.loops, "vertex_index", 1).reshape(-1, 3)
    positions = _read(mesh.vertices, "co", 3, np.float32).astype(float)
    normals = _read(mesh.corner_normals, "vector", 3, np.float32).reshape(-1, 3, 3)
    ids = _read(mesh.attributes["alct_part"].data, "value", 1).ravel()
    return loops, positions, normals, ids[loops[:, 0]]


def _surface(low, high, rgba, bad, size, distance, owners, labels):
    h, xyz, hn, high_ids = _triangles(high)
    tree = BVHTree.FromPolygons(xyz.tolist(), h.tolist(), all_triangles=True)
    l, loc, ln, low_ids = _triangles(low)
    uv = _read(low.uv_layers[0].data, "uv", 2, np.float32).astype(float).reshape(-1, 3, 2) * size
    lo, hi = uv.min(axis=1), uv.max(axis=1)
    low.calc_tangents(uvmap=low.uv_layers[0].name)
    try:
        lt = _read(low.loops, "tangent", 3, np.float32).reshape(-1, 3, 3)
        sign = _read(low.loops, "bitangent_sign", 1, np.float32).reshape(-1, 3)
    finally:
        low.free_tangents()
    rejected = set()
    max_hit = 0.
    for index in bad:
        y, x = divmod(int(index), size)
        p = np.array([x + .5, y + .5])
        owner = owners[index] - 1
        candidates = np.flatnonzero((low_ids == owner) & (lo <= p+.5).all(axis=1) & (hi >= p-.5).all(axis=1))
        best = None
        for i in candidates:
            w, delta = _sample(uv[i], p)
            if w is None or w.min() < -1e-5:
                continue
            point = w @ loc[l[i]]
            n = _unit(w @ ln[i])
            t = w @ lt[i]
            t = _unit(t - n*(n @ t))
            b = np.cross(n, t) * np.sign(w @ sign[i])
            for hit, _, face, reach in tree.find_nearest_range(point.tolist(), distance):
                if high_ids[face] != owner:
                    continue
                normal = _unit(_weights(xyz[h[face]], np.asarray(hit)) @ hn[face])
                cosine = n @ normal
                if cosine <= .015:
                    continue
                score = reach + distance * (.15 * (1 - cosine) + delta)
                if best is None or score < best[0]:
                    best = score, reach, _unit(np.array([t @ normal, b @ normal, cosine]))
        if best is None:
            rejected.add(labels[owner])
            continue
        rgba[index, :3] = .5 * best[2] + .5
        max_hit = max(max_hit, best[1])
    if rejected:
        raise ProjectionDefect(f"No front-facing surface within the cage on {sorted(rejected)}", rejected, [])
    return max_hit


def repair(low, high, rgba, mask, size, margin, params, owners, labels):
    """Only coverage-tested surface pixels can supply normals for the dilation ring."""
    invalid = mask & (rgba[:, 2] < .49)
    interior = np.flatnonzero(invalid & (owners > 0))
    border = np.flatnonzero(invalid & (owners == 0))
    reach = 0.
    if len(interior):
        reach = _surface(low, high, rgba, interior, size, params["max_ray_distance"], owners, labels)
    for index in border:
        y, x = divmod(int(index), size)
        ys = np.arange(max(y-margin-1, 0), min(y+margin+2, size))
        xs = np.arange(max(x-margin-1, 0), min(x+margin+2, size))
        near = (ys[:, None] * size + xs).ravel()
        near = near[(owners[near] > 0) & (rgba[near, 2] >= .49)]
        if not len(near):
            raise ValueError("Cannot dilate a normal without a verified surface sample")
        d = (near % size - x)**2 + (near // size - y)**2
        rgba[index, :3] = rgba[near[np.argmin(d)], :3]
    return dict(reprojected_pixels=len(interior), dilated_pixels=len(border), max_distance_cm=reach)
