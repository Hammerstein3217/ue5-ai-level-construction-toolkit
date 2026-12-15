from copy import deepcopy
from pathlib import Path
import struct
import unittest
from unittest.mock import patch

from alct.blockout import BlockoutError, canonical
from alct.editor import read_path
from alct.geometry import blank, next_content
from alct.heightfield import (HEIGHT_ZERO, changed_region, encode_heightmap, generate, ground_sampler, heights,
                             import_r16, visible_heights)
from alct_layout.author import author
from alct_layout.design import DESIGN_CHECKS
from alct_layout.graybox import layout_terrain, read_level_terrain
from alct_layout.scene import scene


ROOT = Path(__file__).resolve().parents[1]
SMALL = {"origin_cm": [7000, 7000, -200], "extent_cm": [3150, 3150], "target_cell_cm": 50,
         "controls_cm": [[0, 0, -5], [3150, 3150, 335]]}


class HeightmapTest(unittest.TestCase):
    def test_r16_roundtrip_and_decoded_samples(self):
        source, raw = generate(SMALL)
        self.assertEqual(source["quads"], [63, 63])
        self.assertEqual(source["cell_cm"], 50)
        self.assertEqual(source, import_r16(raw, [63, 63], SMALL["origin_cm"], 50))
        self.assertEqual(len(raw), 64 * 64 * 2)
        self.assertEqual(struct.unpack_from("<H", raw)[0], HEIGHT_ZERO - 5)
        self.assertEqual(heights(canonical(source))[-1], HEIGHT_ZERO + 335)
        with self.assertRaisesRegex(BlockoutError, "uint16"):
            import_r16(raw[:-1], [63, 63], SMALL["origin_cm"], 50)

    def test_grid_matches_map_size_and_explicit_preference(self):
        large = {**SMALL, "extent_cm": [44100, 28000], "controls_cm": [[0, 0, 40]]}
        dense, _ = generate({**large, "target_cell_cm": 75})
        automatic, _ = generate({k:v for k,v in large.items() if k != "target_cell_cm"})
        self.assertEqual(dense["quads"], [504, 378])
        self.assertEqual(dense["cell_cm"], 87.5)
        self.assertGreater(automatic["cell_cm"], dense["cell_cm"])
        self.assertGreaterEqual(automatic["quads"][1] * automatic["cell_cm"], 28000)

    def test_region_patch_and_base_replace_through_native_ops(self):
        source, _ = generate(SMALL)
        operations = [{"op":"terrain.create", **{k:v for k,v in source.items() if k != "patches"}},
                      {"op":"terrain.patch", "mode":"raise", "bounds":[2,4,8,12], "value_cm":10}]
        batch = {"schema_version":"2.0", "request_id":"r16-import", "expected_revision":0, "ops":operations}
        patched = next_content("r16", blank(), batch)["heightfield"]
        self.assertEqual(changed_region(source, patched), {"changed_samples":63,"sample_bounds":[2,4,8,12]})
        raised, _ = generate({**SMALL, "controls_cm": [[0,0,500]]})
        with_base = next_content("r16", {"definitions":{}, "objects":{}, "heightfield":patched},
                                 {**batch,"expected_revision":1,"ops":[{"op":"terrain.replace_base",
                                   "heightmap_r16":raised["heightmap_r16"]}]})["heightfield"]
        self.assertEqual(with_base["patches"], patched["patches"])
        self.assertEqual(heights(canonical(with_base))[4*64+2], HEIGHT_ZERO+510)

    def test_paper_author_expands_recipe_but_keeps_large_payload_out_of_review_prompts(self):
        draft = read_path(ROOT / "examples" / "paper_layout.json")
        inside = {"approach", "junction", "baffle", "pump"}
        draft["routes"] = draft["routes"][:1]
        draft["connections"] = [c for c in draft["connections"] if {c["from"], c["to"]} <= inside]
        draft["regions"] = [r for r in draft["regions"] if r["id"] in inside]
        draft["structures"] = [s for s in draft["structures"] if s["region"] in inside]
        draft["quality_checks"] = [{"id":"approach_surface","kind":"level","subject":"approach_floor/body",
                                     "points_cm":[[0,0],[150,70],[400,-70]],"elevation_cm":0}]
        draft["heightfield_recipe"] = SMALL
        audit = {"checks":[{"criterion":k,"status":"pass","refs":["junction"],"evidence":"Junction links the approach.",
                            "fix":""} for k in DESIGN_CHECKS], "playtest":["Walk through the junction and verify ground support."]}
        with (patch("alct_layout.author.shutil.which", return_value="codex"),
              patch("alct_layout.author.ask_codex", side_effect=[deepcopy(draft),audit]) as ask):
            result = author("Add shaped terrain beyond the buildings.", None, draft["metrics"], max_attempts=1, detail_level="structured")
        layout = result["layout"]
        self.assertEqual(layout["terrain_recipe"], SMALL)
        self.assertTrue(result["review"]["passed"], result["review"]["issues"])
        self.assertNotIn(layout["heightfield"]["heightmap_r16"], ask.call_args_list[1].args[3])
        self.assertEqual(len(scene(layout)["meshes"]["landscape"]["vertices"]), 64*64)
        with self.assertRaisesRegex(BlockoutError, "same R16 grid"):
            layout_terrain(layout, recipe={**SMALL, "origin_cm": [0,0,0]})

    def test_roundtrip_keeps_managed_operations_and_previews_manual_sculpt(self):
        layout=layout_terrain(read_path(ROOT/"examples"/"paper_layout.json"),recipe=SMALL,
            patches=[{"mode":"raise","bounds":[5,7,10,12],"value_cm":23}])
        before=layout["heightfield"]
        managed=heights(canonical(before))
        manual=[HEIGHT_ZERO]*len(managed)
        manual[64*6+4]+=63
        export={**before,"patches":[],"heightmap_r16":encode_heightmap(managed),
                "manual_heightmap_r16":encode_heightmap(manual)}
        roundtrip=read_level_terrain(layout,export)
        field=roundtrip["heightfield"]
        self.assertEqual(roundtrip["terrain_recipe"],SMALL)
        self.assertEqual(field["patches"],before["patches"])
        self.assertEqual(heights(canonical(field)),managed)
        self.assertEqual(visible_heights(canonical(field))[64*6+4],managed[64*6+4]+63)
        point=[SMALL["origin_cm"][0]+200,SMALL["origin_cm"][1]+300]
        self.assertEqual(ground_sampler(field)(point)-ground_sampler(before)(point),63)
        self.assertNotIn("manual_heightmap_r16",before)
        # A terrain snapshot from a different managed raster supersedes the obsolete recipe and delta operations.
        export["heightmap_r16"]=encode_heightmap([HEIGHT_ZERO]*len(managed))
        imported=read_level_terrain(layout,export)
        self.assertNotIn("terrain_recipe",imported)
        self.assertEqual(imported["heightfield"]["patches"],[])
