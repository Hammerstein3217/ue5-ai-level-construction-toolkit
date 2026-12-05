import copy
from contextlib import nullcontext
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from alct.blockout import BlockoutError, change_summary
from alct.editor import Editor, file_hash, read_path
from alct.geometry import compiled, next_content
from alct_layout.__main__ import Workbench
from alct_layout.author import author
from alct_layout.build import Builder
from alct_layout.design import AGLS, DESIGN_CHECKS
from alct_layout.model import compile_layout, component_alias, geometry
from alct_layout.review import check
from alct_layout.scene import preview_mesh, scene


ROOT = Path(__file__).resolve().parents[1]


class PaperLayoutTest(unittest.TestCase):
    def setUp(self):
        self.layout = read_path(ROOT / "examples/paper_layout.json")

    def measured_layout(self):
        layout = copy.deepcopy(self.layout)
        layout["quality_checks"] = [{"id":"approach_surface","kind":"level","subject":"approach_floor/body",
                                      "points_cm":[[0,0],[150,70],[400,-70]],"elevation_cm":0}]
        return layout

    def audit(self, revise=None):
        return {"checks": [
            {"criterion": key, "status": "revise" if key == revise else "pass",
             "refs": ["junction"], "evidence": "junction has a clear east axis and an off-axis focal volume.",
             "fix": "Move the inlet marker into the entry sightline." if key == revise else ""}
            for key in DESIGN_CHECKS
        ], "playtest": ["Enter junction through the inlet portal and identify the two routes without a UI marker."]}

    def test_roundtrip_compiles_components_with_stable_identity(self):
        original, _ = compile_layout(self.layout)
        edit = json.loads(json.dumps(self.layout))
        edit["structures"][0]["location_cm"][0] += 12
        revised, _ = compile_layout(edit, 2)
        self.assertEqual({k: v["uuid"] for k, v in original["objects"].items()},
                         {k: v["uuid"] for k, v in revised["objects"].items()})
        review = check(self.layout)
        self.assertTrue(review["passed"])
        self.assertEqual(review["routes"][0]["distance_m"], 34.79)

    def test_large_draft_stays_whole_for_preview_review_and_save(self):
        district = {"id": "district", "region": "approach", "label": "District edge", "intent": "Model distant infill",
                    "role": "wall", "location_cm": [0, 0, 0], "components": [
                        {"id": f"wall_{i}", "label": "Infill wall", "location_cm": [12000, 12000, 500],
                         "shape": {"kind": "box", "size_cm": [100, 110 + i, 150]}}
                        for i in range(405)
                    ]}
        self.layout["structures"].append(district)
        content, plan = compile_layout(self.layout)
        self.assertGreater(len(content["definitions"]), 400)
        part_count = sum(len(row["components"]) for row in self.layout["structures"])
        object_count = part_count + len(self.layout["structures"])
        self.assertEqual(len(scene(self.layout)["instances"]), part_count)
        review = check(self.layout)
        self.assertTrue(review["passed"])
        self.assertEqual(review["object_count"], object_count)
        with TemporaryDirectory() as folder:
            project = Path(folder) / "Paper.uproject"
            project.touch()
            builder = Builder(Editor(project, None))
            self.assertEqual(read_path(Path(builder.save(self.layout))), self.layout)
            preview = builder.preview(self.layout, "/Game/Tests/LargePaper", "new")
            self.assertLess(preview["performance"]["ue_actors"], object_count)
            self.layout["ue_build_profile"] = "individual"
            individual = builder.preview(self.layout, "/Game/Tests/LargePaper", "new")
        self.assertEqual(individual["write_batches"], [200, 200, object_count - 400])

        last_batch_aliases = {obj["label"] for obj in plan["objects"][400:]}
        blocker = next(part for part in district["components"]
                       if component_alias(district["id"], part["id"]) in last_batch_aliases)
        link = self.layout["connections"][0]
        a, b = link["points_cm"][:2]
        blocker["location_cm"] = [(x + y) / 2 for x, y in zip(a, b)]
        blocker["location_cm"][2] += 60
        issues = check(self.layout)["issues"]
        self.assertTrue(any(row["code"] == "ROUTE_OBSTRUCTION" and row["id"] == link["id"]
                            and row["actual"]["component"] == blocker["id"] for row in issues))

    def test_saved_draft_api_lists_and_reopens_only_project_layouts(self):
        with TemporaryDirectory() as folder:
            project = Path(folder) / "Paper.uproject"
            project.touch()
            editor = Editor(project, None)
            with Workbench(0, editor) as app:
                Thread(target=app.serve_forever, kwargs={"poll_interval": .02}, daemon=True).start()
                try:
                    def request(path, data=None, *, auth=True):
                        headers = {"Origin": app.origin, "Content-Type": "application/json"}
                        if auth:
                            headers["X-ALCT-Key"] = app.key
                        body = json.dumps(data).encode() if data is not None else None
                        with urlopen(Request(app.origin + path, data=body, headers=headers), timeout=3) as response:
                            return json.load(response)

                    self.assertEqual(request("/api/drafts"), {"drafts": []})
                    self.assertIn("road_car", request("/api/workbench")["detail_kits"])
                    updated = request("/api/detail-kits", {"layout": self.layout, "detail_kits": [
                        {"kind": "road_car", "id": "test_car", "region": "approach", "location_cm": [0, 0, 0]}
                    ]})["layout"]
                    self.assertIn("front_l_tire", {row["id"] for row in updated["structures"][-1]["components"]})
                    self.assertEqual(request("/api/drafts"), {"drafts": []})
                    saved = request("/api/save", {"layout": self.layout})
                    ident = self.layout["id"]
                    self.assertEqual(saved["url"], "/?draft=" + ident)
                    drafts_dir = Path(saved["path"]).parent
                    (drafts_dir / "manifest.json").write_text('{"files": []}', encoding="utf-8")
                    (drafts_dir / "broken.json").write_text('invalid', encoding="utf-8")
                    self.assertEqual([d["id"] for d in request("/api/drafts")["drafts"]], [ident])
                    self.assertEqual(request("/api/drafts/" + ident)["layout"], self.layout)
                    self.assertFalse((project.parent / "Content").exists())
                    for endpoint,auth,code in [("/api/drafts",False,403),
                        ("/api/drafts/" + ident,False,403), ("/api/drafts/absent",True,404),
                        ("/api/drafts/%2e%2e%2fother",True,400)]:
                        with self.assertRaises(HTTPError) as caught:
                            request(endpoint, auth=auth)
                        self.assertEqual(caught.exception.code, code)
                finally:
                    app.shutdown()
                    app.pool.shutdown()

    def test_component_color_roundtrips_and_changes_only_appearance(self):
        content, first = compile_layout(self.layout)
        component = scene(self.layout)["instances"][0]
        alias = component["alias"]
        uuid = content["objects"][alias]["uuid"]
        original = content["objects"][alias]["color_hex"]
        self.assertEqual(component["color_hex"], original)

        def patch_color(value):
            return {"schema_version":"2.0", "request_id":"paint", "expected_revision":1,
                    "ops":[{"op":"object.transform", "target":uuid, "set":{"color_hex":value}}]}

        updated = next_content("paper_sluice_station", content, patch_color("#4D829A"))
        second = compiled("paper_sluice_station", 2, updated)
        changes = change_summary(first, second)
        self.assertEqual(changes["update"], [uuid])
        self.assertFalse(changes["rebuild"])
        self.assertEqual(updated["objects"][alias]["color_hex"], "#4D829A")
        cleared = next_content("paper_sluice_station", updated, patch_color(None))
        self.assertNotIn("color_hex", cleared["objects"][alias])
        with self.assertRaisesRegex(BlockoutError, "color_hex"):
            next_content("paper_sluice_station", content, patch_color("light blue"))

        self.layout["structures"][0]["components"][0]["material_path"] = "/Game/Example/Material"
        with self.assertRaisesRegex(BlockoutError, "material_path"):
            compile_layout(self.layout)

    def test_example_stairs_meet_landing_and_side_walls(self):
        _, plan = compile_layout(self.layout)
        parts = {(part["structure"], part["component"]):part for part in geometry(self.layout, plan)}
        flight = parts["return_stairs", "steps"]
        landing = parts["gallery_floor", "body"]
        left = parts["pump_n", "wall_1"]
        right = parts["pump_n", "wall_2"]
        self.assertEqual(flight["z"][1], landing["z"][1])
        self.assertEqual(max(y for x,y in flight["polygon"]), min(y for x,y in landing["polygon"]))
        self.assertEqual(min(x for x,y in flight["polygon"]), max(x for x,y in left["polygon"]))
        self.assertEqual(max(x for x,y in flight["polygon"]), min(x for x,y in right["polygon"]))

    def test_viewport_scene_preserves_elevation_and_uses_reusable_meshes(self):
        layout = copy.deepcopy(self.layout)
        layout["structures"][0]["location_cm"][2] += 500
        layout["structures"][0]["yaw_deg"] = 90
        preview = scene(layout)
        floor = next(p for p in preview["instances"] if p["structure"] == layout["structures"][0]["id"])
        self.assertEqual(floor["position"][2], 483)
        self.assertAlmostEqual(floor["basis"][0][1], 1)
        floors = [p for p in preview["instances"] if p["role"] == "floor"]
        self.assertLess(len(preview["meshes"]), len(preview["instances"]))
        self.assertEqual(len(preview["meshes"][floors[0]["mesh"]]["triangles"]), 12)

    def test_viewport_cap_respects_opening_and_recess(self):
        box = [[0, 0], [10, 0], [10, 10], [0, 10]]
        hole = [[2, 2], [4, 2], [4, 4], [2, 4]]
        recess = [[6, 6], [8, 6], [8, 8], [6, 8]]
        preview = preview_mesh({"kind": "extrusion", "height_cm": 4,
                                "outline_cm": box, "holes_cm": [hole],
                                "recesses": [{"outline_cm": recess, "side": "end", "depth_cm": 1}]}, None)
        covers = {}
        for indices in preview["triangles"]:
            a, b, c = (preview["vertices"][i] for i in indices)
            if a[2] == b[2] == c[2]:
                area = abs((b[0]-a[0])*(c[1]-a[1])-(c[0]-a[0])*(b[1]-a[1]))/2
                covers[a[2]] = covers.get(a[2], 0) + area
        self.assertEqual(covers, {0: 96, 3: 4, 4: 92})

    def test_review_flags_narrow_gap_wrong_scale_empty_region_and_floating_prop(self):
        self.layout["metrics"]["capsule_height_cm"] = 110
        self.layout["connections"][0]["width_cm"] = 40
        self.layout["regions"][3]["bounds_cm"][3] = 10000
        next(x for x in self.layout["structures"] if x["id"] == "pump_service")["location_cm"][2] += 45
        metric = read_path(ROOT / "examples/paper_layout.json")["metrics"]
        report = check(self.layout, metric)
        codes = {i["code"] for i in report["issues"]}
        self.assertTrue({"PROJECT_METRIC", "PORTAL_SIZE", "EMPTY_SPAN", "FLOATING_STRUCTURE"} <= codes)
        self.assertFalse(report["passed"])

    def test_bare_hall_cannot_pass_with_a_small_named_landmark(self):
        layout = copy.deepcopy(self.layout)
        hall = next(r for r in layout["regions"] if r["id"] == "junction")
        hall["open_space_reason"] = "作为停留区保留空间。"
        marker = next(s for s in layout["structures"] if s["id"] == "inlet_basin")
        marker["components"] = [{"id": "token", "label": "小柱", "location_cm": [0, 0, 55],
                                "shape": {"kind": "box", "size_cm": [28, 28, 110]}}]
        layout["structures"] = [s for s in layout["structures"] if s["id"] != "filter_island"]
        report = check(layout)
        self.assertFalse(report["passed"])
        self.assertTrue(any(i["code"] == "EMPTY_SPAN" and i["id"] == "junction" for i in report["issues"]))

    def test_failed_layout_goes_back_to_author_with_issue_and_target(self):
        draft = self.measured_layout()
        failed = copy.deepcopy(draft)
        failed["connections"][0]["width_cm"] = 30
        drafts = iter((failed, draft, self.audit()))
        prompts = []

        def fake_cli(args, **kwargs):
            prompts.append(kwargs["input"])
            output = Path(args[args.index("--output-last-message") + 1])
            output.write_text(json.dumps(next(drafts)), encoding="utf-8")
            return subprocess.CompletedProcess(args, 0, "", "")

        with (
            patch("alct_layout.author.shutil.which", return_value="codex"),
            patch("alct_layout.author.subprocess.run", side_effect=fake_cli),
        ):
            report = author("sample brief", None, self.layout["metrics"])
        self.assertEqual([row["passed"] for row in report["attempts"]], [False, True])
        self.assertIn("PORTAL_SIZE", prompts[1])
        self.assertIn('"actual": [30, 245]', prompts[1])
        self.assertIn('"expected": [160, 225]', prompts[1])
        self.assertIn("independent paper design review", prompts[2])

    def test_design_feedback_triggers_revision_even_when_geometry_passes(self):
        draft = self.measured_layout()
        updated = copy.deepcopy(draft)
        updated["intent"] += " The inlet marker visibly establishes the main axis."
        drafts = iter((draft, self.audit("wayfinding"), updated, self.audit()))
        prompts = []

        def fake_author(args, folder, output, prompt):
            prompts.append(prompt)
            return copy.deepcopy(next(drafts))

        with (patch("alct_layout.author.shutil.which", return_value="codex"),
              patch("alct_layout.author.ask_codex", side_effect=fake_author)):
            result = author("sample brief", None, self.layout["metrics"])
        self.assertEqual([x["score"] for x in result["attempts"]], [100, 100])
        self.assertEqual([x["passed"] for x in result["attempts"]], [False, True])
        self.assertIn("Move the inlet marker into the entry sightline.", prompts[2])
        self.assertIn("AI 设计与审查方法", prompts[0])
        self.assertEqual(result["review"]["design_review"]["status"], "passed")

    def test_author_expands_kits_before_validation_and_independent_audit(self):
        draft = self.measured_layout()
        draft["detail_kits"] = [{"kind": "road_car", "id": "parked", "region": "approach", "location_cm": [0, 600, 0]}]
        with (patch("alct_layout.author.shutil.which", return_value="codex"),
              patch("alct_layout.author.ask_codex", side_effect=[draft, self.audit()]) as request):
            result = author("Add one parked car beside the approach", None, self.layout["metrics"], max_attempts=1)
        self.assertTrue(result["review"]["geometry_passed"], result["review"]["issues"])
        self.assertNotIn("detail_kits", result["layout"])
        self.assertIn("Available detail kit dimensions", request.call_args_list[0].args[3])
        self.assertIn('"id": "front_l_tire"', request.call_args_list[1].args[3])

    def test_design_audit_blocks_same_snapshot_in_builder_after_reload(self):
        draft = self.measured_layout()
        audit = self.audit("wayfinding")
        with (patch("alct_layout.author.shutil.which", return_value="codex"),
              patch("alct_layout.author.ask_codex", side_effect=[draft, audit])):
            result = author("sample brief", None, self.layout["metrics"], max_attempts=1)
        self.assertTrue(result["review"]["geometry_passed"])
        self.assertFalse(result["review"]["passed"])
        with TemporaryDirectory() as folder:
            path = Path(folder) / "Paper.uproject"
            path.touch()
            editor = Editor(path, None)
            Builder(editor).record_audit(result)
            builder = Builder(editor)
            self.assertEqual(builder.review(draft)["design_review"]["status"], "needs_revision")
            with self.assertRaises(BlockoutError) as error:
                builder.preview(draft, "/Game/Levels/Paper", "new")
            self.assertEqual(error.exception.details["code"], "REVIEW_FAILED")

    def test_agls_floor_sizes_distinguish_minimum_from_recommendation(self):
        passage = self.layout["connections"][0]
        passage.update(clearance_profile="double_door", width_cm=170)
        r = check(self.layout, profile=AGLS)
        self.assertFalse(r["passed"])
        self.assertTrue(any(x["code"] == "PROJECT_CLEARANCE" and x["expected"] == [180, 210] for x in r["issues"]))
        passage["width_cm"] = 185
        r = check(self.layout, profile=AGLS)
        self.assertTrue(r["passed"])
        self.assertTrue(any(x["code"] == "PROJECT_CLEARANCE_RECOMMENDATION" and x["severity"] == "warning"
                            for x in r["issues"]))

    def test_stale_approval_does_not_write_level(self):
        with TemporaryDirectory() as d:
            project = Path(d) / "Paper.uproject"
            project.touch()
            editor = Editor(project, None)
            builder = Builder(editor)
            target = "/Game/Renovation/Paper"
            snapshot = builder.preview(self.layout, target, "new")
            self.layout["intent"] += " A changed review note."
            with self.assertRaises(BlockoutError) as error:
                builder.commit(self.layout, target, "new", snapshot["approval"])
            self.assertEqual(error.exception.details["code"], "STALE_APPROVAL")
            self.assertFalse(editor.level_file(target).exists())

    def test_build_reports_stages_and_stops_before_finalize_on_reload_failure(self):
        with TemporaryDirectory() as d:
            project = Path(d) / "Paper.uproject"
            project.touch()
            editor = Editor(project, None)
            builder = Builder(editor)
            target = "/Game/Tests/PaperProgress"
            package = editor.level_file(target)
            package.parent.mkdir(parents=True)
            approval = builder.preview(self.layout, target, "new")["approval"]
            events = []
            fail_verify = True

            def run_editor(action, **kwargs):
                events.append("ue_" + action)
                if action == "apply":
                    package.write_text("commandlet fixture", encoding="utf-8")
                    return {"package_sha256": file_hash(package)}
                if fail_verify:
                    raise BlockoutError("EDITOR_FAILED", "Expected reload failure.")
                return {"actor_count": len(kwargs["plan"]["objects"])}

            with (patch.object(editor, "apply_lock", side_effect=nullcontext),
                  patch.object(editor, "run", side_effect=run_editor)):
                with self.assertRaisesRegex(BlockoutError, "Expected reload failure"):
                    builder.commit(self.layout, target, "new", approval, progress=events.append)
                self.assertEqual(events, ["prepare", "apply", "ue_apply", "verify", "ue_verify"])
                self.assertFalse(package.exists())
                fail_verify = False
                events.clear()
                result = builder.commit(self.layout, target, "new", approval, progress=events.append)
            self.assertEqual(events, ["prepare", "apply", "ue_apply", "verify", "ue_verify", "finalize"])
            self.assertEqual(result["map"], target)
            self.assertGreater(result["verification"]["actor_count"], 0)
            self.assertTrue(package.exists())


if __name__ == "__main__":
    unittest.main()
