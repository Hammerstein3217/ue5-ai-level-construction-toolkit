from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from alct.blockout import BlockoutError, digest
from alct.editor import Editor, read_path, write_json
from alct.geometry import stable_id
from alct.reconcile import apply_overrides, extract_cluster_sources
from alct_layout.build import Builder
from alct_layout.model import component_alias


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "/Game/Levels/ManualFixture"


class FixtureEditor(Editor):
    def __init__(self, path):
        project = path/"Fixture.uproject"
        project.touch()
        super().__init__(project, None)
        self.fail_verify = False

    def run(self, action, **data):
        path = self.level_file(PACKAGE)
        if action == "inspect_paper_changes":
            saved = read_path(path)
            self.assert_expected_hash(data, saved)
            expected = {p["id"]:p for p in data["plan"]["objects"]}
            return {"overrides": {ident: saved["manual"][ident] for ident in expected.keys() & saved["manual"].keys()},
                    "duplicates": [], "external_actors": len(saved["external"])}
        if action == "apply":
            saved = read_path(path) if path.is_file() else {"external": [], "manual": {}}
            result = {"plan":data["plan"],"external":saved["external"],"manual":{}}
            if "reconcile" in data:
                # The actual 'previous' plan for writing and rollback includes saved manual positions and removals.
                for ident, pose in data["reconcile"]["overrides"].items():
                    prior = {obj["id"]:obj for obj in data["previous"]["objects"]}
                    if pose is None:
                        assert ident not in prior
                    else:
                        assert prior[ident]["location_cm"]==pose["location_cm"]
            path.parent.mkdir(parents=True,exist_ok=True)
            write_json(path,result)
            return {"package_sha256":self.saved_state_hash(path)}
        if self.fail_verify:
            raise BlockoutError("EDITOR_FAILED", "fixture verification failure")
        return {"object_count":len(data["plan"]["objects"])}

    @staticmethod
    def saved_state_hash(path):
        from alct.editor import file_hash
        return file_hash(path)

    def assert_expected_hash(self, data, saved):
        assert self.saved_state_hash(self.level_file(PACKAGE))==data["base_sha256"]
        assert digest(saved["plan"])==data["workspace"][data["plan"]["plan_id"]]


class ManualReconcileTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.editor = FixtureEditor(Path(folder.name))
        self.builder = Builder(self.editor)
        self.layout = read_path(ROOT/"examples/paper_layout.json")
        self.document = "paper_"+self.layout["id"]
        self.path = self.editor.level_file(PACKAGE)
        first = self.builder.preview(self.layout,PACKAGE,"new")
        self.builder.commit(self.layout,PACKAGE,"new",first["approval"])
        self.moved = stable_id(self.document,component_alias("approach_floor","body"))
        self.deleted = stable_id(self.document,component_alias("junction_floor","body"))
        self.position = [275,52,-17]
        saved = read_path(self.path)
        saved["manual"] = {self.moved:{"location_cm":self.position},self.deleted:None}
        saved["external"] = [{"name":"editor-owned addition","location":[1,2,3]}]
        write_json(self.path,saved)

    def test_move_delete_and_external_survive_later_builds(self):
        preview = self.builder.preview(self.layout,PACKAGE,"existing")
        self.assertEqual(preview["manual_edits"],{"moved":1,"deleted":1,"duplicates":0,"external_preserved":1})
        build = self.builder.commit(self.layout,PACKAGE,"existing",preview["approval"])
        self.assertEqual(build["manual_edits"],preview["manual_edits"])
        for _ in range(2):
            preview = self.builder.preview(self.layout,PACKAGE,"existing")
            self.builder.commit(self.layout,PACKAGE,"existing",preview["approval"])
            state = read_path(self.path)
            rows = {r["id"]:r for r in state["plan"]["objects"]}
            self.assertNotIn(self.deleted,rows)
            self.assertEqual(rows[self.moved]["location_cm"],self.position)
            self.assertEqual(state["external"],[{"name":"editor-owned addition","location":[1,2,3]}])

    def test_rebase_rollback_returns_exact_manually_saved_package(self):
        before = self.path.read_bytes()
        preview = self.builder.preview(self.layout,PACKAGE,"existing")
        self.editor.fail_verify = True
        with self.assertRaisesRegex(BlockoutError,"fixture verification failure"):
            self.builder.commit(self.layout,PACKAGE,"existing",preview["approval"])
        self.assertEqual(self.path.read_bytes(),before)

    def test_after_preview_another_editor_save_requires_a_fresh_preview(self):
        preview = self.builder.preview(self.layout,PACKAGE,"existing")
        saved = read_path(self.path)
        saved["manual"][self.moved]["location_cm"][1] += 5
        write_json(self.path,saved)
        with self.assertRaisesRegex(BlockoutError,"变化"):
            self.builder.commit(self.layout,PACKAGE,"existing",preview["approval"])
        self.assertEqual(read_path(self.path),saved)

    def test_members_of_a_deleted_cluster_do_not_return_as_individuals(self):
        old = {"objects":{"batch":{"uuid":"cluster","cluster_sources":["a","b"]}}}
        fresh = {"objects":{"first":{"uuid":"a"},"second":{"uuid":"b"},"third":{"uuid":"c"}}}
        variants = deepcopy(fresh)
        result = extract_cluster_sources(variants,old,{"cluster":None})
        self.assertEqual(set(result["objects"]),{"third"})
        self.assertEqual(variants,fresh)
