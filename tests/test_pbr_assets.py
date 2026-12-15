"""Offline acceptance tests for scene-aware authoring and one-Actor handoff."""
import base64
import hashlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from alct.assets.cli import deploy, download, files, generated, replay
from alct.assets.bundle import preview_key
from alct.assets.decision import decide, notice
from alct.assets.paper import compact, pack_structure
from alct.blockout import BlockoutError
from alct.detail_kits import expand_detail_kits
from alct.editor import Editor
from alct.extensions.grand_tourer import generate
from alct.geometry import blank, compiled, next_content
from alct_layout.author import author
from alct_layout.build import Builder
from alct_layout.design import DESIGN_CHECKS
from alct_layout.model import compile_layout
from examples.detail_showcase import sample, instrument


def choice(style="pbr", mode="scene"):
    return dict(style=style,mode=mode,reason="依据已提供的场景资料。",focus="前面板和铰链")


class SceneStyle(unittest.TestCase):
    def test_pbr_takes_priority_over_background_and_user_mode(self):
        for prior, override, assessed in [(None, "auto", "pbr"), (choice("pbr","asset"),"auto","stylized"),
                                           (None,"pbr","unknown")]:
            request = Mock(return_value=choice(assessed))
            context = dict(design_choice=prior) if prior else None
            result = decide(request,"背景停车场",context,mode="scene",style=override)
            self.assertEqual((result["mode"],result["style"]),("asset","pbr"))
            self.assertIn("高精度",notice(result))
            self.assertIn("复用",notice(result))

    def test_scene_evidence_and_ambiguity(self):
        request = Mock(return_value=choice("unknown"))
        snapshot = dict(format="alct.level-actors.v1",map="/Game/Harbor",
                        actors=[dict(materials=["/Game/M_Paint"],name="旧车")])
        result = decide(request,"摆十辆车",snapshot)
        self.assertIn("/Game/M_Paint",request.call_args.args[0])
        self.assertIn("风格待确认",notice(result))
        self.assertEqual(result["mode"],"scene")
        self.assertEqual(decide(request,"近看",mode="asset",style="stylized")["style"],"stylized")
        for key in ("style","mode","reason","focus"):
            with self.assertRaises(BlockoutError):
                decide(Mock(return_value={**choice(),key:""}),"无效")

    def test_review_precedes_layout_and_drives_actual_refinement(self):
        for high in [False,True]:
            layout=sample(False)
            audit=dict(checks=[dict(criterion=key,status="pass",refs=["meter"],
                       evidence="记录仪避让步道。",fix="") for key in DESIGN_CHECKS],playtest=["走向表盘。"])
            replies=[choice("pbr" if high else "blockout"),layout]
            if high:
                components=instrument(True)["components"]
                components[0]["pbr"]={"rough":.25,"metal":.65}
                replies.append(dict(refinements=[dict(id="meter",components=components)]))
            notes=[]
            with (patch("alct_layout.author.shutil.which",return_value="codex"),
                  patch("alct_layout.author.ask_codex",side_effect=replies+[audit]) as request):
                result=author("背景仪表",None,layout["metrics"],max_attempts=1,progress=notes.append)
            self.assertTrue(result["review"]["passed"])
            self.assertIn("assess scene style",request.call_args_list[0].args[3])
            self.assertEqual(result["layout"]["design_choice"]["mode"],"asset" if high else "scene")
            self.assertEqual(request.call_count,4 if high else 3)
            self.assertIn("模式",result["review"]["mode_notice"])
            if high:
                self.assertTrue(result["layout"]["structures"][3]["single_actor"])
                self.assertIn("高精度",notes[1])

    def test_offline_zip_of_independent_ai_prop(self):
        row = instrument(False)
        row["components"][0]["pbr"]={"rough":.4}
        with (patch("alct_layout.author.shutil.which",return_value="codex"),
              patch("alct_layout.author.ask_codex",side_effect=[choice(),row])):
            report = download(*generated("独立潮位计",None,"auto","auto",progress=lambda s: None))
        with ZipFile(io.BytesIO(base64.b64decode(report["zip"]))) as archive:
            meta=json.loads(archive.read("meter.manifest.json"))
            self.assertEqual(meta["glb_sha256"],hashlib.sha256(archive.read("meter.glb")).hexdigest())
            self.assertEqual(meta["source"]["components"],row["components"])
            self.assertEqual(meta["design_choice"]["mode"],"asset")
            self.assertTrue(archive.read("meter.batch.json"))
            self.assertEqual(files(*replay(meta))[0],archive.read("meter.glb"))

    def test_pbr_request_rejects_unshaded_result(self):
        with (patch("alct_layout.author.shutil.which",return_value="codex"),
              patch("alct_layout.author.ask_codex",side_effect=[choice(),instrument(False)]),
              self.assertRaisesRegex(BlockoutError,"材质参数")):
            generated("独立潮位计",None,"auto","auto",progress=lambda s: None)


