import copy
from contextlib import nullcontext
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from alct.blockout import BlockoutError, change_summary
from alct.detail_kits import KITS, expand_detail_kits
from alct.editor import Editor, file_hash, read_path
from alct.geometry import compiled, next_content
from alct_layout.__main__ import Workbench
from alct_layout.author import author
from alct_layout.build import Builder
from alct_layout.design import AGLS, DESIGN_CHECKS
from alct_layout.model import compile_layout, component_alias, geometry
from alct_layout.review import check
from alct_layout.scene import preview_mesh, scene
from alct_layout.task_profiles import TASK_PROFILES
from alct_layout.ue_cluster import cluster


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

    def city_plan(self, refs=()):
        return {
            "preserve": ["Keep the surveyed approach elevation."],
            "unknowns": ["Public access to the side courtyard is unconfirmed."],
            "decisions": [{"id": "public_entry", "priority": "P0", "basis": "brief", "refs": list(refs),
                           "evidence": "The public route needs an entrance separate from deliveries.",
                           "change": "Keep the front approach on the main path and service access at its side.",
                           "check": "Close the service gate and trace the public approach independently."}],
            "ue_checks": ["Walk from the street with the gate closed and reach the public entrance."],
        }

    def test_roundtrip_compiles_components_with_stable_identity(self):
        original, _ = compile_layout(self.layout)
        profile_schema = read_path(ROOT / "schema/paper-layout-1.0.json")["properties"]["task_profile"]
        self.assertEqual(set(profile_schema["enum"]), set(TASK_PROFILES))
        profiled, _ = compile_layout({**self.layout, "task_profile": "interior@1"})
        self.assertEqual(profiled, original)
        edit = json.loads(json.dumps(self.layout))
        edit["structures"][0]["location_cm"][0] += 12
        revised, _ = compile_layout(edit, 2)
        self.assertEqual({k: v["uuid"] for k, v in original["objects"].items()},
                         {k: v["uuid"] for k, v in revised["objects"].items()})
        review = check(self.layout)
        self.assertTrue(review["passed"])
        self.assertEqual(review["routes"][0]["distance_m"], 34.79)

    def test_explicit_actor_group_bakes_source_poses_and_respects_materials(self):
        layout=copy.deepcopy(self.layout)
        # A concave unholed prism tests cap triangulation without losing its edge or topology.
        shape={"kind":"extrusion","outline_cm":[[0,0],[300,0],[300,100],[120,100],[120,240],[0,240]],
               "height_cm":20}
        roads=[
            {"id":"road_"+str(i),"region":"approach","label":"Road "+str(i),"intent":"Editable paving",
             "role":"floor","location_cm":[3900+i*800,500,0],"yaw_deg":i*30,"components":[
                 {"id":"body","label":"paving","location_cm":[50,0,-20],"pitch_deg":i*3,
                  "shape":shape,"color_hex":"#777777" if i<2 else "#888888"}
             ]} for i in range(3)
        ]
        layout["structures"].extend(roads)
        base,_=compile_layout(layout)
        layout["ue_actor_groups"]=[{"id":"road_main","structures":[row["id"] for row in roads]}]
        content,original=compile_layout(layout)
        self.assertEqual(content,base)
        cooked,plan,performance=cluster(layout,content,1,combine_boxes=False)
        self.assertEqual(performance["actor_groups"],[{"id":"road_main","source_actors":3,"ue_actors":2}])
        self.assertEqual(performance["actor_reduction"],1)
        name,mesh=next((k,v) for k,v in cooked["objects"].items() if k.startswith("batch_road_main_"))
        self.assertEqual(len(mesh["cluster_sources"]),2)
        self.assertNotIn("parent",mesh)
        self.assertEqual(mesh["color_hex"],"#777777")
        self.assertEqual(len(plan["objects"]),len(original["objects"])-1)
        self.assertEqual(len(cooked["definitions"][mesh["definition"]]["vertices_cm"]),24)
        _,_,protected=cluster(layout,content,1,{mesh["cluster_sources"][0]},combine_boxes=False)
        self.assertEqual(protected["actor_groups"][0]["ue_actors"],3)
        with TemporaryDirectory() as folder:
            path=Path(folder)/"Paper.uproject"
            path.touch()
            review=Builder(Editor(path,None)).preview(layout,"/Game/Levels/GroupedRoads","new")
            self.assertEqual(review["performance"]["actor_groups"],performance["actor_groups"])
        layout["ue_actor_groups"].append({"id":"road_other","structures":["road_0"]})
        with self.assertRaises(BlockoutError):
            compile_layout(layout)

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
                    with patch("alct.detail_kits.catalogue", side_effect=AssertionError("Unexpected catalog load")):
                        start = request("/api/start")
                    self.assertEqual(start["default_task_profile"], "general@1")
                    self.assertNotIn("detail_kits", start)
                    capabilities = request("/api/workbench")
                    self.assertIn("road_car", capabilities["detail_kits"])
                    self.assertEqual(capabilities["default_task_profile"], "general@1")
                    self.assertEqual(capabilities["task_profiles"], start["task_profiles"])
                    self.assertTrue(all(not item["detail_kits"] for item in start["task_profiles"].values()))
                    self.assertTrue(start["task_profiles"]["urban-block@1"]["city_planning"])
                    self.assertNotIn("city_planning", start["task_profiles"]["interior@1"])
                    with self.assertRaises(HTTPError) as caught:
                        request("/api/author", {"brief": "Sample", "task_profile": "interior@2"})
                    self.assertEqual(caught.exception.code, 400)
                    self.assertEqual(json.load(caught.exception)["error"]["code"], "INVALID_TASK_PROFILE")
                    updated = request("/api/detail-kits", {"layout": self.layout, "detail_kits": [
                        {"kind": "road_car", "id": "test_car", "region": "approach", "location_cm": [0, 0, 0]}
                    ]})["layout"]
                    self.assertIn("front_l_tire", {row["id"] for row in updated["structures"][-1]["components"]})
                    packed = request("/api/export-prop",{"layout":updated,"structure":"test_car"})
                    self.assertEqual(packed["stats"]["actor_count"],1)
                    self.assertEqual(packed["stats"]["source_parts"],36)
                    with (patch("alct_layout.author.shutil.which", return_value="codex"),
                          patch("alct_layout.author.ask_codex",side_effect=[
                              dict(mode="scene",style="blockout",reason="路线测试",focus="车辆外廓"),
                              updated["structures"][-1]])):
                        task=request("/api/design-prop",{"brief":"背景道具","detail_level":"auto"})
                        endpoint="/api/job/"+task["job"]
                        deadline=monotonic()+3
                        status=request(endpoint)
                        while status["status"]=="running" and monotonic()<deadline:
                            sleep(.02)
                            status=request(endpoint)
                    self.assertEqual(status["status"],"done",status)
                    self.assertIn("场景模式",status["result"]["notice"])
                    with self.assertRaises(HTTPError) as caught:
                        request("/api/author", {"brief": "Sample", "detail_kits": [{"kind": "road_car"}]})
                    self.assertEqual(caught.exception.code, 400)
                    self.assertEqual(json.load(caught.exception)["error"]["code"], "EXPLICIT_DETAIL_REQUIRED")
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
                    with (patch("alct_layout.author.shutil.which", return_value="codex"),
                          patch("alct_layout.author.ask_codex", side_effect=[
                              dict(mode="scene",style="blockout",reason="通行验证",focus="入口"),
                              self.measured_layout(), self.audit()])):
                        started = request("/api/author", {"brief": "Inspect the entrance", "task_profile": "interior@1",
                                                          "metrics": self.layout["metrics"]})
                        endpoint = "/api/job/" + started["job"]
                        deadline = monotonic() + 3
                        status = request(endpoint)
                        while status["status"] == "running" and monotonic() < deadline:
                            sleep(.02)
                            status = request(endpoint)
                    self.assertEqual(status["status"], "done", status)
                    generated = status["result"]["layout"]
                    self.assertTrue(status["result"]["review"]["passed"])
                    request("/api/save", {"layout": generated})
                    self.assertEqual(request("/api/drafts/" + ident)["layout"]["task_profile"], "interior@1")

                    # The review-only path accepts a selected city profile for a legacy draft.
                    with (patch("alct_layout.author.shutil.which", return_value="codex"),
                          patch("alct_layout.author.ask_codex", return_value=self.city_plan(("junction",)))):
                        started = request("/api/city-plan", {"task_profile": "urban-block@1", "current": generated})
                        endpoint = "/api/job/" + started["job"]
                        deadline = monotonic() + 3
                        status = request(endpoint)
                        while status["status"] == "running" and monotonic() < deadline:
                            sleep(.02)
                            status = request(endpoint)
                    self.assertEqual(status["status"], "done", status)
                    city = status["result"]["city_plan"]
                    self.assertEqual(city["mode"], "review")
                    self.assertEqual(city["engine_validation"], "not_run")
                    self.assertEqual(request("/api/review", {"layout": generated})["city_plan"], city)
                    browser_layout = copy.deepcopy(generated)
                    component = browser_layout["structures"][0]["components"][0]
                    component["location_cm"][0] = int(component["location_cm"][0])
                    self.assertEqual(request("/api/review", {"layout": browser_layout})["city_plan"], city)
                    self.assertEqual(request("/api/drafts/" + ident)["layout"], generated)
                    changed = {**generated, "intent": "Different snapshot"}
                    self.assertNotIn("city_plan", request("/api/review", {"layout": changed}))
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
            self.assertIsNone(kwargs.get("timeout"))
            prompts.append(kwargs["input"])
            output = Path(args[args.index("--output-last-message") + 1])
            output.write_text(json.dumps(next(drafts)), encoding="utf-8")
            return subprocess.CompletedProcess(args, 0, "", "")

        with (
            patch("alct_layout.author.shutil.which", return_value="codex"),
            patch("alct_layout.author.subprocess.run", side_effect=fake_cli),
        ):
            report = author("sample brief", None, self.layout["metrics"], detail_level="structured")
        self.assertEqual([row["passed"] for row in report["attempts"]], [False, True])
        self.assertIn("PORTAL_SIZE", prompts[1])
        self.assertIn('"actual": [30, 245]', prompts[1])
        self.assertIn('"expected": [160, 225]', prompts[1])
        self.assertIn("independent paper design review", prompts[2])
        self.assertEqual(report["layout"]["task_profile"], "general@1")
        for prompt in prompts:
            self.assertNotIn("apartment_story", prompt)
            self.assertNotIn("road_car", prompt)
        self.assertNotIn("Available detail kits", prompts[0])

    def test_new_corridor_requests_wall_end_decision_during_authoring(self):
        draft = self.measured_layout()
        draft["connections"][0]["clearance_profile"] = "corridor"
        corrected = copy.deepcopy(draft)
        corrected["connections"][0]["wall_junctions"] = []
        with (patch("alct_layout.author.shutil.which", return_value="codex"),
              patch("alct_layout.author.ask_codex", side_effect=[draft, corrected, self.audit()]) as request):
            result = author("Review the open approach", None, draft["metrics"], max_attempts=2, detail_level="structured")
        self.assertEqual([row["passed"] for row in result["attempts"]], [False, True])
        self.assertIn("缺少 wall_junctions", request.call_args_list[1].args[3])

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
            result = author("sample brief", None, self.layout["metrics"], detail_level="structured")
        self.assertEqual([x["score"] for x in result["attempts"]], [100, 100])
        self.assertEqual([x["passed"] for x in result["attempts"]], [False, True])
        self.assertIn("Move the inlet marker into the entry sightline.", prompts[2])
        self.assertIn("AI 设计与审查方法", prompts[0])
        self.assertEqual(result["review"]["design_review"]["status"], "passed")

    def test_author_reports_cli_failure_without_retrying(self):
        with (patch("alct_layout.author.shutil.which", return_value="codex"),
              patch("alct_layout.author.subprocess.run",
                    return_value=subprocess.CompletedProcess([], 1, "", "CLI failed")) as run):
            with self.assertRaises(BlockoutError) as caught:
                author("Sample brief", None, self.layout["metrics"], detail_level="structured")
        self.assertEqual(caught.exception.details["code"], "AI_UNAVAILABLE")
        self.assertIn("CLI failed", caught.exception.details["message"])
        run.assert_called_once()

    def test_author_and_audit_get_scene_guidance_without_any_catalog(self):
        profiles = {"general@1": "Shape the spaces", "interior@1": "Verify real openings",
                    "urban-block@1": "Check pavement at junctions"}
        for key, guidance in profiles.items():
            urban = key == "urban-block@1"
            outputs = [self.measured_layout(), self.audit()]
            if urban:
                outputs.insert(0, self.city_plan())
            with (self.subTest(profile=key), patch("alct_layout.author.shutil.which", return_value="codex"),
                  patch("alct.detail_kits.catalogue", side_effect=AssertionError("Unexpected catalog load")),
                  patch("alct_layout.author.ask_codex", side_effect=outputs) as request):
                result = author("Inspect the entrance", None, self.layout["metrics"], max_attempts=1, task_profile=key, detail_level="structured")
                self.assertTrue(result["review"]["passed"])
                self.assertEqual(result["layout"]["task_profile"], key)
                self.assertEqual("city_plan" in result["review"], urban)
                self.assertNotIn("city_plan", result["layout"])
                self.assertEqual(request.call_count, len(outputs))
                if urban:
                    prompts = [call.args[3] for call in request.call_args_list]
                    self.assertIn("--output-schema", request.call_args_list[0].args[0])
                    self.assertNotIn("--output-schema", request.call_args_list[1].args[0])
                    self.assertIn("--output-schema", request.call_args_list[2].args[0])
                    self.assertIn("Open World City Planner", prompts[0])
                    self.assertIn("public_entry", prompts[1])
                    self.assertIn("public_entry", prompts[2])
                    self.assertIn("unresolved P0", prompts[0])
                    self.assertIn("mark flow or massing revise", prompts[2])
                for call in request.call_args_list[int(urban):]:
                    prompt = call.args[3]
                    self.assertIn(guidance, prompt)
                    self.assertNotIn("detail_kits", prompt)
                    for kind in KITS:
                        self.assertNotIn(kind, prompt)

    def test_revision_keeps_expanded_geometry_and_rejects_ai_kit_requests(self):
        current = expand_detail_kits({**self.measured_layout(), "task_profile": "urban-block@1"}, [
            {"kind": "road_car", "id": "parked", "region": "approach", "location_cm": [0, 600, 0]}
        ])
        invalid = {**copy.deepcopy(current), "detail_kits": [
            {"kind": "road_car", "id": "unrequested", "region": "approach", "location_cm": [0, 600, 0]}
        ]}
        with (patch("alct_layout.author.shutil.which", return_value="codex"),
              patch("alct.detail_kits.paper_structures", side_effect=AssertionError("Unexpected expansion")),
              patch("alct_layout.author.ask_codex", side_effect=[
                  self.city_plan(("junction",)), invalid, copy.deepcopy(current), self.audit()]) as request):
            result = author("Refine the entrance", None, self.layout["metrics"], current=current, max_attempts=2, detail_level="structured")
        self.assertEqual([row["passed"] for row in result["attempts"]], [False, True])
        self.assertEqual(result["attempts"][0]["stage"], "schema")
        self.assertEqual(result["layout"], current)
        self.assertIn("detail_kits", request.call_args_list[2].args[3])
        self.assertIn("envelope_xy_cm", request.call_args_list[0].args[3])
        self.assertEqual(result["review"]["city_plan"]["mode"], "revise")
        self.assertEqual(compile_layout(result["layout"]), compile_layout(current))

    def test_urban_author_fails_before_geometry_if_planning_evidence_stays_invalid(self):
        invented = self.city_plan(("invented_wall",))
        with (patch("alct_layout.author.shutil.which", return_value="codex"),
              patch("alct_layout.author.ask_codex", return_value=invented) as request):
            with self.assertRaises(BlockoutError) as caught:
                author("Plan the public entrance", None, self.layout["metrics"], task_profile="urban-block@1", detail_level="structured")
        self.assertEqual(caught.exception.details["code"], "INVALID_CITY_PLAN")
        self.assertEqual(request.call_count, 2)
        self.assertIn("Correct the JSON contract", request.call_args_list[1].args[3])

    def test_design_audit_is_advisory_for_saved_and_reloaded_build_preview(self):
        draft = self.measured_layout()
        audit = self.audit("wayfinding")
        with (patch("alct_layout.author.shutil.which", return_value="codex"),
              patch("alct_layout.author.ask_codex", side_effect=[draft, audit])):
            result = author("sample brief", None, self.layout["metrics"], max_attempts=1, detail_level="structured")
        self.assertTrue(result["review"]["geometry_passed"])
        self.assertFalse(result["review"]["passed"])
        with TemporaryDirectory() as folder:
            path = Path(folder) / "Paper.uproject"
            path.touch()
            editor = Editor(path, None)
            Builder(editor).record_audit(result)
            builder = Builder(editor)
            self.assertEqual(builder.review(draft)["design_review"]["status"], "needs_revision")
            builder.save(draft)
            saved = builder.load_draft(draft["id"])
            self.assertEqual(builder.preview(saved, "/Game/Levels/Paper", "new")["score"], builder.review(saved)["score"])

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

    def test_explicit_replacement_binds_to_disk_and_backs_up_previous_owner(self):
        with TemporaryDirectory() as d:
            project = Path(d) / "Paper.uproject"
            project.touch()
            editor = Editor(project, None)
            builder = Builder(editor)
            target = "/Game/Tests/PaperReplacement"
            package = editor.level_file(target)
            package.parent.mkdir(parents=True)
            draft = copy.deepcopy(self.layout)
            draft["id"] = "replacement"
            fail_verify = False

            def run_editor(action, **kwargs):
                if action == "apply":
                    if "replace_paper" in kwargs:
                        self.assertTrue(kwargs["replace_paper"])
                        self.assertIsNone(kwargs["previous"])
                        self.assertEqual(kwargs["base_sha256"], file_hash(package))
                        self.assertEqual(set(kwargs["workspace"]), {"geo_paper_" + self.layout["id"]})
                    package.write_text(kwargs["plan"]["plan_id"], encoding="utf-8")
                    return {"package_sha256": file_hash(package)}
                self.assertEqual(action, "verify")
                self.assertEqual(set(kwargs["workspace"]), {kwargs["plan"]["plan_id"]})
                if fail_verify:
                    raise BlockoutError("EDITOR_FAILED", "Expected replacement reload failure.")
                return {"actor_count": len(kwargs["plan"]["objects"])}

            with (patch.object(editor, "apply_lock", side_effect=nullcontext),
                  patch.object(editor, "run", side_effect=run_editor) as ue):
                initial = builder.preview(self.layout, target, "new")
                builder.commit(self.layout, target, "new", initial["approval"])
                package.write_bytes(b"saved manual edits")
                with self.assertRaises(BlockoutError) as error:
                    builder.preview(draft, target, "existing")
                self.assertEqual(error.exception.details["code"], "LAYOUT_MISMATCH")
                preview = builder.preview(draft, target, "replace")
                self.assertEqual(preview["replacement"]["previous_layouts"], [self.layout["id"]])
                self.assertEqual(preview["base_sha256"], file_hash(package))
                self.assertEqual(ue.call_count, 2)

                package.write_bytes(b"newer manual edits")
                with self.assertRaises(BlockoutError) as error:
                    builder.commit(draft, target, "replace", preview["approval"])
                self.assertEqual(error.exception.details["code"], "STALE_APPROVAL")
                self.assertEqual(ue.call_count, 2)
                preview = builder.preview(draft, target, "replace")
                fail_verify = True
                with self.assertRaisesRegex(BlockoutError, "Expected replacement reload failure"):
                    builder.commit(draft, target, "replace", preview["approval"])
                self.assertEqual(package.read_bytes(), b"newer manual edits")
                fail_verify = False
                replaced = builder.commit(draft, target, "replace", preview["approval"])

            backup = Path(replaced["replacement"]["backup_package"])
            self.assertEqual(backup.read_bytes(), b"newer manual edits")
            self.assertEqual(set(read_path(backup.parent / "workspace.json")["documents"]),
                             {"geo_paper_" + self.layout["id"]})
            updated, (workspace, state, *_) = builder.prepare(draft, target, "existing")
            self.assertEqual(set(state["documents"]), {"geo_paper_replacement"})
            self.assertEqual(updated["changes"]["create"], 0)
            self.assertTrue((workspace.index.parent / ("paper_" + self.layout["id"]) / "revision_001.json").is_file())


if __name__ == "__main__":
    unittest.main()
