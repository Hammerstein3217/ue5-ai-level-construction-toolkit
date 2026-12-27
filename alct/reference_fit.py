"""Compare a fixed, calibrated reference to an actual ALCT triangle assembly.

Pixel centers are (x+.5, y+.5), measured right and down. Coordinates are
pivot-relative UE centimeters. For an affine projection the camera lies on
the +cross(row0, row1) side (UE axes). For a pinhole projection the last
row gives positive camera depth, so reciprocal depth is linear on screen.
No registration, crop fitting or normalization to the prediction occurs.
"""

import math
from array import array

from .blockout import BlockoutError, bounded
from .reference_image import describe, write_png


def _check(ok, message):
    if not ok:
        raise BlockoutError("INVALID_REFERENCE", message)


def _cross(u, v):
    return (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])


def validate_projection(matrix):
    """Reject collapsed image axes and singular pinhole intrinsics."""
    _check(
        isinstance(matrix, (tuple, list))
        and len(matrix) in (2, 3)
        and all(
            isinstance(row, (tuple, list)) and len(row) == 4 and all(bounded(x, -1e10, 1e10) for x in row)
            for row in matrix
        ),
        "Expected a finite 2x4 affine or 3x4 pinhole projection matrix.",
    )
    lengths = [math.hypot(*row[:3]) for row in matrix]
    _check(min(lengths) > 1e-12, "Projection has an empty axis.")
    normal = _cross(*matrix[:2])
    volume = math.hypot(*normal) if len(matrix) == 2 else abs(sum(a * b for a, b in zip(normal, matrix[2])))
    _check(volume > 1e-12 * math.prod(lengths), "Degenerate reference projection.")


def _project(matrix, vertices):
    u, v = matrix[:2]
    perspective = len(matrix) == 3
    axis = _cross(u, v)
    if perspective:
        d = matrix[2]
    else:
        scale = math.hypot(*axis)
        d = (*[k / scale for k in axis], 0)
    result = []
    for xyz in vertices:
        _check(
            isinstance(xyz, (list, tuple)) and len(xyz) == 3 and all(bounded(k, -1e9, 1e9) for k in xyz),
            "Invalid reference mesh vertex.",
        )
        x, y, z = xyz
        a = u[0] * x + u[1] * y + u[2] * z + u[3]
        b = v[0] * x + v[1] * y + v[2] * z + v[3]
        depth = d[0] * x + d[1] * y + d[2] * z + d[3]
        if perspective:
            _check(depth > 1e-12, "Pinhole projection requires positive depth for all participating vertices.")
            a, b, depth = a / depth, b / depth, 1 / depth
        _check(max(abs(a), abs(b)) <= 1e9, "Extreme projection. Check calibration and camera depth.")
        result.append((a, b, depth))
    return result


def _spans(points, roi):
    """Horizontal center samples of a closed triangle, including shared edges."""
    (x, y, z), (u, v, w), (a, b, c) = sorted(points, key=lambda p: p[1])
    if b == y or abs((u - x) * (b - y) - (a - x) * (v - y)) <= 1e-12:
        return
    left, top, right, bottom = roi
    if max(x, u, a) < left or min(x, u, a) >= right:
        return
    eps = 1e-8
    for row in range(max(top, math.ceil(y - 0.5 - eps)), min(bottom, math.floor(b - 0.5 + eps) + 1)):
        py = min(b, max(y, row + 0.5))
        t = (py - y) / (b - y)
        x0, d0 = x + (a - x) * t, z + (c - z) * t
        if py < v or v == b:
            s = (py - y) / (v - y)
            x1, d1 = x + (u - x) * s, z + (w - z) * s
        else:
            s = (py - v) / (b - v)
            x1, d1 = u + (a - u) * s, w + (c - w) * s
        if x1 < x0:
            x0, x1, d0, d1 = x1, x0, d1, d0
        start = max(left, math.ceil(x0 - 0.5 - eps))
        stop = min(right, math.floor(x1 - 0.5 + eps) + 1)
        if stop > start:
            step = (d1 - d0) / (x1 - x0) if x1 - x0 > eps else 0
            yield row, start, stop, d0 + (start + 0.5 - x0) * step, step


