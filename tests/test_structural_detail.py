"""Regression coverage for structural detail without importing Unreal."""
import json
import math
import tempfile
import unittest
from copy import deepcopy
from threading import Thread
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from alct.blockout import BlockoutError, change_summary
from alct.evaluator import evaluate
from alct.geometry import blank, compiled, next_content
from alct.mesh_data import determinant, valid_shell
from alct.outliner import folder_path, readable, title
from alct_layout.__main__ import OfflineWorkspace, Workbench
from alct_layout.author import author, refine_focus
from alct_layout.design import DESIGN_CHECKS
from alct_layout.detail import refine
from alct_layout.model import compile_layout, component_alias, geometry
from alct_layout.review import check, contains, supported
from alct_layout.scene import scene
from alct_layout.ue_cluster import cluster
from examples.detail_showcase import frame, instrument, lathe, sample


def proposal():
    return {"refinements": [{"id": "meter", "components": instrument(True)["components"]}]}


class StructuralDetail(unittest.TestCase):
    def test_profiles_are_closed_and_oriented_with_either_winding(self):
        for shape in (frame(100, 90, 1), lathe((0,0),(12,0),(9,8),(0,8)),
                      lathe((4,0),(12,0),(12,4),(4,4))):
            for profile in (shape["profile_cm"], shape["profile_cm"][::-1]):
                result = evaluate({**shape, "profile_cm": profile})
                vertices, faces = result["vertices_cm"], result["triangles"]
                self.assertTrue(valid_shell(vertices, faces))
                self.assertGreater(math.fsum(determinant(*(vertices[i] for i in tri)) for tri in faces), 0)
                self.assertEqual(len(vertices), len(set(map(tuple,vertices))))

    def test_invalid_profiles(self):
        bad = [frame(19,20,1), lathe((0,0),(4,1),(2,3)),
               lathe((1,0),(3,2),(3,0),(1,2)), lathe((-1,0),(2,0),(2,2)),
               dict(lathe((1,0),(4,1),(2,3)),sides=True),
               dict(lathe((1,0),(4,1),(2,3)),sides=97),
               dict(frame(100,100,1),sides=36)]
        for shape in bad:
            with self.subTest(shape=shape), self.assertRaises(BlockoutError):
                evaluate(shape)

    def test_real_openings_for_clearance_and_support(self):
        layout = sample(False)
        floor = layout["structures"][0]["components"][0]
        floor["location_cm"] = [0,0,0]
        for shape in [frame(100, 100, 1), lathe((40,0),(50,0),(50,9),(40,9))]:
            floor["shape"] = shape
            part = geometry(layout, compile_layout(layout)[1])[0]
            self.assertFalse(contains((-300,-50,2),part))
            self.assertTrue(contains((-253,-50,2),part))
            self.assertFalse(supported((-300,-50,9), [part], 5))
            self.assertTrue(supported((-253,-50,9), [part], 5))
        self.assertFalse(contains((-264,-14,2), part))  # outside a circle, inside its square bounds

    def test_legacy_alias_and_direct_geometry_rename(self):
        batch = dict(schema_version="2.0",request_id="A",expected_revision=0,ops=[
            dict(op="shape.define", id="frame", shape=frame(80,140,1)),
            dict(op="object.create", id="panel", definition="frame", location_cm=[0,0,0])])
        content = next_content("station", blank(), batch)
        old = compiled("station",1,content)
        self.assertEqual(title(old["objects"][0]),"panel")
        def update(display):
            return next_content("station", content, dict(batch,request_id="B",expected_revision=1,ops=[
                dict(op="object.transform", target="panel", set={"outliner":display})]))
        now = compiled("station",2,update({"label":"检修窗", "folders":["值守廊","围护"]}))
        obj = now["objects"][0]
        self.assertEqual((obj["label"], title(obj), folder_path(obj,"default")),("panel","检修窗","ALCT/值守廊/围护"))
        self.assertEqual(change_summary(old,now)["update"],[obj["id"]])
        self.assertFalse(change_summary(old,now)["rebuild"])
        with self.assertRaises(BlockoutError):
            update({"label":"检修窗", "folders":["../x"]})

    def test_names_survive_unicode_and_duplicate_input(self):
        layout = sample(False)
        meter = layout["structures"][3]
        meter["category"]="电气/仪表"
        meter["label"]="??"
        for c in meter["components"]:
            c.update(part="柜体",label="护板")
        meter["components"][-1]["label"]="�"
        content, _ = compile_layout(layout)
        names = [content["objects"][component_alias("meter",c["id"])]["outliner"] for c in meter["components"]]
        self.assertEqual(names[0]["folders"][2], "电气·仪表")
        self.assertEqual(len(set(n["label"] for n in names)),3)
        self.assertNotIn("??",json.dumps(names,ensure_ascii=False))
        self.assertEqual(meter["label"], "??")
        self.assertEqual(readable("值守廊".encode().decode("latin1"), "fallback"), "值守廊")
        self.assertEqual(readable("p_abcde123456789ab", "旧构件"), "旧构件")

    def test_grouping_and_localized_relabeling(self):
        for explicit in (True,False):
            layout = sample(False)
            meter = layout["structures"][3]
            del layout["quality_checks"]
            if explicit:
                layout["ue_actor_groups"] = [{"id":"station","structures":["meter","tower"]}]
            meter["components"] = [
                dict(id=f"a{i}", part="上盖" if i<2 else "底座", label=f"承片{i}",
                     location_cm=[10*i,0,0],shape={"kind":"box","size_cm":[4,4,4]}) for i in range(4)]
            def compress():
                content, _ = compile_layout(layout)
                return cluster(layout,content,1)
            merged, plan, stats = compress()
            grouped = [o for o in merged["objects"].values() if "cluster_sources" in o]
            self.assertEqual(len(grouped),2)
            self.assertEqual({o["outliner"]["folders"][-1] for o in grouped},{"上盖","底座"})
            self.assertTrue(all(len(o["cluster_sources"])==2 for o in grouped))
            for c in meter["components"][:2]:
                c["part"]="顶盖"
            delta = change_summary(plan,compress()[1])
            self.assertEqual(len(delta["update"]),1)
            self.assertFalse(delta["rebuild"] or delta["remove"] or delta["create"])

    def test_hero_pass_and_design_audit(self):
        layout=sample(False)
        audit=dict(checks=[dict(criterion=key,status="pass",refs=["meter"],
                                 evidence="记录仪避让步道。",fix="") for key in DESIGN_CHECKS],playtest=["走向表盘。"])
        with (patch("alct_layout.author.shutil.which",return_value="codex"),
              patch("alct_layout.author.ask_codex", side_effect=[layout,proposal(),audit]) as request):
            result=author("细化潮位仪",None,layout["metrics"],detail_level="hero",max_attempts=1)
        self.assertEqual(request.call_count,3)
        self.assertIn("section_frame",request.call_args_list[0].args[3])
        self.assertIn("refinements",request.call_args_list[1].args[3])
        self.assertIn('"detail"',request.call_args_list[2].args[3])
        self.assertTrue(result["review"]["passed"])
        self.assertEqual(result["layout"]["connections"],layout["connections"])
        self.assertEqual(result["layout"]["structures"][3]["components"],instrument(True)["components"])

    def test_failed_hero_pass_returns_valid_base_without_approval(self):
        layout = sample(False)
        with (patch("alct_layout.author.shutil.which", return_value="codex"),
              patch("alct_layout.author.ask_codex", side_effect=[layout, {"refinements": []}])):
            result = author("细化潮位仪", None, layout["metrics"], detail_level="hero", max_attempts=1)
        self.assertEqual(result["attempts"][0]["stage"], "detail")
        self.assertEqual(result["layout"]["structures"], layout["structures"])
        self.assertTrue(result["review"]["geometry_passed"])
        self.assertFalse(result["review"]["passed"])

    def test_refinement_scope_and_blocked_path(self):
        layout=sample(False)
        old=deepcopy(layout)
        for invalid in [dict(proposal(),routes=[]), {"refinements":[]},
                        {"refinements":[dict(id="meter",components=instrument(True)["components"][1:])]},
                        {"refinements":[dict(id="tower",components=instrument(True)["components"])]}]:
            with self.assertRaises(BlockoutError):
                refine(layout,invalid,["meter"])
        blocked=proposal()
        blocked["refinements"][0]["components"].append(dict(id="blocker",label="挡板",part="挡板",
                location_cm=[0,-150,100],shape={"kind":"box","size_cm":[60,30,200]}))
        with self.assertRaisesRegex(ValueError, "近景改动"):
            refine_focus(lambda prompt: blocked,layout,check(layout),["meter"],"",None,None)
        self.assertEqual(layout,old)

    def test_showcase_uses_real_preview_mesh_and_identical_route(self):
        a,b=sample(False),sample(True)
        self.assertEqual(a["connections"],b["connections"])
        self.assertEqual(a["metrics"],b["metrics"])
        for layout in (a,b):
            reviewed = check(layout)
            self.assertTrue(reviewed["passed"] and reviewed["quality"]["passed"])
        viewport=scene(b)
        part=next(x for x in viewport["instances"] if x["component"]=="bezel")
        self.assertFalse(part["proxy"])
        self.assertEqual(viewport["meshes"][part["mesh"]]["vertices"],
                         evaluate(next(c["shape"] for c in instrument(True)["components"] if c["id"] == "bezel"))["vertices_cm"])

    def test_offline_http_roundtrip_without_project(self):
        with tempfile.TemporaryDirectory() as root, Workbench(0,OfflineWorkspace(root)) as app:
            Thread(target=app.serve_forever, kwargs={"poll_interval":.01}, daemon=True).start()
            try:
                def request(path, data=None):
                    body=json.dumps(data,ensure_ascii=False).encode() if data is not None else None
                    headers={"Origin":app.origin,"Content-Type":"application/json","X-ALCT-Key":app.key}
                    with urlopen(Request(app.origin+"/api/"+path,data=body,headers=headers),timeout=5) as r:
                        return json.load(r)
                self.assertTrue(request("start")["offline"])
                data={"layout":sample(True)}
                request("save",data)
                self.assertEqual(request("drafts/tide_station")["layout"],data["layout"])
                self.assertTrue(request("review",data)["passed"])
                self.assertTrue(request("scene",data)["instances"])
                spec=instrument(True)
                for key in ("region","location_cm"):
                    del spec[key]
                request("library/publish",{"asset":spec})
                placed=request("library/place-instance",dict(asset="meter",region="deck",position=[0,0,0]))
                self.assertEqual(placed["structure"]["category"],"观测设备")
                with self.assertRaises(HTTPError) as error:
                    request("build",{})
                self.assertEqual(json.load(error.exception)["error"]["code"],"OFFLINE_MODE")
            finally:
                app.shutdown()
                app.pool.shutdown()