class Packing(unittest.TestCase):
    def test_compact_old_kit_without_losing_ids_or_absorbing_manual_edits(self):
        layout=expand_detail_kits(sample(False),[dict(kind="road_car",id="car",region="walk",location_cm=[0,0,0])])
        layout["structures"][-1]["single_actor"]=True
        content,before=compile_layout(layout)
        new,after,meshes,records=compact(layout,content,1)
        aliases=new["objects"]["s_car"]["source_components"]
        self.assertEqual(len(aliases),36)
        self.assertEqual(len(before["objects"])-len(after["objects"]),36)
        self.assertEqual((len(meshes),records[0]["material_sections"]),(1,8))
        with self.assertRaises(BlockoutError):
            compact(layout,content,1,{next(iter(aliases.values()))})

    def test_preview_and_stale_approval_do_not_bake(self):
        layout=sample(False)
        layout["structures"][3]["single_actor"]=True
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"Paper.uproject"
            path.touch()
            editor=Editor(path,None)
            builder=Builder(editor)
            with patch.object(Editor,"run") as bridge:
                result=builder.preview(layout,"/Game/Levels/Test","new")
                self.assertEqual(result["performance"]["packed"][0]["actor_count"],1)
                with self.assertRaisesRegex(BlockoutError,"重新预览"):
                    builder.commit(layout,"/Game/Levels/Test","new","expired")
                bridge.assert_not_called()

    def test_publish_then_repeat_packed_prop_without_extra_parents(self):
        from alct_layout.library import AssetLibrary
        layout=sample(False)
        row=layout["structures"][3]
        row.update(single_actor=True,pivots_cm={"dial":[0,5,12]})
        row["components"][-1]["joint"]="dial"
        packed=pack_structure(row,compile_layout(layout)[0])
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"Paper.uproject"
            path.touch()
            editor=Editor(path,None)
            library=AssetLibrary(editor,layout)
            with patch.object(Editor,"run",return_value={"baked":2}) as bridge:
                key=deploy(editor,packed)["library"]["id"]
                bridge.assert_called_once_with("bake_assemblies",meshes=packed["meshes"])
            entry=library.get(key)
            shape=entry["components"][0]["shape"]
            self.assertTrue(library.preview(preview_key(shape))["vertices"])
            for i in range(2):
                layout["structures"].append(library.structure(entry,f"inst_{i}","walk",[100*i,0,0]))
            content,_=compile_layout(layout)
            cooked,_,meshes,records=compact(layout,content,1)
            self.assertEqual([r["mesh_components"] for r in records],[2,2,2])
            self.assertEqual(len(meshes),2)
            self.assertEqual(cooked["objects"]["s_inst_0"]["definition"],
                             cooked["objects"]["s_inst_1"]["definition"])

    def test_local_pivots_and_material_validation(self):
        layout=sample(False)
        row=layout["structures"][3]
        row.update(single_actor=True,pivots_cm={"hinge":[4,6,-5]})
        panel=row["components"][-1]
        panel.update(joint="hinge",pbr={"rough":.3,"metal":.2})
        content,_=compile_layout(layout)
        bundle=pack_structure(row,content)
        self.assertEqual(bundle["nodes"][1]["location_cm"],[4,6,-5])
        self.assertEqual(pack_structure(row,content,False)["stats"]["mesh_components"],1)
        for field,value in (("joint","unknown"),("pbr",{"metal":1.1}),("pbr",{"rough":True})):
            prior=panel[field]
            panel[field]=value
            with self.assertRaises(BlockoutError):
                compile_layout(layout)
            panel[field]=prior
        row["single_actor"]=False
        with self.assertRaises(BlockoutError):
            compile_layout(layout)

    def test_high_and_light_render_data_and_single_actor(self):
        triangles=[]
        for mobile,lod in ((False,1),(False,0),(True,0)):
            bundle=generate(mobile=mobile,lod=lod)
            data,meta,batch=files(bundle,None,None)
            magic,version,length,size,kind=struct.unpack_from("<4sIII4s",data)
            self.assertEqual((magic,version,length,kind),(b"glTF",2,len(data),b"JSON"))
            doc=json.loads(data[20:20+size])
            self.assertEqual(len(doc["nodes"]),7 if mobile else 1)
            self.assertEqual(len(doc["meshes"]),5 if mobile else 1)
            self.assertEqual(len(doc["materials"]),9)
            self.assertIn("KHR_materials_clearcoat",doc["extensionsUsed"])
            self.assertEqual(doc["buffers"][0]["byteLength"],len(data)-28-size)
            n=0
            for node in doc["nodes"]:
                for section in doc["meshes"][node["mesh"]]["primitives"]:
                    attrs=section["attributes"]
                    self.assertEqual(set(attrs),{"NORMAL","POSITION","TEXCOORD_0"})
                    self.assertEqual(len({doc["accessors"][k]["count"] for k in attrs.values()}),1)
                    n+=doc["accessors"][section["indices"]]["count"]//3
            self.assertEqual(n,meta["stats"]["triangles"])
            triangles.append(n)
            plan=compiled("example",1,next_content("example",blank(),batch))
            self.assertEqual(len(plan["objects"]),1)
            parts=plan["objects"][0]["shape"].get("pieces",[])
            self.assertEqual(len(parts),6 if mobile else 0)
            if mobile:
                paths={p["id"]:p["path"] for p in parts}
                for side in ("left","right"):
                    self.assertEqual(paths[side+"_front"],paths[side+"_rear"])
        self.assertLess(triangles[0],triangles[1])
        self.assertEqual(triangles[1],triangles[2])
