"""Calibrated mask comparisons use actual mesh pixels, including occluders and openings."""

import json
import math
import random
import tempfile
import unittest
from pathlib import Path

from alct.blockout import BlockoutError
from alct.reference_fit import _distances, _raster, compare, validate_projection
from alct.reference_image import describe, extract

ORTHO = [[1, 0, 0, 0], [0, 1, 0, 0]]
PINHOLE = [*ORTHO, [0, 0, 1, 0]]
VIEW = {"projection": ORTHO, "visibility": "isolated", "min_iou": 1, "max_edge_px": 0}


def rectangle(label="body", box=(1, 1, 9, 8), depth=0):
    a, b, c, d = box
    return {
        "label": label,
        "vertices": [[a, b, depth], [c, b, depth], [c, d, depth], [a, d, depth]],
        "triangles": [[0, 1, 2], [0, 2, 3]],
    }


def target(box=(1, 1, 9, 8), hole=None, roi=None):
    mask = bytearray(120)
    for rect, value in ((box, 1), (hole, 0)):
        if rect:
            a, b, c, d = rect
            for y in range(b, d):
                mask[y * 12 + a : y * 12 + c] = bytes([value]) * (c - a)
    return 12, 10, mask, describe(12, 10, mask, roi)


def pinhole_surface(label, near, far):
    part = rectangle(label)
    for i, (x, y, _) in enumerate(part["vertices"]):
        z = near if i in (0, 3) else far
        part["vertices"][i] = [x * z, y * z, z]
    return part


