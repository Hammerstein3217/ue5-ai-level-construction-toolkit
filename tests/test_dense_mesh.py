import json
from pathlib import Path
import struct
import unittest

from alct.blockout import BlockoutError, digest
from alct.evaluator import evaluate
from alct.extensions.photo_prop import MESH_HEADER, MESH_MAGIC, mesh_buffer_faces, mesh_buffer_layout
from alct.geometry import blank, compiled, next_content, stable_id
from alct.mesh_data import valid_shell
from alct_layout.ue_cluster import cluster


class DenseMeshTests(unittest.TestCase):
    def test_sweep_above_old_section_and_mesh_limits(self):
        tube = {"kind": "tube_sweep", "outer_radius_cm": 4, "inner_radius_cm": 3,
                "path_cm": [[0, 0, i * 10] for i in range(40)], "sides": 128}
        shape = evaluate(tube)
        self.assertEqual(len(shape["vertices_cm"]), 10240)
        self.assertTrue(valid_shell(shape["vertices_cm"], shape["triangles"]))
        for sides in (7, 9.5, 1 << 31):
            with self.assertRaises(BlockoutError):
                evaluate({**tube, "sides": sides})

    def test_sdf_explicit_mesh_and_topology_edits_above_old_limits(self):
        source = evaluate({"kind": "sdf", "bounds_cm": [-180, -180, -180, 180, 180, 180], "cell_cm": 10,
                           "field": {"op": "sphere", "center_cm": [0, 0, 0], "radius_cm": 164}})
        vertices, triangles = source["vertices_cm"], source["triangles"]
        self.assertGreater(len(vertices), 8192)
        self.assertGreater(len(triangles), 16384)
        batch = {"schema_version": "2.0", "expected_revision": 0, "request_id": "dense", "ops": [
            {"op": "shape.define", "id": "shell", "shape": source},
            {"op": "object.create", "id": "body", "definition": "shell", "location_cm": [0, 0, 0]},
            {"op": "mesh.move_vertices", "target": "body", "shape_sha256": digest(source),
             "indices": list(range(len(vertices))), "delta_cm": [10, 0, 0]},
        ]}
        state = next_content("unit", blank(), batch)
        moved = state["definitions"][state["objects"]["body"]["definition"]]
        self.assertEqual(moved["vertices_cm"][-1][0], vertices[-1][0] + 10)
        split = {"op": "mesh.split_face", "target": "body", "shape_sha256": digest(moved),
                 "index": len(triangles) - 1}
        edited = next_content("unit", state, {**batch, "request_id": "split", "expected_revision": 1, "ops": [split]})
        shape = compiled("unit", 2, edited)["objects"][0]["shape"]
        self.assertEqual(len(shape["vertices_cm"]), len(vertices) + 1)
        self.assertEqual(len(shape["triangles"]), len(triangles) + 2)
        with self.assertRaisesRegex(BlockoutError, "Face index is out of range"):
            next_content("unit", state, {**batch, "ops": [{**split, "index": len(triangles)}]})
        with self.assertRaisesRegex(BlockoutError, "unique vertex indices"):
            next_content("unit", state, {**batch, "ops": [
                {**batch["ops"][-1], "shape_sha256": digest(moved), "indices": [len(vertices)]}
            ]})

    def test_invalid_shells_remain_invalid(self):
        vertices = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]]
        faces = [[0, 1, 2], [0, 3, 1], [1, 3, 2], [2, 3, 0]]
        self.assertTrue(valid_shell(vertices, faces))
        self.assertFalse(valid_shell(vertices + [[1, 1, 1]], faces))
        self.assertFalse(valid_shell(vertices, faces + faces))
        for invalid in ([2, 0, 3], [0, 1, 2], [0, 1, 4], [2, 3, -1], [2, 3, False], [2, 3, 2]):
            self.assertFalse(valid_shell(vertices, faces[:-1] + [invalid]))

    def test_explicit_actor_group_preserves_one_mesh(self):
        layout = {"id": "unit", "structures": [{"id": "rack", "role": "structure"}],
                  "ue_actor_groups": [{"id": "rack_group", "structures": ["rack"]}]}
        source = {"definitions": {"frame": {"kind": "anchor"}, "box": {"kind": "box", "size_cm": [2, 2, 2]}},
                  "objects": {"s_rack": {"uuid": stable_id("unit", "rack"), "definition": "frame",
                                         "location_cm": [0, 0, 0]}}}
        for i in range(1400):
            name = f"bar_{i}"
            source["objects"][name] = {"uuid": stable_id("unit", name), "parent": "s_rack",
                                       "definition": "box", "location_cm": [i * 3, 0, 0]}
        cooked, plan, counts = cluster(layout, source, 1, combine_boxes=False)
        self.assertEqual(counts["actor_reduction"], 1399)
        self.assertEqual(len(cooked["objects"]), 2)
        mesh, = [obj["shape"] for obj in plan["objects"] if obj["shape"]["kind"] == "mesh"]
        self.assertEqual((len(mesh["vertices_cm"]), len(mesh["triangles"])), (11200, 16800))

    def test_schemas_leave_mesh_counts_and_indices_to_topology_validation(self):
        root = Path(__file__).resolve().parents[1] / "schema"
        mesh = json.loads((root / "blockout-1.0.json").read_text(encoding="utf-8"))["$defs"]["mesh"]["properties"]
        self.assertNotIn("maxItems", mesh["vertices_cm"])
        self.assertNotIn("maxItems", mesh["triangles"])
        self.assertNotIn("maximum", mesh["triangles"]["items"]["items"])
        ops = json.loads((root / "geometry-2.0.json").read_text(encoding="utf-8"))["$defs"]["operation"]["oneOf"]
        by_name = {row["properties"]["op"]["const"]: row["properties"] for row in ops if "op" in row["properties"]}
        move = by_name["mesh.move_vertices"]["indices"]
        self.assertNotIn("maxItems", move)
        self.assertNotIn("maximum", move["items"])
        self.assertNotIn("maximum", by_name["mesh.split_face"]["index"])

    def test_photo_buffer_checks_physical_bounds_not_old_budgets(self):
        vertices, triangles = 900001, 1800002
        header = MESH_HEADER.pack(MESH_MAGIC, vertices, triangles)
        size = len(header) + 16 * vertices + 12 * triangles
        self.assertEqual(mesh_buffer_layout(header, size)[:2], (vertices, triangles))
        for bad, length in ((header[:-1], size), (header, size - 1), (header, size + 1),
                            (MESH_HEADER.pack(MESH_MAGIC, 1 << 31, 4), len(header) + (16 << 31) + 48)):
            with self.assertRaises(BlockoutError):
                mesh_buffer_layout(bad, length)
        self.assertEqual(list(mesh_buffer_faces(struct.pack("<III", 0, 1, 900000), vertices)), [(0, 1, 900000)])
        for index in (vertices, 0xffffffff):
            with self.assertRaises(BlockoutError):
                list(mesh_buffer_faces(struct.pack("<III", 0, 1, index), vertices))
