from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from alct.editor import Editor, read_path
from alct_layout.build import Builder
from alct_layout.library import AssetLibrary
from alct_layout.scene import scene
from alct_layout.model import compile_layout
from alct_layout.ue_cluster import cluster


ROOT = Path(__file__).resolve().parents[1]


def sample_asset():
    return {
        "id": "test_pair",
        "label": "Test assembly",
        "components": [
            {"id": "base", "label": "底座", "location_cm": [0, 0, 3],
             "shape": {"kind": "box", "size_cm": [16, 18, 6]}},
            {"id": "cap", "label": "Top", "location_cm": [4, 0, 9],
             "shape": {"kind": "box", "size_cm": [8, 6, 6]}},
        ],
    }


class LibraryPlacementTest(unittest.TestCase):
    def test_incremental_instance_matches_full_scene_and_survives_reload(self):
        with TemporaryDirectory() as folder:
            project = Path(folder) / "Placement.uproject"
            project.touch()
            editor = Editor(project, None)
            layout = read_path(ROOT / "examples/paper_layout.json")
            library = AssetLibrary(editor, layout)
            spec = sample_asset()
            for component in spec["components"]:
                component["location_cm"][2] -= 40
            library.generated(spec)
            region = layout["regions"][-1]["id"]
            point = [27, 38, 60]
            legacy = library.place(layout,spec["id"],region,point)["layout"]["structures"][-1]
            first = library.place_instance(spec["id"],region,point,[])
            row = first["structure"]
            self.assertEqual(row,dict(legacy,id=row["id"]))
            layout["structures"].append(row)
            layout.setdefault("ue_actor_groups",[]).append({"id":row["id"],"structures":[row["id"]]})
            builder = Builder(editor)
            builder.save(layout)
            full = scene(builder.load_draft(layout["id"]),library)
            parts = [p for p in full["instances"] if p["structure"]==row["id"]]
            self.assertEqual(first["scene"]["instances"], parts)
            self.assertEqual(first["scene"]["meshes"], {p["mesh"]:full["meshes"][p["mesh"]] for p in parts})
            again = library.place_instance(spec["id"],region,point,list(first["scene"]["meshes"]))
            self.assertFalse(again["scene"]["meshes"])
            self.assertEqual(len(again["scene"]["instances"]),len(parts))
            self.assertNotEqual(row["id"],again["structure"]["id"])

    def test_snapshot_republish_and_rotated_build_parent(self):
        with TemporaryDirectory() as folder:
            project = Path(folder) / "Placement.uproject"
            project.write_text("{}")
            editor = Editor(project, None)
            layout = read_path(ROOT / "examples/paper_layout.json")
            spec = sample_asset()
            library = AssetLibrary(editor, layout)
            library.generated(spec)
            first = library.place(layout, spec["id"], layout["regions"][0]["id"], [11, 37, 54])
            spec["components"][0]["label"] = "替换底座"
            library.generated(spec)
            second = library.place(first["layout"], spec["id"], layout["regions"][0]["id"], [2, 1, 0])
            layout = second["layout"]
            original, recent = layout["structures"][-2:]
            self.assertNotEqual(original["id"], recent["id"])
            self.assertEqual(original["components"][0]["label"], "底座")
            self.assertEqual(recent["components"][0]["label"], "替换底座")
            original.update(yaw_deg=30, pitch_deg=8, roll_deg=-4)
            builder = Builder(editor)
            builder.save(layout)
            layout = builder.load_draft(layout["id"])
            content, _ = compile_layout(layout)
            built, _, report = cluster(layout, content, 1)
            root = "s_" + original["id"]
            self.assertEqual(built["objects"][root]["pitch_deg"], 8)
            self.assertTrue(any(o.get("parent") == root and o.get("cluster_sources") for o in built["objects"].values()))
            self.assertEqual(len(report["actor_groups"]), 2)
