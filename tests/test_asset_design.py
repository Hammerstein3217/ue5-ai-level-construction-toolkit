"""Source decisions, cross-section fidelity and graybox review safety."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from alct import design, graybox
from alct.blockout import BlockoutError, digest
from alct.editor import Editor, read_path, write_json, file_hash
from alct.game_asset import prepare, publish


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
REVIEWED = EXAMPLES / "reviewed_socket.asset.json"


class DesignTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        project = self.root / "Test.uproject"
        project.write_text("{}")
        self.ed = Editor(project, None)
        self.path = self.root / "part.json"
        self.group = dict(objects=["body"], form="primitive", basis="specified", evidence="thin section",
                          reason="flat rectangular sides", size_cm=[12, 3, 5], tolerance_cm=.1)
        self.cfg = dict(schema_version="1.0", name="Part", materials={"Paint": {}},
                        source={"shape": {"kind": "box", "size_cm": [12, 3, 5]}},
                        design=dict(use="closeup", groups={"housing": self.group}))

    def job(self, **kw):
        write_json(self.path, {**self.cfg, **kw})
        return prepare(self.ed, self.path)[0]

    def test_desktop_passes_graybox_review_to_build(self):
        from alct_layout import live

        config = self.root / "desktop.json"
        write_json(config, {"project": str(self.ed.project), "editor": None})
        note = "Checked the side profile against the reference."
        argv = ["alct-cli", "--config", str(config), "asset", "build", str(self.path),
                "--quality", "hero", "--reviewed", "this-round", "--review-note", note]
        with patch("sys.argv", argv), patch("alct.game_asset.publish", return_value={}) as build, \
                patch("builtins.print"):
            live.main()
        self.assertEqual(build.call_args.args[0].project, self.ed.project)
        self.assertEqual(build.call_args.args[1:], (self.path, "build"))
        self.assertEqual(build.call_args.kwargs, dict(quality="hero", reviewed="this-round", review_note=note))

    def test_quality_routing(self):
        for use in design.USES:
            self.cfg["design"]["use"] = use
            self.assertEqual("hero" in self.job(), use in design.NEAR)
            self.assertNotIn("hero", self.job(quality="standard"))
            self.assertIn("hero", self.job(quality="hero"))
        self.assertNotIn("hero", prepare(self.ed, REVIEWED, quality="standard")[0])
        self.assertNotIn("part_bevels", prepare(self.ed, REVIEWED, quality="standard")[0]["finish"])
        self.assertIn("hero", prepare(self.ed, REVIEWED)[0])

    def test_plan_and_bevel_settings_change_signature(self):
        first = self.job()["signature"]
        self.group["tolerance_cm"] = .01
        second = self.job()["signature"]
        self.assertNotEqual(first, second)
        self.assertNotEqual(second, self.job(finish={"part_bevels": {"body":{"bevel_cm": .01}}})["signature"])

    def test_plan_integrity(self):
        for override in (dict(objects=["body", "body"]), dict(objects=["unknown"]), dict(basis="guess"),
                         dict(tolerance_cm=-1), dict(form="varying"), dict(form="shell"), dict(evidence=""),
                         dict(reason="  "), dict(form="assembly"), dict(probes=[{"axis":"t"}]),
                         dict(probes=[dict(axis="x", at_cm=[0,0], hits_cm=[1,0])])):
            with self.subTest(override=override), self.assertRaises(BlockoutError):
                self.job(design={"use":"showcase","groups":{"item":{**self.group, **override}}})
        for config in (None, {}, {"use":"closeup"}, {"use":"x"}, {"use":"closeup","groups":{}}):
            with self.assertRaises(BlockoutError):
                self.job(design=config)

    def test_real_sections_required_for_curved_forms(self):
        cfg = copy.deepcopy(read_path(REVIEWED))
        cfg["source"]["batch"] = str(EXAMPLES / "pipe_socket.geometry.json")
        tube = cfg["design"]["groups"]["neck"]
        tube["probes"][1] = tube["probes"][0]
        with self.assertRaisesRegex(BlockoutError, "distinct"):
            self.job(**cfg)

    def test_bevel_keys_and_values(self):
        for value in (None, {"missing":{"bevel_cm":0}}, {"body":{}}, {"body":{"bevel_segments":True}},
                      {"body":{"bevel_cm":-1}}, {"body":{"bevel_segments":1.5}}, {"body":{"part_bevels":{}}}):
            with self.subTest(value=value), self.assertRaises(BlockoutError):
                self.job(finish={"part_bevels":value})

    def test_equal_side_silhouette_different_depth(self):
        # The same two front/back squares, with a different spacing along Y.
        self.group["probes"] = [dict(axis="y", at_cm=[0,0], hits_cm=[-1.5,1.5])]
        for depth, ok in ((3,True),(2,False)):
            points = [[x,y,z] for y in (-depth/2,depth/2) for x,z in ((-6,-2.5),(-6,2.5),(6,2.5),(6,-2.5))]
            tri = [[0,1,2],[0,2,3],[4,6,5],[4,7,6]]
            result = design.measure(self.cfg["design"], [dict(label="body",vertices=points,triangles=tri)])
            self.assertEqual([r["passed"] for r in result], [ok,ok])
            self.assertEqual(len(result[1]["actual_cm"]), 2)  # two split faces on a common diagonal

    def test_blind_recess_cannot_pass_as_a_through_hole(self):
        self.group["probes"] = [dict(axis="z", at_cm=[.1,.1], hits_cm=[])]
        parts = [dict(label="body",vertices=[[0,0,3],[1,0,3],[0,1,3]],triangles=[[0,1,2]])]
        result = design.measure(self.cfg["design"], parts)[-1]
        self.assertFalse(result["passed"])
        self.assertEqual(result["actual_cm"], [3])

    def test_planned_build_stops_before_worker(self):
        self.job()
        with patch.object(Editor, "run") as worker, self.assertRaises(BlockoutError) as err:
            publish(self.ed, self.path, "build")
        worker.assert_not_called()
        self.assertEqual(err.exception.details["code"], "GRAYBOX_REQUIRED")

    def test_review_binds_source_design_and_pixels(self):
        job = self.job()
        root = self.ed.saved / "graybox"
        folder = root / "case" / "graybox"
        folder.mkdir(parents=True)
        source = self.root / "source.json"
        source.write_bytes(b"geometry")
        frame = folder / "side.png"
        frame.write_bytes(b"image")
        report = dict(run="case", signature=job["signature"], passed=True, source_sha256=file_hash(source),
                      views=[dict(file=frame.name, sha256=file_hash(frame))], checks=[])
        token = digest(report)
        write_json(folder / "report.json", report)
        write_json(root / (token + ".json"), {"run":"case"})

        def accept(target):
            return graybox.verify(self.ed, target, source, token, "inspected sections")

        self.assertTrue(accept(job)["reviewed"])
        with self.assertRaises(BlockoutError):
            accept({**job, "signature":"other"})
        source.write_bytes(b"changed")
        with self.assertRaises(BlockoutError):
            accept(job)
        source.write_bytes(b"geometry")
        frame.write_bytes(b"edited")
        with self.assertRaises(BlockoutError):
            accept(job)
        frame.write_bytes(b"image")
        write_json(folder / "report.json", {**report, "passed":False})
        with self.assertRaises(BlockoutError):
            accept(job)
