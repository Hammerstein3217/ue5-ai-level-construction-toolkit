import copy
import json
from pathlib import Path
import tempfile
import unittest

from alct.blockout import BlockoutError, change_summary, compact_changes, digest, map_path, validate_plan
from alct.editor import Editor, file_hash, write_json


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "blockout_lab.json"


class BlockoutPlanTests(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads(EXAMPLE.read_text(encoding="utf-8"))

    def test_example_and_invalid_shape(self):
        self.assertEqual(map_path(validate_plan(self.plan)), "/Game/Levels/Testing/ALCT/blockout_lab_r001")
        self.plan["objects"][0]["shape"] = {
            "kind": "extrusion", "height_cm": 100,
            "outline_cm": [[0, 0], [100, 100], [100, 0], [0, 100]],
        }
        with self.assertRaisesRegex(BlockoutError, "simple 3- to 192-point"):
            validate_plan(self.plan)

    def test_profile_holes_require_open_space_between_rings(self):
        shape = {
            "kind": "extrusion", "height_cm": 0.4,
            "outline_cm": [[0, 0], [8, 0], [8, 3], [0, 3]],
            "holes_cm": [[[1, 1], [4, 1], [4, 2], [1, 2]]],
        }
        self.plan["objects"][0]["shape"] = shape
        self.plan["objects"][0]["roll_deg"] = -90
        validate_plan(self.plan)
        shape["holes_cm"].append([[3, 1.5], [5, 1.5], [5, 2.5], [3, 2.5]])
        with self.assertRaisesRegex(BlockoutError, "disjoint"):
            validate_plan(self.plan)

    def test_attachment_validates_forward_references_and_rejects_cycles(self):
        child, parent = self.plan["objects"][:2]
        child["parent_id"] = parent["id"]
        parent["shape"] = {"kind": "anchor"}
        validate_plan(self.plan)
        parent["parent_id"] = child["id"]
        with self.assertRaisesRegex(BlockoutError, "cycle"):
            validate_plan(self.plan)

    def test_loft_sections_and_recesses(self):
        contour = [[0, 0], [8, 0], [8, 4], [0, 4]]
        sections = [{"z_cm": z, "outline_cm": copy.deepcopy(contour)} for z in (0, 0.3, 1)]
        floor = {"outline_cm": [[2, 1], [6, 1], [6, 2], [2, 2]], "side": "end", "depth_cm": 0.2}
        self.plan["objects"][0]["shape"] = {"kind": "profile_loft", "sections": sections, "recesses": [floor]}
        validate_plan(self.plan)
        floor["depth_cm"] = 1
        with self.assertRaisesRegex(BlockoutError, "within the depth"):
            validate_plan(self.plan)
        floor["depth_cm"] = 0.2
        sections[1]["outline_cm"].reverse()
        with self.assertRaisesRegex(BlockoutError, "corresponding"):
            validate_plan(self.plan)

    def test_duplicate_or_nonfinite_object(self):
        self.plan["objects"][1]["id"] = self.plan["objects"][0]["id"]
        with self.assertRaisesRegex(BlockoutError, "unique"):
            validate_plan(self.plan)
        self.plan["objects"][0]["location_cm"][0] = float("nan")
        with self.assertRaisesRegex(BlockoutError, "location_cm"):
            validate_plan(self.plan)

    def test_shape_change_and_transform_change(self):
        second = copy.deepcopy(self.plan)
        second["revision"] = 2
        second["objects"][0]["shape"]["size_cm"][0] += 10
        second["objects"][1]["location_cm"][0] += 10
        removed = second["objects"].pop()
        delta = change_summary(self.plan, validate_plan(second))
        self.assertEqual(delta["rebuild"], [self.plan["objects"][0]["id"]])
        self.assertEqual(delta["update"], [self.plan["objects"][1]["id"]])
        self.assertEqual(delta["remove"], [removed["id"]])
        self.assertEqual(len(delta["unchanged"]), len(self.plan["objects"]) - 3)

    def test_receipt_rejects_external_change(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "AGLS.uproject"
            project.write_text("{}", encoding="utf-8")
            editor = Editor(project, None)
            package = map_path(self.plan)
            path = editor.level_file(package)
            path.parent.mkdir(parents=True)
            path.write_bytes(b"saved generated map")
            receipt = editor.receipt_path(package)
            receipt.parent.mkdir(parents=True)
            write_json(receipt, {
                "plan": self.plan, "plan_sha256": digest(self.plan), "package_sha256": file_hash(path),
            })
            second = {**self.plan, "revision": 2}
            self.assertEqual(editor.preview(second)["base_sha256"], file_hash(path))
            path.write_bytes(b"edited by designer")
            with self.assertRaises(BlockoutError) as raised:
                editor.preview(second)
            self.assertEqual(raised.exception.details["code"], "EXTERNAL_EDIT")
            self.assertEqual(path.read_bytes(), b"edited by designer")
            self.assertFalse(editor.level_file(map_path(second)).exists())

    def test_preview_keeps_default_output_small(self):
        delta = change_summary(None, self.plan)
        compact = compact_changes(delta)
        self.assertEqual(compact["counts"]["create"], 15)
        self.assertEqual(len(compact["ids"]["create"]), 6)
        self.assertEqual(compact_changes(delta, details=True)["ids"]["create"], delta["create"])
