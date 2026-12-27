"""Use authored drawings and deliberately deficient meshes, without requiring UE or an internet connection."""

import shutil
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from alct import graybox, reference
from alct.blockout import BlockoutError, digest
from alct.editor import Editor, read_path, write_json
from alct.game_asset import prepare
from alct.reference_image import write_png

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def grille(missing=False):
    """Independent triangle fixture including a side edge. No geometry generated from the reference."""
    points, faces = [], []

    def quad(a, b, c, d):
        n = len(points)
        points.extend((a, b, c, d))
        faces.extend([[n, n + 1, n + 2], [n, n + 2, n + 3]])

    def plane(x1, y1, x2, y2):
        quad([x1, y1, 0], [x2, y1, 0], [x2, y2, 0], [x1, y2, 0])

    plane(-10, -4, 10, -2)
    plane(-10, 2, 10, 4)
    for x, y in [(-10, -6.5), (-5.5, -0.5), (0.5, 5.5), (6.5, 10)]:
        plane(x, -2, y, 2)
    if missing:
        plane(-0.5, -2, 0.5, 2)
    quad([-10, -4, 0], [10, -4, 0], [10, -4, 1], [-10, -4, 1])
    return [{"label": "body", "vertices": points, "triangles": faces}]


class StudyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for file in EXAMPLES.glob("grille*"):
            shutil.copyfile(file, self.root / file.name)
        project = self.root / "Test.uproject"
        project.write_text("{}")
        self.ed = Editor(project, None)
        self.study = self.root / "grille.study.json"
        self.data = read_path(self.study)
        self.path = self.root / "grille.asset.json"
        self.recipe = read_path(self.path)

    def bind(self, quality=None):
        write_json(self.path, self.recipe)
        return prepare(self.ed, self.path, quality=quality)[0]

    def analyze(self):
        write_json(self.study, self.data)
        return reference.analyze(self.study)

    def test_two_views_and_auto_sections(self):
        info = self.analyze()
        self.assertTrue(info["ready"])
        self.assertEqual(self.recipe["design"]["reference"], info["binding"])
        self.assertEqual(info["observations"]["face"]["features"]["holes"], 3)
        self.assertEqual(info["observations"]["face"]["sections"][0]["count"], 4)
        self.assertEqual(info["decisions"]["panel"]["method"], "extrusion")
        self.assertEqual(info, self.analyze())
        for quality in ("standard", "hero"):
            job = self.bind(quality)
            root = self.root / quality
            root.mkdir()
            r = reference.evaluate(job, grille(), root, "source")
            self.assertTrue(r["passed"])
            reference.verify_result(root, r, job, "source")
            (root / r["views"]["face"]["overlay"]).write_bytes(b"corrupt")
            with self.assertRaisesRegex(BlockoutError, "overlay changed"):
                reference.verify_result(root, r, job, "source")

    def test_missing_local_feature_above_global_threshold(self):
        job = self.bind()
        result = reference.evaluate(job, grille(True), self.root, "game_mesh")
        self.assertFalse(result["passed"])
        view = result["views"]["face"]
        self.assertGreater(view["iou"], 0.96)
        self.assertEqual(view["hole_delta"], -1)
        self.assertFalse(view["lines"][0]["passed"])
        self.assertTrue(result["views"]["edge"]["passed"])
        with self.assertRaises(BlockoutError) as err:
            reference.enforce(result, self.root)
        self.assertEqual(err.exception.details["failed"][0]["group"], "panel")

    def test_immutable_target_and_data_after_prepare(self):
        job = self.bind()
        self.data["views"]["face"]["min_iou"] = 0.9
        self.assertNotEqual(job["design"]["reference"]["lock"], self.analyze()["lock"])
        with self.assertRaisesRegex(BlockoutError, "changed"):
            self.bind()
        with self.assertRaisesRegex(BlockoutError, "changed"):
            reference.evaluate(job, grille(), self.root, "graybox")

    def test_changed_image_during_build(self):
        job = self.bind()
        write_png(self.root / "changed.png", 50, 50, b"\x05" * 7500)
        shutil.copyfile(self.root / "changed.png", self.root / "grille-edge.png")
        with self.assertRaisesRegex(BlockoutError, "changed"):
            reference.evaluate(job, grille(), self.root, "graybox")

    def test_isolation_diagnoses_occlusion_without_changing_verdict(self):
        job = self.bind()
        job["slots"]["neighbor"] = "Paint"
        blocker = {
            "label": "neighbor",
            "vertices": [[-4, -3, -1], [-1, -3, -1], [-4, 3, -1]],
            "triangles": [[0, 1, 2]],
        }
        report = reference.evaluate(job, grille() + [blocker], self.root, "graybox")
        self.assertFalse(report["passed"])
        self.assertEqual(report["views"]["face"]["inspect"], "occlusion")
        self.assertTrue(report["views"]["face"]["isolated"]["passed"])
        self.assertTrue(report["views"]["edge"]["passed"])
        self.assertFalse(report["research"]["enabled"])

    def test_identification_and_angle_limits(self):
        del self.data["views"]["edge"]
        self.data["views"]["copy"] = deepcopy(self.data["views"]["face"])
        self.data["parts"]["panel"]["confidence"] = "tentative"
        self.assertFalse(self.analyze()["ready"])
        self.data["parts"]["panel"]["uncertainty"] = "Identity and depth estimated."
        a = self.analyze()
        self.assertTrue(a["ready"])
        self.assertFalse(a["decisions"]["panel"]["independent_angles"])
        self.assertTrue(a["limitations"])
        del self.data["parts"]["panel"]["traits"]
        self.assertFalse(self.analyze()["ready"])

    def test_decisions_and_explicit_overrides(self):
        p = self.data["parts"]["panel"]
        p["method"] = "mesh"
        with self.assertRaisesRegex(BlockoutError, "compatible"):
            self.analyze()
        p["reason"] = "Separate perimeter control required."
        self.recipe["design"]["reference"] = self.analyze()["binding"]
        with self.assertRaisesRegex(BlockoutError, "expected mesh"):
            self.bind()
        p["traits"].append("variable_section")
        with self.assertRaisesRegex(BlockoutError, "contradictory"):
            self.analyze()
        p["traits"].remove("constant_section")
        self.assertEqual(self.analyze()["decisions"]["panel"]["form"], "varying")

    def test_qualitative_evidence_cannot_be_a_measuring_target(self):
        self.data["subject"] = {"name": "Studio grille", "kind": "real", "variant": "Mk II"}
        face = self.data["views"]["face"]
        face.update(origin="structure", url="https://example.org/ref", match="family only")
        with self.assertRaisesRegex(BlockoutError, "analogy"):
            self.analyze()
        face.update(origin="instance", variant="Mk I")
        with self.assertRaisesRegex(BlockoutError, "variant"):
            self.analyze()
        face["variant"] = "Mk II"
        self.assertTrue(self.analyze()["ready"])
        self.data["subject"]["search"] = "provided_only"
        with self.assertRaisesRegex(BlockoutError, "disabled"):
            self.analyze()

    def test_discovery_avoids_implicit_network(self):
        data = read_path(EXAMPLES / "camera.research.json")
        with patch("alct.reference_search._request") as get:
            result = reference.discover(data)
            self.assertEqual({q["purpose"] for q in result["queries"]}, {"instance", "structure"})
            data["subject"]["search"] = "offline"
            self.assertFalse(reference.discover(data, online=True)["enabled"])
            get.assert_not_called()

    def test_analysis_prompts_for_unseen_side(self):
        study = self.data
        study["subject"] = {"name": "Monitor", "kind": "real", "variant": "MK III"}
        study["parts"]["panel"]["uncertainty"] = "Back is not visible"
        del study["views"]["edge"]
        report = self.analyze()
        self.assertTrue(report["ready"])
        self.assertTrue(
            any("end view" in q["query"] and "MK III" in q["query"] for q in report["research"]["queries"])
        )

    def test_semantic_cuts_and_group_alignment(self):
        self.recipe["source"]["shape"].pop("holes_cm")
        with self.assertRaisesRegex(BlockoutError, "declared opening"):
            self.bind()
        p = self.data["parts"]["panel"]
        p["traits"] = ["curved_path", "variable_section"]
        self.assertEqual(self.analyze()["decisions"]["panel"]["method"], "profile_sweep")
        self.recipe["design"]["reference"] = self.analyze()["binding"]
        with self.assertRaisesRegex(BlockoutError, "requires sweep"):
            self.bind()

    def test_unmeasured_analogues_and_uncalibrated_photos(self):
        face = self.data["views"]["face"]
        self.data["views"] = {
            "unknown": {
                "file": face["file"],
                "group": "panel",
                "origin": "structure",
                "match": "generic only",
                "url": "https://example.org/part",
            }
        }
        report = self.analyze()
        self.assertFalse(report["ready"])
        self.assertFalse(report["observations"]["unknown"]["quantitative"])
        self.assertEqual(report["decisions"]["panel"]["targets"], [])

    def test_public_candidate_cannot_be_bound_to_unknown_variant(self):
        self.data["subject"] = {"name": "Example", "kind": "unknown"}
        self.data["views"]["edge"].update(origin="instance", url="https://example.org/maybe", match="speculative")
        with self.assertRaisesRegex(BlockoutError, "identity"):
            self.analyze()

    def test_disallow_repeated_pattern_without_crossing_line(self):
        del self.data["views"]["face"]
        p = self.data["parts"]["panel"]
        p["uncertainty"] = "Front opening positions not measured."
        self.assertFalse(self.analyze()["ready"])
        self.data["views"]["edge"]["lines"] = [{"axis": "x", "at": 2, "tolerance_px": 0.5}]
        with self.assertRaisesRegex(BlockoutError, "misses"):
            self.analyze()

    def test_report_and_frames_are_bound_to_graybox_token(self):
        job = self.bind()
        root = self.ed.saved / "graybox"
        parent = root / "case"
        parent.mkdir(parents=True)
        source = parent / "source.json"
        write_json(source, {"parts": grille()})
        # Test fixture only has the lower plane. Skip the separate two-hit depth probe.
        job["design"]["groups"]["panel"]["probes"] = []

        def worker(*_):
            directory = parent / "graybox"
            views = [{"name": name, "passed": True} for name in ("side", "end", "top", "oblique", "focus_0")]
            for v in views:
                (directory / (v["name"] + ".png")).write_bytes(b"frame")
            write_json(directory / "views.json", views)

        with patch("alct.hero.run_worker", worker), patch("alct.hero._png"):
            gray = graybox.evaluate(parent, job, None)
        self.assertEqual(digest(read_path(gray["report"])), gray["token"])
        write_json(root / (gray["token"] + ".json"), {"run": "case"})
        self.assertTrue(graybox.verify(self.ed, job, source, gray["token"], "inspected")["reviewed"])
        path = Path(gray["reference"])
        write_json(path, {})
        with self.assertRaisesRegex(BlockoutError, "stale"):
            graybox.verify(self.ed, job, source, gray["token"], "inspected")
