import copy
import math
import unittest

from alct.blockout import BlockoutError, check_holes, paired_sections
from alct.geometry import compiled, stable_id
from alct.mesh_data import checked_shell, ue_faces, valid_shell
from alct.quality import evaluate_checks
from alct.solid_check import check_surface
from alct.tessellation import preview_mesh
from alct_layout.ue_cluster import batch_shape, combine_shells


def build(shape):
    source = {"definitions": {"part": shape}, "objects": {
        "unit": {"uuid": stable_id("audit", "unit"), "definition": "part", "location_cm": [0, 0, 0]}}}
    return compiled("audit", 1, source)


def clearance(plan, points):
    result = evaluate_checks(plan, [{
        "id": "test", "kind": "clearance", "subject": plan["objects"][0]["id"], "points_cm": points}])
    return [s["passed"] for s in result["checks"][0]["samples"]]


def square(radius=10, x=0, y=0):
    return [[x+i*radius, y+j*radius] for i, j in [(-1, -1), (1, -1), (1, 1), (-1, 1)]]


def loft(top, **cuts):
    return {"kind": "profile_loft", "sections": [
        {"outline_cm": square(), "z_cm": 0}, {"outline_cm": top, "z_cm": 5}], **cuts}


def tetrahedra(*parts):
    mesh = dict(kind="mesh", vertices_cm=[], triangles=[])
    for offset, scale, reverse in parts:
        base = len(mesh["vertices_cm"])
        for point in [[0, 0, 0], [4, 0, 0], [0, 4, 0], [0, 0, 4]]:
            mesh["vertices_cm"].append([offset+scale*x for x in point])
        for face in [[0, 1, 2], [0, 3, 1], [1, 3, 2], [2, 3, 0]]:
            mesh["triangles"].append([base+i for i in (face[::-1] if reverse else face)])
    return mesh


class LoftSurfaceTests(unittest.TestCase):
    def test_fixed_diagonal_and_explicit_feature_correspondence(self):
        s = square()
        hole = [square(.45, 7.5, 7.5)]
        straight = loft(s, holes_cm=hole)
        crossed = loft(s[1:]+s[:1], holes_cm=hole)
        build(straight)
        with self.assertRaisesRegex(BlockoutError, "corresponding.*intersection"):
            build(crossed)
        with self.assertRaisesRegex(BlockoutError, "loft walls"):
            clearance({"objects": [{"shape": crossed, "id": "test", "location_cm": [0]*3}]}, [[7.5, 7.5, 2.5]])
        # The other shift triangulates differently and remains legal. The
        # caller's intentional twist must not be silently re-indexed.
        twist = loft(s[-1:]+s[:-1], holes_cm=hole)
        build(twist)
        self.assertEqual(paired_sections(twist["sections"]), twist["sections"])
        crossed["sections"][0]["point_ids"] = list("abcd")
        crossed["sections"][1]["point_ids"] = list("bcda")
        snapshot = copy.deepcopy(crossed)
        self.assertTrue(clearance(build(crossed), [[7.5, 7.5, 2.5]])[0])
        self.assertEqual(preview_mesh(straight, None), preview_mesh(crossed, None))
        self.assertEqual(crossed, snapshot)

    def test_no_guessing_on_partial_or_reordered_labels(self):
        shape = loft(square())
        shape["sections"][0]["point_ids"] = list("abcd")
        for names in (None, [], list("bacd"), list("abcx"), list("abcc"), ["", "b", "c", "d"]):
            with self.subTest(names=names):
                if names is not None:
                    shape["sections"][1]["point_ids"] = names
                with self.assertRaisesRegex(BlockoutError, "point_ids"):
                    build(shape)

    def test_hole_and_recess_against_actual_triangulated_walls(self):
        angle = math.radians(30)
        c, s = math.cos(angle), math.sin(angle)
        top = [[x*c-y*s, x*s+y*c] for x, y in square()]
        cut = square(.2, 9, 3)
        # Both authored levels contain the cut. Wall triangles enter its
        # volume between the levels even though the loft alone is simple.
        self.assertTrue(check_holes(square(), [cut]) and check_holes(top, [cut]))
        build(loft(top))
        with self.assertRaisesRegex(BlockoutError, "obstructs"):
            build(loft(top, holes_cm=[cut]))
        pocket = dict(side="start", outline_cm=cut, depth_cm=.1)
        build(loft(top, recesses=[pocket]))
        pocket["depth_cm"] = 1
        with self.assertRaisesRegex(BlockoutError, "obstructs"):
            build(loft(top, recesses=[pocket]))

    def test_concave_clockwise_loft(self):
        loop = [[0, 0], [0, 6], [3, 6], [3, 3], [6, 3], [6, 0]]
        shape = loft(loop, holes_cm=[square(.3, 1, 1)])
        shape["sections"][0]["outline_cm"] = loop
        self.assertEqual(clearance(build(shape), [[1, 1, 2], [5, 5, 2], [1, 3, 2]]), [True, True, False])


