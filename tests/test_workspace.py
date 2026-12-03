from contextlib import nullcontext
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from alct.blockout import GEOMETRY_MAP, BlockoutError, digest
from alct.editor import file_hash, read_path, write_json
from alct.geometry import GeometryDocument, blank, next_content


class FixtureEditor:
    def __init__(self, path):
        self.saved = path / "Saved" / "ALCT"
        self.content = path / "Content"
        self.content.mkdir()
        self.fail_verify = False

    def apply_lock(self):
        return nullcontext()

    def level_file(self, package):
        return self.content / (package.rsplit("/", 1)[-1] + ".umap")

    def run(self, action, *, native_plugin, plan, workspace, **kwargs):
        path = self.level_file(GEOMETRY_MAP)
        if action == "apply":
            prior = read_path(path) if path.is_file() else {}
            assert prior == workspace
            write_json(path, {**prior, plan["plan_id"]: digest(plan)})
            return {"package_sha256": file_hash(path)}
        if self.fail_verify:
            raise BlockoutError("EDITOR_FAILED", "Expected verification fault.")
        assert read_path(path) == workspace
        return {"map": GEOMETRY_MAP}


def batch(request, revision, *ops):
    return {"schema_version": "2.0", "request_id": request, "expected_revision": revision, "ops": list(ops)}


CREATE = (
    {"op": "shape.define", "id": "sample", "shape": {"kind": "box", "size_cm": [100, 100, 100]}},
    {"op": "object.create", "id": "sample", "definition": "sample", "location_cm": [0, 0, 0]},
)


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.editor = FixtureEditor(Path(directory.name))
        self.a = GeometryDocument(self.editor, "alpha")
        self.b = GeometryDocument(self.editor, "beta")

    def test_two_documents_and_undo_share_one_package(self):
        first = self.a.execute(batch("initial", 0, *CREATE))
        second = self.b.execute(batch("initial", 0, *CREATE))
        undo = self.a.execute(batch("undo", 1, {"op": "undo"}), navigate="undo")
        self.assertEqual({first["map"], second["map"], undo["map"]}, {GEOMETRY_MAP})
        self.assertEqual(len(list(self.editor.content.glob("*.umap"))), 1)
        self.assertEqual(self.b.entry()["revision"], 1)
        self.b.assert_package(self.b.entry())
        self.assertEqual(self.a.query(requested_revision=1, target="sample")["revision"], 1)
        with self.assertRaisesRegex(BlockoutError, "source data"):
            self.a.assert_package(self.a.entry(1))

    def test_failed_reload_restores_the_original_package(self):
        self.a.execute(batch("initial", 0, *CREATE))
        old_hash = self.a.workspace.package_hash()
        self.editor.fail_verify = True
        with self.assertRaisesRegex(BlockoutError, "verification fault"):
            self.b.execute(batch("initial", 0, *CREATE))
        self.assertEqual(self.a.workspace.package_hash(), old_hash)
        self.assertEqual(self.b.entries(), [])
        self.assertFalse(self.a.workspace.journal.exists())
        self.editor.fail_verify = False
        self.b.execute(batch("initial", 0, *CREATE))
        self.assertEqual(self.b.entry()["revision"], 1)

    def test_recovers_a_verified_commit_before_publishing_the_source(self):
        with patch.object(self.a.workspace, "finish", side_effect=OSError("interrupted")):
            with self.assertRaisesRegex(OSError, "interrupted"):
                self.a.execute(batch("initial", 0, *CREATE))
        self.assertEqual(self.a.entries(), [])
        result = self.a.execute(batch("initial", 0, *CREATE))
        self.assertTrue(result["replayed"])
        self.a.assert_package(self.a.entry())
        self.assertFalse(self.a.workspace.journal.exists())

    def test_does_not_overwrite_external_edits(self):
        self.a.execute(batch("initial", 0, *CREATE))
        self.a.workspace.package.write_text("external edit", encoding="utf-8")
        with self.assertRaisesRegex(BlockoutError, "changed or is missing"):
            self.b.execute(batch("initial", 0, *CREATE))
        self.assertEqual(self.a.workspace.package.read_text(encoding="utf-8"), "external edit")

    def test_preview_rejects_a_second_landscape(self):
        terrain = batch("terrain", 0, {"op": "terrain.create", "origin_cm": [0, 0, 0], "quads": [63, 63],
                                       "cell_cm": 100, "base_cm": 0})
        self.a.execute(terrain)
        with self.assertRaisesRegex(BlockoutError, "supports one ALCT Landscape"):
            self.b.execute(terrain, preview=True)

    def test_explicit_migration_keeps_legacy_source_and_undo_cursor(self):
        source = next_content("alpha", blank(), batch("legacy", 0, *CREATE))
        old_map = "/Game/Levels/Testing/ALCT/geo_alpha_r001"
        path = self.editor.level_file(old_map)
        path.write_text("legacy map", encoding="utf-8")
        self.a.directory.mkdir(parents=True)
        write_json(self.a.directory / "revision_001.json", {
            "map": old_map, "package_sha256": file_hash(path), "revision": 1, "content": source,
            "request_id": "legacy", "request_sha256": "legacy-signature", "cursor": 1, "source_revisions": [0, 1],
        })
        result = self.a.execute(batch("migrate", 1, {"op": "migrate"}), navigate="migrate")
        self.assertEqual(result["map"], GEOMETRY_MAP)
        self.assertEqual(self.a.entry()["content"], source)
        self.assertEqual(self.a.entry()["source_revisions"], [0, 1])
        self.assertEqual(path.read_text(encoding="utf-8"), "legacy map")