class ReferenceFitTests(unittest.TestCase):
    def test_exact_rect_and_overlay(self):
        with tempfile.TemporaryDirectory() as work:
            out = Path(work) / "overlay.png"
            exact = compare([rectangle()], {"body"}, VIEW, target(), out)
            self.assertTrue(exact["passed"])
            self.assertEqual((exact["iou"], exact["edge_px"], exact["edge_p95_px"]), (1, 0, 0))
            self.assertEqual(exact["overlap_px"], 56)
            self.assertEqual(exact["regions"], [])
            self.assertEqual(extract(out, {"channel": "light", "threshold": 128})[2], target()[2])
            json.dumps(exact, allow_nan=False)

    def test_fixed_camera_does_not_fit_to_wrong_geometry(self):
        view = dict(VIEW, projection=[[1, 0, 0, 2], [0, 1, 0, 0]])
        result = compare([rectangle()], ["body"], view, target())
        self.assertFalse(result["passed"])
        self.assertEqual(result["iou"], 0.6)
        self.assertEqual(result["bbox_delta_px"], [2, 0, 2, 0])
        self.assertEqual(result["edge_px"], 2)
        self.assertEqual(sum(r["missing_px"] for r in result["regions"]), 14)
        self.assertEqual(sum(r["excess_px"] for r in result["regions"]), 14)
        self.assertTrue(
            compare([rectangle()], ["body"], dict(view, min_iou=0.6, max_edge_px=2), target())["passed"]
        )

    def test_affine_overlap_order_depth_and_ties(self):
        partial = target((5, 1, 9, 8))
        view = dict(VIEW, visibility="visible")
        for depth in (-1, 0, 1):
            parts = [rectangle(), rectangle("other", (1, 1, 5, 8), depth)]
            self.assertTrue(compare(parts, ["body"], VIEW, target())["passed"])
            for data in (parts, parts[::-1]):
                t = partial if depth >= 0 else target()
                self.assertTrue(compare(data, ["body"], view, t)["passed"])
                self.assertTrue(compare(data, {"body", "other"}, view, target())["passed"])
        # u=X and v=-Z means a camera on the +Y side in UE coordinates.
        side = dict(view, projection=[[1, 0, 0, 0], [0, 0, -1, 0]])
        for p in parts:
            p["vertices"] = [[x, z, -y] for x, y, z in p["vertices"]]
        self.assertTrue(compare(parts, ["body"], side, partial)["passed"])

    def test_pinhole_occlusion_uses_reciprocal_depth(self):
        parts = [pinhole_surface("body", 2, 2), pinhole_surface("cover", 1, 5)]
        # Projected 1/z ranges from 1 at x=1 to .2 at x=9. Depth ordering flips at x=6.
        view = dict(VIEW, projection=PINHOLE, visibility="visible")
        self.assertTrue(compare(parts, ["body"], view, target((6, 1, 9, 8)))["passed"])
        self.assertTrue(compare(parts, ["cover"], view, target((1, 1, 6, 8)))["passed"])
        parts[0]["vertices"][0][2] = -1
        with self.assertRaisesRegex(BlockoutError, "positive depth"):
            compare(parts, ["body"], view, target())

    def test_hidden_and_missing_do_not_pass(self):
        view = dict(VIEW, visibility="visible", min_iou=0, max_edge_px=500)
        hidden = compare([rectangle(), rectangle("cover", depth=2)], ["body"], view, target())
        self.assertFalse(hidden["passed"])
        self.assertIsNone(hidden["edge_px"])
        self.assertEqual(hidden["iou"], 0)
        json.dumps(hidden, allow_nan=False)
        with self.assertRaises(BlockoutError):
            compare([rectangle()], ["other"], view, target())
        with self.assertRaises(BlockoutError):
            compare([rectangle()], ["body"], view, target(box=None))

    def test_scanline_and_interior_openings_survive_high_iou(self):
        view = dict(VIEW, min_iou=0.95, max_edge_px=10)
        missing_notch = target(hole=(4, 4, 5, 5))
        loose = compare([rectangle()], ["body"], view, missing_notch)
        self.assertTrue(loose["passed"])
        self.assertGreater(loose["edge_px"], 0)
        holes = compare([rectangle()], ["body"], dict(view, max_hole_delta=0), missing_notch)
        self.assertFalse(holes["passed"])
        self.assertEqual(holes["hole_delta"], -1)
        lines = [{"axis": "x", "at": 4, "tolerance_px": 100}, {"axis": "y", "at": 4, "tolerance_px": 0}]
        checked = compare([rectangle()], ["body"], dict(view, lines=lines), missing_notch)
        self.assertFalse(checked["passed"])
        self.assertEqual(checked["lines"][0]["expected_runs"], [[1, 4], [5, 9]])
        self.assertEqual(checked["lines"][1]["actual_runs"], [[1, 8]])
        self.assertIsNone(checked["lines"][1]["max_error_px"])
        self.assertFalse(checked["lines"][0]["passed"])

    def test_roi_and_scanline_positions_use_original_pixels(self):
        roi = [4, 2, 10, 9]
        t = target(roi=roi)
        part = rectangle(box=(3, 1, 8, 7))
        lines = [{"axis": "x", "at": 4, "tolerance_px": 0}, {"axis": "y", "at": 4, "tolerance_px": 1}]
        checked = compare([part], ["body"], dict(VIEW, min_iou=0.5, max_edge_px=5, lines=lines), t)
        self.assertFalse(checked["passed"])
        self.assertEqual(checked["lines"][0]["actual_runs"], [[4, 8]])
        self.assertEqual(checked["lines"][0]["max_error_px"], 1)
        self.assertTrue(checked["lines"][1]["passed"])
        self.assertEqual(checked["lines"][1]["expected_runs"], [[2, 8]])
        self.assertTrue(compare([rectangle(box=(4, 2, 9, 8))], ["body"], VIEW, t)["passed"])
        with self.assertRaises(BlockoutError):
            compare([part], ["body"], dict(VIEW, lines=[{"axis": "y", "at": 2, "tolerance_px": 1}]), t)

    def test_reject_bad_calibrations_and_indices(self):
        for matrix in (
            None,
            [],
            [[1, 0, 0, 0]],
            [[0, 0, 0, 0]] * 2,
            [[1, 2, 3, 4], [2, 4, 6, 5]],
            [*ORTHO, [0, 1, 0, 1]],
            [*ORTHO, [0, 0, math.nan, 0]],
            [*ORTHO, [0, 0, True, 0]],
        ):
            with self.subTest(matrix=matrix), self.assertRaises(BlockoutError):
                validate_projection(matrix)
        for overrides in ({"triangles": [[-1, 0, 1]]}, {"vertices": [[math.inf, 1, 1]]}):
            with self.assertRaises(BlockoutError):
                compare([dict(rectangle(), **overrides)], {"body"}, VIEW, target())

    def test_scan_conversion_against_point_in_triangle(self):
        rng = random.Random(13)
        for _ in range(80):
            vertices = [[rng.randrange(-5, 17) * 0.5, rng.randrange(-5, 20) * 0.5, 0] for _ in range(3)]
            a, b, c = vertices

            def det(m, n, x, y):
                return (n[0] - m[0]) * (y - m[1]) - (n[1] - m[1]) * (x - m[0])

            if not det(a, b, c[0], c[1]):
                continue
            part = {"label": "tri", "vertices": vertices, "triangles": [[0, 1, 2]]}
            mask = _raster([part], ["tri"], ORTHO, False, 8, 8, [0, 0, 8, 8])
            for y in range(8):
                for x in range(8):
                    signs = [det(m, n, x + 0.5, y + 0.5) for m, n in ((a, b), (b, c), (c, a))]
                    self.assertEqual(mask[8 * y + x], min(signs) >= 0 or max(signs) <= 0)

    def test_exact_bidirectional_distance(self):
        rng = random.Random(7)
        a = [(rng.randrange(80), rng.randrange(35)) for _ in range(163)]
        b = [(rng.randrange(80), rng.randrange(35)) for _ in range(99)]
        values = sorted(min(math.dist(p, q) for q in other) for points, other in ((a, b), (b, a)) for p in points)
        worst, p95, _ = _distances(a, b)
        self.assertEqual(worst, max(values))
        self.assertEqual(p95, values[math.ceil(0.95 * len(values)) - 1])


if __name__ == "__main__":
    unittest.main()