def _raster(parts, labels, matrix, visible, width, height, roi):
    _check(
        isinstance(parts, (list, tuple))
        and 0 < len(parts) <= 100000
        and all(isinstance(p, dict) and isinstance(p.get("label"), str) for p in parts),
        "Invalid reference mesh parts.",
    )
    objects = {p["label"]: p for p in parts}
    _check(
        isinstance(labels, (set, frozenset, list, tuple))
        and labels
        and len(objects) == len(parts)
        and all(isinstance(k, str) and k in objects for k in labels),
        "Missing or ambiguous reference parts.",
    )
    selected = set(labels)
    # First retain only non-target depths. The second pass is then an order-independent
    # union of visible target pixels. Coplanar non-target surfaces win ties.
    occlusion = visible and len(selected) != len(objects)
    depth = array("d", [-math.inf]) * (width * height) if occlusion else None
    mask = bytearray(width * height)
    vertices_left, faces_left, rows_left = 4_000_000, 4_000_000, 12_000_000
    pixels_left = 80_000_000 if occlusion else 512_000_000
    for draw in (False, True) if occlusion else (True,):
        for key, part in objects.items():
            if (key in selected) != draw:
                continue
            vs, tris = part.get("vertices"), part.get("triangles")
            _check(
                isinstance(vs, (list, tuple))
                and isinstance(tris, (list, tuple))
                and 0 < len(vs) <= vertices_left
                and 0 < len(tris) <= faces_left,
                "Missing or oversized reference mesh.",
            )
            vertices_left -= len(vs)
            faces_left -= len(tris)
            projected = _project(matrix, vs)
            for face in tris:
                _check(
                    isinstance(face, (list, tuple))
                    and len(face) == 3
                    and all(type(i) is int and 0 <= i < len(vs) for i in face),
                    "Bad mesh triangle index.",
                )
                points = [projected[i] for i in face]
                ys = [p[1] for p in points]
                rows_left -= max(0, min(roi[3], math.ceil(max(ys))) - max(roi[1], math.floor(min(ys))))
                _check(rows_left >= 0, "Too many projected triangle rows. Use a smaller reference or region.")
                for row, start, stop, first, step in _spans(points, roi):
                    count = stop - start
                    pixels_left -= count
                    _check(pixels_left >= 0, "Excessive overdraw. Use a smaller reference or region.")
                    base = row * width + start
                    if depth is None:
                        mask[base : base + count] = b"\1" * count
                    else:
                        for k in range(count):
                            d, i = first + k * step, base + k
                            if d > depth[i]:
                                if not draw:
                                    depth[i] = d
                                elif not math.isclose(d, depth[i], rel_tol=1e-12, abs_tol=1e-15):
                                    mask[i] = 1
    return mask


def _boundary(mask, width, roi):
    """Foreground border pixel centers, including all interior opening rims."""
    left, top, right, bottom = roi
    points = []
    for y in range(top, bottom):
        begin, end = y * width + left, y * width + right
        for i in range(begin, end):
            if mask[i] and (
                i == begin
                or i == end - 1
                or y == top
                or y == bottom - 1
                or not (mask[i - 1] and mask[i + 1] and mask[i - width] and mask[i + width])
            ):
                points.append((i - y * width, y))
        _check(len(points) <= 500000, "Too many reference edges. Clean the mask or split the view.")
    return points


def _tree(points):
    # Fixed binary spatial index, with exact squared distances rather than a chamfer approximation.
    x0, x1 = min(points)[0], max(points)[0]
    y0, y1 = min(y for _, y in points), max(y for _, y in points)
    bounds = x0, y0, x1, y1
    if len(points) <= 12:
        return bounds, points
    axis = int(y1 - y0 > x1 - x0)
    points.sort(key=lambda t: t[axis])
    mid = len(points) // 2
    return bounds, (_tree(points[:mid]), _tree(points[mid:]))


def _lower_bound(x, y, node):
    a, b, c, d = node[0]
    return max(a - x, 0, x - c) ** 2 + max(b - y, 0, y - d) ** 2