class SolidSurfaceTests(unittest.TestCase):
    outer = (0, 1, False)

    def test_zero_volume_and_invalidated_cache(self):
        mesh = tetrahedra(self.outer)
        build(mesh)
        mesh["vertices_cm"][-1] = [3, 3, 0]
        self.assertFalse(valid_shell(mesh["vertices_cm"], mesh["triangles"]))
        with self.assertRaisesRegex(BlockoutError, "Zero signed volume"):
            build(mesh)

    def test_interpenetration_rejected_in_compiler_and_raw_quality(self):
        mesh = tetrahedra(self.outer, (.8, 1, False))
        with self.assertRaisesRegex(BlockoutError, "intersection"):
            build(mesh)
        raw = {"objects": [{"shape": mesh, "id": "body", "location_cm": [0, 0, 0]}]}
        with self.assertRaisesRegex(BlockoutError, "intersection"):
            clearance(raw, [[1.2, 1.2, 1.2]])
        with self.assertRaisesRegex(ValueError, "intersection"):
            ue_faces(mesh["vertices_cm"], mesh["triangles"])

    def test_cavity_and_island_after_full_reversal(self):
        mesh = tetrahedra(self.outer, (.45, .3, True), (.6, .05, False))
        points = [[.2]*3, [.55]*3, [.64]*3, [3]*3, [0, 1, 1], [.45, .55, .55]]
        expected = [False, True, False, True, False, False]
        self.assertEqual(clearance(build(mesh), points), expected)
        faces = copy.deepcopy(mesh["triangles"])
        shells = checked_shell(mesh["vertices_cm"], faces)
        self.assertEqual([depth for _, _, depth in shells], [0, 1, 2])
        self.assertAlmostEqual(sum(volume for _, volume, _ in shells), -64/6*(1-.3**3+.05**3))
        mesh["triangles"] = [[a, c, b] for a, b, c in faces]
        self.assertEqual(clearance(build(mesh), points), expected)
        self.assertEqual(ue_faces(mesh["vertices_cm"], mesh["triangles"]), faces)
        with self.assertRaisesRegex(BlockoutError, "opposite winding"):
            build(tetrahedra(self.outer, (.45, .3, False)))

    def test_nested_bounds_are_insufficient_for_containment(self):
        # The other small tetrahedron is inside the AABB yet wholly beyond
        # the outer slanted face. Both are positive solids.
        mesh = tetrahedra(self.outer, (2, .2, False))
        self.assertEqual(clearance(build(mesh), [[2.1]*3, [1.8]*3]), [False, True])

    def test_vertex_pinch_and_unwelded_contact(self):
        mesh = tetrahedra(self.outer, (0, -1, True))
        del mesh["vertices_cm"][4]
        for face in mesh["triangles"][4:]:
            face[:] = [0 if i == 4 else i-1 for i in face]
        with self.assertRaisesRegex(BlockoutError, "face fans"):
            build(mesh)
        vertices = [[0, 0, 0], [4, 0, 0], [0, 4, 0], [1, 1, 0], [1, 1, 2], [2, 1, 2]]
        with self.assertRaisesRegex(ValueError, "contact"):
            check_surface(vertices, [[0, 1, 2], [3, 4, 5]])
        vertices[3][2] = 1e-14
        check_surface(vertices, [[0, 1, 2], [3, 4, 5]])

    def test_coplanar_and_incident_overlap(self):
        vs = [[0, 0, 0], [3, 0, 0], [0, 3, 0], [1, 1, 0], [2, .5, 0], [1, -2, 0], [3, 3, 0]]
        for other in ([0, 1, 3], [0, 3, 4], [3, 4, 6]):
            with self.subTest(face=other), self.assertRaisesRegex(ValueError, "intersection"):
                check_surface(vs, [[0, 1, 2], other])
        check_surface(vs, [[0, 1, 2], [1, 0, 5]])
        vs[5] = [4, -2, 0]
        check_surface(vs, [[0, 1, 2], [1, 5, 6]])

    def test_cluster_never_moves_duplicate_positions(self):
        mesh = tetrahedra(self.outer)
        shell = (mesh["vertices_cm"], mesh["triangles"])
        self.assertIsNone(combine_shells([shell, shell], (0, 0, 0)))

    def test_grouped_boxes_keep_exact_footprints_and_drop_internal_faces(self):
        def box(lo, hi):
            shape = preview_mesh({"kind": "box"}, (lo, hi))
            return shape["vertices"], [(a, c, b) for a, b, c in shape["triangles"]]

        base = box([-3, -3, 0], [3, 3, 2])
        post = box([-1, -1, 2], [1, 1, 7])
        body = batch_shape([base, post], [0, 0, 0])
        shells = checked_shell(body["vertices_cm"], body["triangles"])
        self.assertEqual(len(shells), 1)
        self.assertAlmostEqual(shells[0][1], -(6*6*2 + 2*2*5))
        # A horizontal area at the shared footprint would be an internal cap.
        from alct.quality import heights_at
        triangles = [[body["vertices_cm"][i] for i in face] for face in body["triangles"]]
        self.assertEqual(heights_at(triangles, 0, 0), [0, 7])
        self.assertEqual(heights_at(triangles, 2, 0), [0, 2])
        self.assertIsNone(batch_shape([base, box([3, -1, 2], [5, 1, 7])], [0, 0, 0]))
        self.assertIsNone(batch_shape([base, box([3, 3, 2], [5, 5, 7])], [0, 0, 0]))
        post_points, post_faces = post
        raised = ([(x, y, z+1e-8) for x, y, z in post_points], post_faces)
        separated = batch_shape([base, raised], [0, 0, 0])
        self.assertEqual(len(checked_shell(separated["vertices_cm"], separated["triangles"])), 2)

    def test_large_box_partition_falls_back_to_individual_parts(self):
        # All extents are different and nested. The intersecting partition
        # would grow cubically even though there are only 20 source boxes.
        shells = []
        for i in range(1, 21):
            box = preview_mesh({"kind": "box"}, ([-i]*3, [i]*3))
            shells.append((box["vertices"], box["triangles"]))
        self.assertIsNone(batch_shape(shells, (0, 0, 0)))
