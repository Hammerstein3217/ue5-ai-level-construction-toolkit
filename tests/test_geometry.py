import unittest

from alct.blockout import BlockoutError, canonical, change_summary, digest, object_write_batches
from alct.evaluator import evaluate
from alct.geometry import blank, compiled, next_content
from alct.heightfield import HEIGHT_ZERO, heights, sample


TETRA = {"kind": "mesh", "vertices_cm": [[0, 0, 0], [100, 0, 0], [0, 100, 0], [0, 0, 100]],
         "triangles": [[0, 1, 2], [0, 3, 1], [1, 3, 2], [2, 3, 0]]}


def change(content, request, *operations):
    return next_content("unit", content, {"schema_version": "2.0", "expected_revision": 0,
                                          "request_id": request, "ops": list(operations)})


class GeometryTests(unittest.TestCase):
    def test_large_geometry_request_batches_only_changed_objects(self):
        definition = {"op": "shape.define", "id": "block", "shape": {"kind": "box", "size_cm": [50, 50, 50]}}
        creates = [{"op": "object.create", "id": f"block_{i}", "definition": "block", "location_cm": [i * 100, 0, 0]}
                   for i in range(230)]
        state = change(blank(), "large", definition, *creates)
        first = compiled("unit", 1, state)
        self.assertEqual([len(batch) for batch in object_write_batches(first, change_summary(None, first))], [200, 30])

        revised = change(state, "revision", {"op": "object.delete", "target": "block_228"},
                         {"op": "object.transform", "target": "block_229", "set": {"location_cm": [0, 100, 0]}})
        second = compiled("unit", 2, revised)
        batch, = object_write_batches(second, change_summary(first, second))
        self.assertEqual(batch[0], (state["objects"]["block_228"]["uuid"], None))
        self.assertEqual(batch[1][0], state["objects"]["block_229"]["uuid"])
        self.assertEqual(batch[1][1]["location_cm"], [0, 100, 0])

    def test_patch_by_uuid_isolated_and_source_retained(self):
        state = change(blank(), "initial",
                       {"op": "shape.define", "id": "common", "shape": {"kind": "sphere", "radius_cm": 80}},
                       {"op": "object.create", "id": "a", "definition": "common", "location_cm": [0, 0, 0]},
                       {"op": "object.instance", "id": "b", "source": "a", "location_cm": [200, 0, 0]})
        identity = state["objects"]["a"]["uuid"]
        edited = change(state, "isolated",
                        {"op": "shape.patch", "target": identity, "scope": "instance", "set": {"radius_cm": 82}},
                        {"op": "shape.patch", "target": identity, "scope": "instance", "set": {"radius_cm": 84}})
        self.assertEqual(len(edited["definitions"]), 2)
        self.assertEqual(edited["objects"]["a"]["uuid"], identity)
        self.assertEqual(edited["definitions"][edited["objects"]["a"]["definition"]]["radius_cm"], 84)
        self.assertEqual(edited["definitions"][edited["objects"]["b"]["definition"]]["radius_cm"], 80)
        self.assertEqual(state["objects"]["a"]["definition"], "common")

    def test_topology_stale_selection(self):
        state = change(blank(), "initial",
                       {"op": "shape.define", "id": "mesh", "shape": TETRA},
                       {"op": "object.create", "id": "mesh", "definition": "mesh", "location_cm": [0, 0, 0]})
        op = {"op": "mesh.split_face", "target": "mesh", "index": 2, "shape_sha256": digest(TETRA)}
        edited = change(state, "split", op)
        new = edited["definitions"][edited["objects"]["mesh"]["definition"]]
        self.assertEqual((len(new["vertices_cm"]), len(new["triangles"])), (5, 6))
        with self.assertRaises(BlockoutError) as caught:
            change(edited, "old_selection", op)
        self.assertEqual(caught.exception.details["code"], "STALE_SELECTION")
        self.assertEqual(caught.exception.details["op_index"], 0)

    def test_radial_deformation_keeps_unaffected_vertices_and_topology(self):
        generated = evaluate({"kind": "radial_deform", "base": TETRA,
                              "controls": [{"center_cm": [0, 0, 100], "radius_cm": 60, "delta_cm": [0, 0, 20]}]})
        self.assertEqual(generated["vertices_cm"][:3], TETRA["vertices_cm"][:3])
        self.assertEqual(generated["vertices_cm"][3], [0, 0, 120])
        self.assertEqual(generated["triangles"], TETRA["triangles"])

    def test_sdf_clipping_and_budget(self):
        shape = {"kind": "sdf", "field": {"op": "sphere", "center_cm": [0, 0, 0], "radius_cm": 12},
                 "bounds_cm": [-10, -10, -10, 10, 10, 10], "cell_cm": 2}
        for variant, code in ((shape, "SDF_CLIPPED"), ({**shape, "cell_cm": 0.1}, "BUDGET_EXCEEDED")):
            with self.assertRaises(BlockoutError) as caught:
                evaluate(variant)
            self.assertEqual(caught.exception.details["code"], code)

    def test_exact_right_angle_sweep_from_acceptance_report(self):
        tube = {"kind": "tube_sweep", "path_cm": [[0, 0, 0], [200, 0, 0], [350, 150, 100], [300, 100, 250]],
                "outer_radius_cm": 30, "inner_radius_cm": 22, "sides": 24}
        generated = evaluate(tube)
        self.assertEqual(len(generated["vertices_cm"]), 192)
        self.assertEqual(len(generated["triangles"]), 384)
        change(blank(), "right_angle", {"op": "shape.define", "id": "tube", "shape": tube})
        obtuse = {**tube, "path_cm": tube["path_cm"][:3] + [[300, 100, 249.99]]}
        with self.assertRaisesRegex(BlockoutError, "above 90 degrees"):
            evaluate(obtuse)

    def test_sdf_grid_aligned_cave_from_acceptance_report(self):
        first = {"op": "sphere", "center_cm": [-110, 0, 105], "radius_cm": 129}
        middle = {"op": "sphere", "center_cm": [0, 5, 115], "radius_cm": 147}
        last = {"op": "sphere", "center_cm": [125, -10, 95], "radius_cm": 116}
        lobes = {"op": "smooth_union", "a": first, "b": middle, "radius_cm": 36}
        rock = {"op": "smooth_union", "a": lobes, "b": last, "radius_cm": 36}
        lower = {"op": "box", "center_cm": [0, 0, 60], "half_size_cm": [46, 230, 31]}
        upper = {"op": "box", "center_cm": [7, 0, 92], "half_size_cm": [40, 230, 21]}
        shape = {"kind": "sdf", "bounds_cm": [-283, -182, -65, 285, 182, 285], "cell_cm": 18,
                 "field": {"op": "subtract", "a": rock, "b": {"op": "union", "a": lower, "b": upper}}}
        generated = evaluate(shape)
        self.assertEqual(len(generated["vertices_cm"]), 6632)
        self.assertEqual(len(generated["triangles"]), 13264)
        change(blank(), "grid_aligned", {"op": "shape.define", "id": "cave", "shape": shape})

    def test_terrain_patch_range_and_failed_batch_does_not_change_source(self):
        state = change(blank(), "ground",
                       {"op": "terrain.create", "origin_cm": [0, 0, 0], "quads": [63, 63],
                        "cell_cm": 100, "base_cm": 20})
        patch = {"op": "terrain.patch", "mode": "raise", "bounds": [10, 10, 12, 12],
                 "value_cm": 10, "falloff_cells": 1}
        edited = change(state, "patch", patch)
        grid = heights(canonical(edited["heightfield"]))
        self.assertEqual(grid[11 * 64 + 11], HEIGHT_ZERO + 30)
        self.assertEqual(grid[10 * 64 + 10], HEIGHT_ZERO + 20)
        station = sample(edited["heightfield"], [1050, 1050])
        self.assertEqual(station["height_cm"], 22.5)
        self.assertGreater(station["slope_deg"], 0)
        with self.assertRaises(BlockoutError) as caught:
            change(state, "overflow", patch, {**patch, "value_cm": 32767})
        self.assertEqual(caught.exception.details["op_index"], 1)
        self.assertEqual(state["heightfield"]["patches"], [])

    def test_unimplemented_operation_is_explicit(self):
        with self.assertRaises(BlockoutError) as caught:
            change(blank(), "invalid", {"op": "layout.plan"})
        self.assertEqual(caught.exception.details["code"], "UNSUPPORTED_CAPABILITY")