def _nearest(x, y, tree, best=(math.inf, None)):
    items = tree[1]
    if isinstance(items, list):
        for a, b in items:
            sq = (x - a) ** 2 + (y - b) ** 2
            if sq < best[0]:
                best = sq, (a, b)
        return best
    left, right = items
    a, b = _lower_bound(x, y, left), _lower_bound(x, y, right)
    if b < a:
        left, right, a, b = right, left, b, a
    if a < best[0]:
        best = _nearest(x, y, left, best)
    return _nearest(x, y, right, best) if b < best[0] else best


def _distances(reference, actual):
    distances = []
    maximum, peak = 0, None
    for name, origin, destination in (("target", reference, actual), ("actual", actual, reference)):
        # Preserve raster order for reproducible locations on distance ties.
        index = _tree(destination.copy())
        for x, y in origin:
            d, point = _nearest(x, y, index)
            distances.append(d)
            if d > maximum:
                maximum = d
                peak = {"origin": name, "pixel": [x, y], "nearest": list(point)}
    distances.sort()
    return math.sqrt(maximum), math.sqrt(distances[math.ceil(0.95 * len(distances)) - 1]), peak


def _errors(mask, predicted, width, height, roi, out_path):
    """Disjoint 3x3 image regions. Blue is excess coverage, orange is missing."""
    x0, y0, x1, y1 = roi
    regions = []
    intersection = missing = excess = 0
    for row in range(3):
        for col in range(3):
            left, right = (x0 + (x1 - x0) * i // 3 for i in (col, col + 1))
            top, bottom = (y0 + (y1 - y0) * i // 3 for i in (row, row + 1))
            lost = extra = 0
            for y in range(top, bottom):
                section = slice(y * width + left, y * width + right)
                a = int.from_bytes(mask[section], "little")
                b = int.from_bytes(predicted[section], "little")
                intersection += (a & b).bit_count()
                lost += (a & ~b).bit_count()
                extra += (b & ~a).bit_count()
            if lost or extra:
                regions.append({"roi": [left, top, right, bottom], "missing_px": lost, "excess_px": extra})
                missing += lost
                excess += extra
    if out_path is not None:
        colors = (b"\x1e\x22\x25", b"\x56\xca\xe2", b"\xff\x8e\x58", b"\xbc\xc4\xcb")
        pixels = bytearray(b"\x11\x13\x15") * (width * height)
        for y in range(y0, y1):
            lo, hi = y * width + x0, y * width + x1
            pixels[3 * lo : 3 * hi] = b"".join(colors[2 * mask[i] + predicted[i]] for i in range(lo, hi))
        write_png(out_path, width, height, bytes(pixels))
    regions.sort(key=lambda r: -(r["missing_px"] + r["excess_px"]))
    return intersection, missing, excess, regions


def line_runs(mask, width, roi, axis, at):
    """Runs have absolute pixel coordinates and a half-open end."""
    _check(axis in ("x", "y") and type(at) is int, "Expected an X or Y line at an integer pixel.")
    x0, y0, x1, y1 = roi
    if axis == "x":
        _check(y0 <= at < y1, "Horizontal scan outside the reference ROI.")
        values, offset = mask[at * width + x0 : at * width + x1], x0
    else:
        _check(x0 <= at < x1, "Vertical scan outside the reference ROI.")
        values, offset = mask[y0 * width + at : y1 * width + at : width], y0
    runs = []
    i = 0
    while (start := values.find(1, i)) != -1:
        stop = values.find(0, start)
        i = len(values) if stop == -1 else stop
        runs.append([offset + start, offset + i])
    return runs


def _line_check(spec, mask, prediction, width, roi):
    _check(
        isinstance(spec, dict)
        and spec.get("axis") in ("x", "y")
        and type(spec.get("at")) is int
        and bounded(spec.get("tolerance_px"), 0, 1e9),
        "Invalid reference line specification.",
    )
    axis, at = spec["axis"], spec["at"]
    expected = line_runs(mask, width, roi, axis, at)
    observed = line_runs(prediction, width, roi, axis, at)
    error = None
    if len(expected) == len(observed):
        error = max((abs(a - b) for e, o in zip(expected, observed) for a, b in zip(e, o)), default=0)
    return {
        "axis": axis,
        "at": at,
        "expected_runs": expected,
        "actual_runs": observed,
        "max_error_px": error,
        "passed": error is not None and error <= spec["tolerance_px"],
    }


def compare(parts, labels, view, target, out_path=None):
    """Measure one frozen view of the selected part labels against an extracted binary target."""
    _check(isinstance(view, dict), "Invalid reference view.")
    matrix = view.get("projection")
    validate_projection(matrix)
    visibility = view.get("visibility", "visible")
    _check(visibility in ("isolated", "visible"), "Unknown reference visibility.")
    minimum, limit = view.get("min_iou"), view.get("max_edge_px")
    holes = view.get("max_hole_delta")
    _check(
        bounded(minimum, 0, 1)
        and bounded(limit, 0, 1e9)
        and ("max_hole_delta" not in view or type(holes) is int and holes >= 0),
        "Invalid reference tolerances.",
    )
    _check(isinstance(target, (tuple, list)) and len(target) == 4, "Missing reference image.")
    width, height, mask, features = target
    _check(
        all(type(n) is int and 0 < n <= 16384 for n in (width, height))
        and width * height <= 2**24
        and isinstance(mask, (bytes, bytearray))
        and len(mask) == width * height
        and max(mask) <= 1
        and isinstance(features, dict),
        "Invalid binary reference image.",
    )
    roi = view.get("roi", features.get("roi", [0, 0, width, height]))
    area = view.get("min_area", features.get("min_area", 1))
    reference = describe(width, height, mask, roi, area)
    _check(reference["area"] > 0, "Reference region cannot be empty.")
    roi = reference["roi"]
    prediction = _raster(parts, labels, matrix, visibility == "visible", width, height, roi)
    actual = describe(width, height, prediction, roi, area)
    overlap, missing, excess, regions = _errors(mask, prediction, width, height, roi, out_path)
    iou = overlap / (overlap + missing + excess)
    delta = actual["holes"] - reference["holes"]
    edge = p95 = 0.0
    peak = shift = None
    issues = []
    if not actual["area"]:
        edge = p95 = None
        issues.append("No selected surface is visible. Check framing, group labels and foreground occlusion.")
    else:
        shift = [a - b for a, b in zip(actual["bbox"], reference["bbox"])]
        if regions:
            edge, p95, peak = _distances(_boundary(mask, width, roi), _boundary(prediction, width, roi))
            if edge > limit:
                issues.append(
                    f"Contour exceeds {limit:g} px near {peak['origin']} pixel {peak['pixel']}. "
                    "Inspect the local outline, opening rims and occluders."
                )
    if iou < minimum:
        r = regions[0]
        fault = "missing" if r["missing_px"] >= r["excess_px"] else "excess"
        issues.append(f"IoU below {minimum:g}. Inspect {fault} coverage in ROI {r['roi']}.")
    if holes is not None and abs(delta) > holes:
        issues.append(f"Hole count differs by {delta:+d}. Inspect closed, occluded or extra openings.")
    _check(isinstance(view.get("lines", []), list), "Expected an array of inspection lines.")
    lines = [_line_check(spec, mask, prediction, width, roi) for spec in view.get("lines", [])]
    for line in lines:
        if not line["passed"]:
            problem = "segment count" if line["max_error_px"] is None else "segment endpoints"
            issues.append(f"Check {problem} along {line['axis'].upper()} at pixel {line['at']}.")

    def summary(data):
        return {key: data[key] for key in ("area", "bbox", "components", "holes", "touches_border")}

    rule = "larger dot(P, U cross V) is closer" if len(matrix) == 2 else "smaller positive W is closer"
    return {
        "passed": not issues,
        "issues": issues,
        "visibility": visibility,
        "depth_rule": rule,
        "roi": roi,
        "iou": iou,
        "edge_px": edge,
        "edge_p95_px": p95,
        "edge_peak": peak,
        "hole_delta": delta,
        "target": summary(reference),
        "actual": summary(actual),
        "bbox_delta_px": shift,
        "overlap_px": overlap,
        "missing_px": missing,
        "excess_px": excess,
        "regions": regions,
        "lines": lines,
    }
