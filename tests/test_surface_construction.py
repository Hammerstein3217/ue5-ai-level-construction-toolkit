"""Exercise the published example and the Geometry 2.0 compiler, not a second generator."""

import copy
import json
import math
from pathlib import Path
import unittest

from alct.blockout import BlockoutError
from alct.evaluator import evaluate
from alct.geometry import blank, compiled, next_content
from alct.mesh_data import checked_shell, ue_faces
from alct.quality import heights_at


ROOT = Path(__file__).resolve().parents[1]
BATCH = json.loads((ROOT / "examples/surface_construction.json").read_text(encoding="utf-8"))
DUCT, PANEL, COVER = [row["shape"] for row in BATCH["ops"][:3]]
SQUARE = [[-3, -3], [3, -3], [3, 3], [-3, 3]]
STRAIGHT = dict(kind="profile_sweep", path_cm=[[0, 0, 0], [0, 0, 12]],
                first_axis=[1, 0, 0], profiles_cm=[SQUARE])
PLANE = dict(kind="bezier_patch", control_points_cm=[[[x, y, 0] for x in range(0, 31, 10)]
                                                   for y in range(0, 31, 10)],
             thickness_cm=2, segments=[3, 2])


def trace(mesh, x, y):
    vertices = mesh["vertices_cm"]
    triangles = ((vertices[i] for i in tri) for tri in mesh["triangles"])
    return heights_at(triangles, x, y)


def volume(mesh):
    shell, = checked_shell(mesh["vertices_cm"], mesh["triangles"])
    return -shell[1]


