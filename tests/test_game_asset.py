from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from alct.asset_cook import cook
from alct.blockout import BlockoutError, digest
from alct.editor import Editor, read_path, write_json
from alct.game_asset import prepare, publish, stage_project
from alct.geometry import blank, next_content


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class GameAssetTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        project = self.root / "Test.uproject"
        project.write_text("{}")
        self.editor = Editor(project, None)
        self.recipe = self.root / "recipe.json"
        self.data = {"schema_version": "1.0", "name": "Casing",
                     "source": {"shape": {"kind": "box", "size_cm": [50, 20, 10]}},
                     "materials": {"Primer": {"roughness": .5}}}

    def prepare(self, **changes):
        write_json(self.recipe, {**self.data, **changes})
        return prepare(self.editor, self.recipe)

    def test_preview_has_no_editor_or_content_side_effects(self):
        job, _, dest = self.prepare()
        result = publish(self.editor, self.recipe, "preview")
        self.assertEqual(result["mesh"], job["folder"] + "/SM_Casing")
        self.assertEqual(job["slots"], {"body": "Primer"})
        self.assertTrue(dest.is_relative_to(self.root / "Content"))
        self.assertFalse((self.root / "Content").exists())
        self.assertFalse(self.editor.saved.exists())

    def test_example_parent_and_multiple_slots(self):
        job, rows, _ = prepare(self.editor, EXAMPLES / "pipe_socket.asset.json")
        self.assertEqual(len(job["slots"]), 7)
        self.assertEqual(set(job["slots"].values()), {"Paint", "Steel"})
        self.assertEqual(sum("parent_id" in row for row in rows), 7)
        self.assertTrue(job["nanite"])
        self.assertEqual(job["finish"]["uv_mode"], "unwrap")

    def test_reject_unsafe_paths_and_missing_slots(self):
        for changes in ({"folder": "/Engine/Editor"}, {"folder": "/Game/../Assets"},
                        {"folder": "/Game/Developers/Guest"}, {"name": "../x"},
                        {"name": "a/b"}, {"collision": "ignored"}, {"pivot_cm": [0]},
                        {"nanite": 1}, {"slots": {"missing": "Primer"}},
                        {"slots": {"body": "unknown"}}, {"materials": {"A": {}, "a": {}}},
                        {"materials": {"A": {}, "B": {}}}, {"materials": {}},
                        {"source": {"shape": {"kind": "anchor"}}}, {"garbage": 5}):
            with self.subTest(changes=changes), self.assertRaises(BlockoutError):
                self.prepare(**changes)

    def test_finish_ranges_and_invalid_materials(self):
        for finish in ({"bevel_cm": -1}, {"bevel_segments": 2.5}, {"lightmap_resolution": 63},
                       {"uv_mode": "bad"}, {"normal_angle_deg": 180}, {"chord_error_cm": 0}):
            with self.subTest(finish=finish), self.assertRaises(BlockoutError):
                self.prepare(finish=finish)
        for spec in ({"metallic": True}, {"roughness": 2}, {"base_color": [0, 0, -1]},
                     {"textures": {"orm": "a.png", "ao": "b.png"}}, {"textures": {"albedo": "x.png"}},
                     {"textures": {"normal": "x.jpg"}}, {"normal_format": "opengl"}, {"uv_scale": 0}):
            with self.subTest(spec=spec), self.assertRaises(BlockoutError):
                self.prepare(materials={"Paint": spec})

    def test_texture_fingerprint_uses_contents_and_resolves_relative_to_recipe(self):
        texture = self.root / "test.png"
        texture.write_bytes(b"one")
        self.data["materials"]["Primer"]["textures"] = {"base_color": texture.name}
        first, _, dest = self.prepare()
        self.assertEqual(first["materials"]["Primer"]["textures"]["base_color"], texture.as_posix())
        texture.write_bytes(b"two")
        self.assertNotEqual(dest, self.prepare()[2])
        texture.unlink()
        with self.assertRaisesRegex(BlockoutError, "Texture not found"):
            self.prepare()

    def test_pinned_revision_checked_without_a_map(self):
        batch = read_path(EXAMPLES / "geometry_batch.json")
        content = next_content("unit", blank(), batch)
        path = self.editor.saved / "geometry/unit/revision_001.json"
        path.parent.mkdir(parents=True)
        record = {"content": content, "revision": 1, "source_sha256": digest(content)}
        write_json(path, record)
        src = {"document": "unit", "revision": 1}
        self.assertEqual(len(self.prepare(source=src)[1]), 2)
        content["objects"]["ring_a"]["location_cm"][0] += 1
        write_json(path, record)
        with self.assertRaisesRegex(BlockoutError, "revision changed"):
            self.prepare(source=src)

    def test_failed_reload_does_not_publish_partial_packages(self):
        _, _, target = self.prepare()
        with patch.object(Editor, "apply_lock"), patch.object(Editor, "run",
                side_effect=[{}, BlockoutError("ASSET_VERIFY", "failed reload")]):
            with self.assertRaisesRegex(BlockoutError, "failed reload"):
                publish(self.editor, self.recipe, "build")
        self.assertFalse(target.exists())

    def test_existing_folder_never_overwritten(self):
        _, _, target = self.prepare()
        target.mkdir(parents=True)
        original = target / "SM_Casing.uasset"
        original.write_bytes(b"untouched")
        with patch.object(Editor, "apply_lock"), patch.object(Editor, "run",
                side_effect=BlockoutError("ASSET_CONFLICT", "unmanaged")) as run:
            with self.assertRaisesRegex(BlockoutError, "unmanaged"):
                publish(self.editor, self.recipe, "build")
            self.assertEqual(run.call_args.args[0], "asset_verify")
        self.assertEqual(original.read_bytes(), b"untouched")

    def test_cook_requires_real_packages_even_after_exit_zero(self):
        stage = stage_project(self.editor)
        (stage.project.parent / "cook.log").write_text("Packages cooked: 0")
        with patch("alct.asset_cook.subprocess.run") as run:
            run.return_value.returncode = 0
            with self.assertRaisesRegex(BlockoutError, "Missing cooked packages"):
                cook(stage, self.root, "/Game/Test", {"mesh": "/Game/Test/SM_Check", "materials": {}})
            stage = stage_project(self.editor)
            (stage.project.parent / "cook.log").write_text("Failed to compile Material M_Check")
            with self.assertRaisesRegex(BlockoutError, "Failed to compile"):
                cook(stage, self.root, "/Game/Test", {"mesh": "/Game/Test/SM_Check", "materials": {}})
