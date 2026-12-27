"""Contract tests for the high-precision path. No Blender/Unreal dependency."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from alct import hero
from alct.blockout import BlockoutError
from alct.editor import Editor, file_hash, read_path, write_json
from alct.game_asset import prepare, publish


ROOT = Path(__file__).resolve().parents[1]
STANDARD = ROOT / "examples/pipe_socket.asset.json"
HERO = ROOT / "examples/hero_socket.asset.json"


class HeroTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name).resolve()
        self.recipe = self.root / "recipe.json"
        project = self.root / "Test.uproject"
        project.write_text("{}")
        self.editor = Editor(project, None)
        self.spec = dict(schema_version="1.0", name="Part", quality="hero",
                         source={"shape": {"kind": "box", "size_cm": [12, 4, 8]}},
                         materials={"Paint": {"roughness": .32, "metallic": .25}})

    def prepare(self, **kw):
        write_json(self.recipe, {**self.spec, **kw})
        return prepare(self.editor, self.recipe)

    def test_preview_is_offline_and_default_is_unchanged(self):
        with patch.object(Editor, "run") as run, patch.object(hero, "blender_executable") as find:
            r = publish(self.editor, HERO, "preview")
            self.assertEqual(r["quality"], "hero")
            self.assertFalse(r["exists"])
            self.assertEqual(r["parts"], 7)
            self.assertEqual(r["hero"]["options"], hero.DEFAULTS)
            self.assertFalse(self.editor.saved.exists())
            self.assertFalse((self.root / "Content").exists())
            plain = publish(self.editor, STANDARD, "preview")
            self.assertNotIn("hero", plain)
            self.assertEqual(plain["mesh"], "/Game/ALCT/Assets/PipeSocket_6b3719abb3a7/SM_PipeSocket")
            self.assertEqual(plain, publish(self.editor, STANDARD, "preview", quality="standard"))
            self.assertNotEqual(plain["mesh"], publish(self.editor, STANDARD, "preview", quality="hero")["mesh"])
            lowered = publish(self.editor, HERO, "preview", quality="standard")
            self.assertNotIn("hero", lowered)
            self.assertNotEqual(lowered["mesh"], r["mesh"])
            find.assert_not_called()
            run.assert_not_called()

    def test_signature_and_atlas_policy(self):
        job, _, first = self.prepare()
        self.assertEqual(job["finish"]["uv_mode"], "unwrap")
        self.assertEqual(first, self.prepare(hero=dict(hero.DEFAULTS))[2])
        for option in (dict(detail=0), dict(wear=.7), dict(rounds=3),
                       dict(resolution=2048), dict(samples=3), dict(review_size=320),
                       dict(low_ratio=.6), dict(max_deviation_cm=.01), dict(cage_cm=.25)):
            self.assertNotEqual(first, self.prepare(hero=option)[2])
        self.assertNotEqual(first, self.prepare(quality="standard")[2])
        self.assertNotIn("hero", self.prepare(quality="standard")[0])

    def test_invalid_options(self):
        for opt in ({"samples": True}, {"wear": -1}, {"detail": 2}, {"rounds": 1},
                    {"rounds": 6}, {"review_size": 5}, {"resolution": 500}, {"resolution": 8192},
                    {"low_ratio": .04}, {"low_ratio": True}, {"low_ratio": 1.01}, {"cage_cm": -1},
                    {"max_deviation_cm": False}, {"max_deviation_cm": 100001}, {"executable": "other.exe"}, {"source_uv_sha256": "bad"}, None, ["bad"]):
            with self.subTest(opt=opt), self.assertRaises(BlockoutError):
                self.prepare(hero=opt)
        for kw in (dict(quality="unknown"), dict(quality="standard", hero={"rounds": 2})):
            with self.assertRaises(BlockoutError):
                self.prepare(**kw)

    def test_tiled_sources_and_guard_against_old_atlas(self):
        (self.root / "source.png").write_bytes(b"fixture")
        spec = {"Paint": {"textures": {"base_color": "source.png"}}}
        self.assertEqual(self.prepare(materials=spec)[0]["finish"]["uv_mode"], "unwrap")
        with self.assertRaisesRegex(BlockoutError, "Original unwrap"):
            self.prepare(materials=spec, finish={"uv_mode": "unwrap"})
        self.assertNotIn("hero", prepare(self.editor, self.recipe, quality="standard")[0])
        token = {"source_uv_sha256": "a" * 64}
        job = self.prepare(materials=spec, finish={"uv_mode": "unwrap"}, hero=token)[0]
        self.assertEqual(job["hero"]["source_uv_sha256"], token["source_uv_sha256"])

    def test_hero_missing_program_never_falls_back(self):
        _, _, target = self.prepare()
        with patch.dict(os.environ, ALCT_BLENDER=str(self.root / "absent.exe")), patch.object(Editor, "run") as run:
            with self.assertRaises(BlockoutError) as err:
                publish(self.editor, self.recipe, "build")
            self.assertEqual(err.exception.details["code"], "BLENDER_NOT_FOUND")
            run.assert_not_called()
            self.assertFalse(target.exists())

    def test_standard_build_does_not_call_blender(self):
        with patch.object(hero, "build") as run, patch.object(Editor, "run",
                side_effect=BlockoutError("MOCK", "stock UE path")) as engine:
            with self.assertRaisesRegex(BlockoutError, "stock UE path"):
                publish(self.editor, STANDARD, "build")
            self.assertEqual(engine.call_args.args[0], "asset_build")
            run.assert_not_called()

    def test_bad_review_never_reaches_build(self):
        _, _, target = self.prepare()

        def mock_source(action, **data):
            self.assertEqual(action, "asset_source")
            folder = Path(data["hero_source"]).parent
            write_json(folder / "source.json", {})
            write_json(folder / "review.json", {"signature":data["signature"], "passed":False})
            return {}
        with patch.object(Editor, "run", side_effect=mock_source), patch.object(hero, "blender_executable",
                return_value=self.root / "blender.exe"), patch.object(hero.subprocess, "run") as run:
            run.return_value.returncode = 0
            with self.assertRaises(BlockoutError) as err:
                publish(self.editor, self.recipe, "build")
            self.assertEqual(err.exception.details["code"], "HERO_REVIEW")
            self.assertIn("--factory-startup", run.call_args.args[0])
            self.assertFalse(target.exists())

    def test_verify_existing_package_works_without_scratch_or_blender(self):
        job, _, target = self.prepare()
        target.mkdir(parents=True)
        result = dict(hero_corners="a" * 64, uv0={"packed":True}, uv1={"packed":True}, materials={
            "Paint": {"textures":{k:{"size":[1024,1024]} for k in hero.MAPS}}})
        with patch.object(hero, "blender_executable") as find, patch.object(Editor, "run", return_value=result) as run:
            for step in ("build", "verify", "export"):
                row = publish(self.editor, self.recipe, step)
                self.assertFalse(row["created"])
                self.assertFalse(row["hero"]["review_available"])
                self.assertEqual(run.call_args.args[0], "asset_verify")
                spec = run.call_args.kwargs["materials"]["Paint"]
                self.assertEqual(spec["normal_format"], "opengl")
                self.assertNotIn("roughness", spec)
                self.assertNotIn("metallic", spec)
            find.assert_not_called()
        with self.assertRaisesRegex(BlockoutError, "source triangle count"):
            hero.check_published(dict(job, low_triangles=44), dict(result, triangles=188))
        result["materials"]["Paint"]["textures"]["orm"]["size"][0] = 256
        with self.assertRaises(BlockoutError):
            hero.check_published(job, result)

    @staticmethod
    def transfer(job):
        part = dict(passed=True, high_triangles=188, low_triangles=44, max_distance_cm=.01, limit_cm=.1,
                    volume_ratio=.99)
        return dict(retopology=dict(parts={"body": part}, high_triangles=188, low_triangles=44,
                                    target_ratio=job["hero"]["low_ratio"], passed=True),
                    projection=dict(method="selected_to_active", passed=True, missed_pixels=0,
                                    uv_pixels=16384, probe_margin_px=0, isolated_parts=True,
                                    cage_cm=.02, max_ray_cm=.05, part_pixels={"body": 16384},
                                    maps={"BaseColor": {}, "Normal": {"backfacing_pixels": 0}, "ORM": {}}))

    def test_fail_closed_on_invalid_or_incomplete_projection(self):
        job = self.prepare()[0]
        hero._check_transfer(self.transfer(job), job)
        with self.assertRaises(BlockoutError):
            hero._check_transfer({}, job)
        for key, value in (("missed_pixels", 1), ("uv_pixels", 0), ("method", "self"),
                           ("maps", {}), ("part_pixels", {"body": 0}), ("probe_margin_px", 2), ("cage_cm", .08), ("isolated_parts", False)):
            data = self.transfer(job)
            data["projection"][key] = value
            with self.subTest(key=key), self.assertRaises(BlockoutError):
                hero._check_transfer(data, job)
        for key, value in (("passed", False), ("max_distance_cm", .11), ("volume_ratio", .3),
                           ("low_triangles", 0), ("low_triangles", 190)):
            data = self.transfer(job)
            data["retopology"]["parts"]["body"][key] = value
            with self.subTest(key=key), self.assertRaises(BlockoutError):
                hero._check_transfer(data, job)

    def test_review_integrity_and_source_snapshot(self):
        job = self.prepare()[0]
        folder = self.root / "job"
        (folder / "review").mkdir(parents=True)
        token = "d" * 64
        files = {}
        def artifact(name):
            path = folder / name
            path.write_bytes(name.encode())
            files[name] = file_hash(path)

        (folder / "projection").mkdir()
        for name in hero.MAPS.values():
            artifact("projection/" + name)
        for name in ("mesh.json", "Hero.blend", *hero.MAPS.values()):
            artifact(name)
        source = folder / "source.json"
        write_json(source, {"parts": []})
        info = dict(signature=job["signature"], passed=True, files=files, mesh_uv_sha256=token,
                    source_sha256=file_hash(source), finish=job["finish"], parts={}, unwrap=[])
        info.update(self.transfer(job))
        for phase, count in (("uv", 1), ("beauty", 2)):
            report = info[phase] = dict(passed=True, rounds=[])
            for index in range(1, count + 1):
                views = []
                report["rounds"].append(dict(round=index, passed=True, views=views))
                for camera in range(2 if phase == "uv" else 3):
                    name = f"review/{phase}_{index}_{camera}.png"
                    artifact(name)
                    views.append(dict(file=name, azimuth=camera, elevation=15, passed=True, issues=[]))
        review = folder / "review.json"
        write_json(review, info)
        with patch.object(hero, "_png"):
            self.assertTrue(hero.validate(folder, job)["passed"])
            view = info["beauty"]["rounds"][-1]["views"][-1]
            for change in (dict(azimuth=0), dict(file="review/uv_1_0.png"), dict(passed=False)):
                original = view.copy()
                view.update(change)
                write_json(review, info)
                with self.assertRaises(BlockoutError):
                    hero.validate(folder, job)
                view.update(original)
            write_json(review, info)
            (folder / view["file"]).write_bytes(b"edited")
            with self.assertRaisesRegex(BlockoutError, "changed"):
                hero.validate(folder, job)
        snapshot = hero._find_layout(self.root, token, source, job["finish"])
        self.assertEqual(Path(snapshot["layout"]), folder / "Hero.blend")
        for changed in ({"bevel_cm": .3}, {"uv_mode": "box"}):
            with self.assertRaises(BlockoutError):
                hero._find_layout(self.root, token, source, changed)
        (folder / "Hero.blend").write_bytes(b"edited")
        with self.assertRaises(BlockoutError):
            hero._find_layout(self.root, token, source, job["finish"])

    def test_schema_defaults_match(self):
        schema = read_path(ROOT / "schema/game-asset-1.0.json")
        opts = schema["$defs"]["hero"]["properties"]
        self.assertEqual(hero.DEFAULTS, {k: v["default"] for k, v in opts.items() if "default" in v})
        self.assertEqual(schema["properties"]["quality"]["default"], "standard")