class SurfaceTests(unittest.TestCase):
    def test_batch_compiles_to_connected_outward_meshes(self):
        plan = compiled("surface", 1, next_content("surface", blank(), BATCH))
        for obj in plan["objects"]:
            with self.subTest(obj=obj["label"]):
                shape = obj["shape"]
                self.assertEqual(shape["kind"], "mesh")
                self.assertGreater(volume(shape), 0)
                self.assertEqual(ue_faces(shape["vertices_cm"], shape["triangles"]), shape["triangles"])
                self.assertIn("normal_angle_deg", shape)

    def test_sweep_wall_and_solid_caps(self):
        solid = evaluate(STRAIGHT)
        shell = evaluate(dict(STRAIGHT, wall_cm=1))
        self.assertAlmostEqual(volume(solid), 36*12)
        self.assertAlmostEqual(volume(shell), (36-16)*12)
        self.assertEqual(trace(solid, 0, 0), [0, 12])
        self.assertEqual(trace(shell, 0, 0), [])
        self.assertEqual(trace(shell, 2.5, 0), [0, 12])
        reversed_shape = dict(STRAIGHT, profiles_cm=[SQUARE[::-1]], wall_cm=1)
        self.assertEqual(shell, evaluate(reversed_shape))

    def test_concave_ear_clipping(self):
        profile = [[0, 0], [6, 0], [6, 2], [2, 2], [2, 6], [0, 6]]
        solid = evaluate(dict(STRAIGHT, profiles_cm=[profile]))
        self.assertAlmostEqual(volume(solid), 20*12)
        self.assertEqual(trace(solid, 4, 4), [])
        self.assertEqual(trace(solid, 1, 4), [0, 12])

    def test_irregular_inset_retains_minimum_wall_and_rejects_collapse(self):
        profile = [[0, 0], [15, 0], [15, 6], [8, 6], [8, 15], [0, 15]]
        shell = dict(STRAIGHT, profiles_cm=[profile], wall_cm=.05)
        mesh = evaluate(shell)
        self.assertAlmostEqual(volume(mesh), 35.88)
        self.assertEqual(trace(mesh, 8-.025, 9), [0, 12])
        self.assertEqual(trace(mesh, 8-.075, 9), [])
        for w in (.049999, 3, 3.5):
            with self.subTest(w=w), self.assertRaises(BlockoutError):
                evaluate(dict(shell, wall_cm=w))

    def test_thin_twisted_wall_and_intersection(self):
        def twisted(angle):
            s, c = math.sin(angle), math.cos(angle)
            end = [[c*x-s*y, s*x+c*y] for x, y in SQUARE]
            return dict(STRAIGHT, wall_cm=.05, profiles_cm=[SQUARE, end])

        self.assertGreater(volume(evaluate(twisted(.2))), 0)
        with self.assertRaisesRegex(BlockoutError, "intersection|contact"):
            evaluate(twisted(math.pi/2))

    def test_nonlocal_intersection_with_four_right_angle_bends(self):
        loop = [[0, 0, 0], [0, 0, 30], [30, 0, 30], [30, 0, -10], [0, 0, -10], [0, 0, 12]]
        with self.assertRaisesRegex(BlockoutError, "intersection|contact"):
            evaluate(dict(STRAIGHT, path_cm=loop, wall_cm=.5))

    def test_section_offsets_and_transport(self):
        vertices = evaluate(DUCT)["vertices_cm"]
        for i, (center, width, height) in enumerate(zip(DUCT["path_cm"], (14, 14, 12, 10), (10, 10, 8, 6))):
            a, b, c, d, e, f, g, h = vertices[i*8:i*8 + 8]
            self.assertAlmostEqual(math.dist(a, b), width)
            self.assertAlmostEqual(math.dist(b, c), height)
            self.assertAlmostEqual(math.dist(e, f), width - 2)
            self.assertAlmostEqual(math.dist(f, g), height - 2)
            self.assertAlmostEqual(math.dist([(x+y)/2 for x, y in zip(a, c)], center), 0)
            self.assertAlmostEqual(math.dist(a, e), math.sqrt(2))
            self.assertEqual(a[1], b[1])
            self.assertEqual(d[1], h[1] + 1)

    def test_selected_corners_only_and_measured_radii(self):
        vertices = evaluate(COVER)["vertices_cm"]
        self.assertEqual(vertices[:2], [[-12, -8, 0], [12, -8, 0]])
        for i, x in ((2, 7), (11, -7)):
            for p in vertices[i:i+9]:
                self.assertAlmostEqual(math.dist(p, [x, 3, 0]), 5)
        for i in range(20):
            self.assertAlmostEqual(math.dist(vertices[i+40], vertices[i]), 24)

    def test_patch_normals_are_not_an_axis_extrusion(self):
        mesh = evaluate(dict(PANEL, cuts=[]))
        # At u=v=0, dP/du = (48,0,12), dP/dv = (0,30,6).
        normal = (-.25, -.2, 1)
        target = [a-2*n/math.hypot(*normal) for a, n in zip([-24, -15, 0], normal)]
        self.assertLess(min(math.dist(v, target) for v in mesh["vertices_cm"]), 1.e-10)
        self.assertEqual(trace(mesh, 0, 0), [2.5, 4.5])

    def test_curved_hole_and_recess(self):
        mesh = evaluate(PANEL)
        self.assertEqual(trace(mesh, -12, 0), [])
        floor = trace(mesh, 12, 0)
        self.assertEqual(len(floor), 2)
        self.assertAlmostEqual(floor[1], 2.942, places=3)
        self.assertGreater(floor[1] - floor[0], 1.15)
        self.assertEqual(trace(mesh, 0, 0), [2.5, 4.5])

    def test_hidden_fold_even_between_two_samples(self):
        # The four corners and their sampled normals match a flat rectangle.
        # Its continuous cubic parameterization folds between the endpoints.
        net = [[[x, y, 0] for x in (0, 20, -10, 10)] for y in range(0, 31, 10)]
        for segments in ([1, 1], [4, 3]):
            with self.subTest(segments=segments), self.assertRaises(BlockoutError):
                evaluate(dict(PLANE, control_points_cm=net, segments=segments))
        # A globally reversed authoring direction is valid and flips the back side.
        other_side = evaluate(dict(PLANE, control_points_cm=PLANE["control_points_cm"][::-1]))
        self.assertEqual(trace(other_side, 10, 10), [0, 2])

    def test_minimum_material_left_under_recess(self):
        cut = dict(kind="recess", uv_bounds=[.25, .25, .75, .75], depth_cm=.1)
        thin = dict(PLANE, thickness_cm=.15, cuts=[cut])
        self.assertEqual(trace(evaluate(thin), 15, 15), [-.15, -.1])
        with self.assertRaises(BlockoutError):
            evaluate(dict(thin, thickness_cm=.149999))

    def test_cut_boundaries_are_inserted_exactly_between_grid_points(self):
        rect = [.21, .22, .29, .45]
        recess = {"kind": "recess", "uv_bounds": rect, "depth_cm": .8}
        mesh = evaluate(dict(PLANE, cuts=[recess]))
        self.assertAlmostEqual(volume(mesh), 30*30*2 - 30*.08*30*.23*.8)
        self.assertEqual(trace(mesh, 7.5, 11), [-2, -.8])
        self.assertEqual(trace(mesh, 6, 11), [-2, 0])
        self.assertEqual(trace(mesh, 9, 11), [-2, 0])

    def test_local_edit_leaves_shared_geometry_and_ids_stable(self):
        initial = copy.deepcopy(BATCH)
        initial["ops"].append({"op": "object.instance", "id": "copy", "source": "curved_panel",
                               "location_cm": [0, 80, 20]})
        before = next_content("surface", blank(), initial)
        cuts = copy.deepcopy(PANEL["cuts"])
        cuts[1]["depth_cm"] = 1.2
        update = dict(schema_version="2.0", request_id="deepen", expected_revision=1,
                      ops=[{"op": "shape.patch", "scope": "instance", "target": "copy", "set": {"cuts": cuts}}])
        after = next_content("surface", before, update)
        self.assertEqual(before["definitions"]["panel"], after["definitions"]["panel"])
        self.assertEqual(before["objects"]["copy"]["uuid"], after["objects"]["copy"]["uuid"])
        rows = {obj["label"]: obj["shape"] for obj in compiled("surface", 2, after)["objects"]}
        self.assertEqual(rows["curved_panel"]["triangles"], rows["copy"]["triangles"])
        self.assertLess(trace(rows["copy"], 12, 0)[1], trace(rows["curved_panel"], 12, 0)[1])
        self.assertEqual(trace(rows["copy"], -12, 0), [])
        self.assertEqual(trace(rows["curved_panel"], 0, 0), trace(rows["copy"], 0, 0))

    def test_deform_supports_constructed_bases(self):
        for base in (PLANE, STRAIGHT):
            with self.subTest(base=base["kind"]):
                result = evaluate(dict(kind="radial_deform", base=base, controls=[
                    dict(center_cm=[0, 0, 0], radius_cm=10, delta_cm=[0, 0, 1])]))
                self.assertNotEqual(result["vertices_cm"], evaluate(base)["vertices_cm"])
                self.assertGreater(volume(result), 0)

    def test_reject_bad_sweeps_without_deleting_features(self):
        for bad in (dict(profiles_cm=[SQUARE, SQUARE[::-1]]), dict(profiles_cm=[SQUARE, SQUARE[:3]]),
                    dict(profiles_cm=[]), dict(first_axis=[0, 0, 1]), dict(wall_cm=3.1), dict(wall_cm=0),
                    dict(fillets=[dict(index=1, radius_cm=4, segments=4)]*2),
                    dict(fillets=[dict(index=2, radius_cm=8, segments=3)]),
                    dict(path_cm=[[0, 0, 0], [0, 0, 1], [1, 0, 1]]),
                    dict(path_cm=[[0, 0, 0], [0, 0, 5], [0, 0, 0]])):
            with self.subTest(bad=bad), self.assertRaises(BlockoutError):
                evaluate(dict(STRAIGHT, **bad))

    def test_reject_invalid_or_collapsed_patch(self):
        hole = PANEL["cuts"][0]
        for bad in (dict(control_points_cm=[[[0, 0, 0]]*4]*4), dict(segments=[0, 4]),
                    dict(thickness_cm=0), dict(thickness_cm=1000),
                    dict(cuts=[hole, hole]), dict(cuts=[dict(hole, depth_cm=1)]),
                    dict(cuts=[dict(hole, kind="recess", depth_cm=1.99)]),
                    dict(cuts=[dict(hole, uv_bounds=[0, .1, .2, .5])])):
            with self.subTest(bad=bad), self.assertRaises(BlockoutError):
                evaluate(dict(PANEL, **bad))


if __name__ == "__main__":
    unittest.main()
