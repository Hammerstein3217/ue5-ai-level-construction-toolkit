from pathlib import Path
import unittest

from alct.blockout import BlockoutError
from alct.detail_kits import KITS, catalogue, operation_batch, paper_structures, structure
from alct.editor import read_path
from alct.geometry import blank, compiled, next_content, stable_id
from alct.quality import evaluate_checks
from alct_layout.author import expand_detail_kits
from alct_layout.model import compile_layout, component_alias, geometry
from alct_layout.review import contains, supported
from alct_layout.scene import scene


def placement(kind, **params):
    return {"id": kind, "kind": kind, "location_cm": [0, 0, 0], "params": params}


def sample_layout():
    return read_path(Path(__file__).resolve().parents[1] / "examples" / "paper_layout.json")


class DetailKitsTest(unittest.TestCase):
    def test_native_operation_batch_accepts_defaults_and_dimension_limits(self):
        for endpoint in (None, 0, 1):
            specs = []
            for kind, details in catalogue().items():
                params = {} if endpoint is None else {
                    key: param["range_cm"][endpoint] for key, param in details["params"].items() if "range_cm" in param
                }
                if kind == "street_segment":
                    params["tram_tracks"] = bool(endpoint)
                specs.append(placement(kind, **params))
            room = next(spec for spec in specs if spec["kind"] == "room_fitout")
            for use in catalogue()["room_fitout"]["params"]["use"]["choices"]:
                if use != "apartment":
                    specs.append({**room, "id": use, "params": {**room["params"], "use": use}})
            for variant in ("wagon", "utility"):
                car = next(spec for spec in specs if spec["kind"] == "road_car")
                specs.append({**car, "id": variant, "params": {**car["params"], "body_style": variant}})
            batch = operation_batch(specs, 0, "details-smoke")
            self.assertEqual(batch, operation_batch(specs, 0, "details-smoke"))
            content = next_content("details", blank(), batch)
            self.assertEqual(len(content["objects"]), sum(len(structure(s, paper=False)["components"])+1 for s in specs))
        with self.assertRaises(BlockoutError):
            operation_batch([placement("road_car", width_cm=4)], 0, "narrow-car")

    def test_rotated_road_car_has_four_grounded_tires_and_clear_wheel_arches(self):
        car = {**placement("road_car"), "location_cm": [10, 20, 75], "yaw_deg": 90, "region": "approach"}
        road = {**placement("street_segment"), "region": "approach", "location_cm": [10, 20, 75]}
        layout = expand_detail_kits(sample_layout(), [car, road])
        _, plan = compile_layout(layout)
        checks = []
        for end, sign in (("front", 1), ("rear", -1)):
            for side, direction in (("l", 1), ("r", -1)):
                who = f"{end}_{side}"
                checks.append({"id": who, "kind": "contact", "subject": f"road_car/{who}_tire",
                               "support": "street_segment/asphalt", "tolerance_cm": .02,
                               "points_cm": [[10-direction*77, 20+sign*145.5]]})
                checks.append({"id": who+"_arch", "kind": "clearance", "subject": f"road_car/{side}_wheel_arch",
                               "points_cm": [[10-direction*86, 20+sign*145.5, 75+62],
                                             [10-direction*86, 20+sign*123.5, 75+50]]})

        def resolve(reference):
            return stable_id("paper_"+layout["id"], component_alias(*reference.split("/")))

        result = evaluate_checks(plan, checks, resolve=resolve)
        self.assertTrue(result["passed"], result)
        # A bad placement is visible to the same contact test that accepted the intended one.
        source = next(s for s in layout["structures"] if s["id"] == "road_car")
        source["location_cm"][2] += 7
        self.assertFalse(evaluate_checks(compile_layout(layout)[1], checks, resolve=resolve)["passed"])

    def test_apartment_door_windows_rooms_and_stairwell_are_actual_geometry(self):
        apartment = {**placement("apartment_story", roof=True, stair_opening="right"), "region": "approach",
                     "room_regions": {"fl": "junction"}}
        groups = {s["id"]: s for s in paper_structures(apartment)}
        self.assertEqual(groups["apartment_story"]["role"], "wall")
        self.assertEqual(groups["apartment_story_fl"]["region"], "junction")
        self.assertEqual(groups["apartment_story_roof"]["role"], "roof")
        layout = expand_detail_kits(sample_layout(), [apartment])
        _, plan = compile_layout(layout)
        parts = {(part["structure"], part["component"]): part for part in geometry(layout, plan)}
        outer = parts["apartment_story", "front_wall"]
        self.assertFalse(contains([0, -492, 115], outer))
        self.assertTrue(contains([85, -492, 115], outer))
        self.assertFalse(contains([-453, -492, 150], outer))
        self.assertTrue(contains([-453, -492, 75], outer))
        inner = parts["apartment_story", "front_hall_wall"]
        self.assertFalse(contains([-315, -111, 130], inner))
        self.assertTrue(contains([-215, -111, 130], inner))
        hall = parts["apartment_story_hall", "slab_hall"]
        self.assertTrue(supported([0, 0, 0], [hall], 2))
        self.assertFalse(supported([455, 0, 0], [hall], 2))
        preview = scene(layout)
        self.assertTrue(any(row["component"] == "front_w1_mullion" and not row["proxy"] for row in preview["instances"]))

    def test_tram_steel_treads_rest_on_both_flush_rails(self):
        specs = [placement("street_tram"), placement("street_segment", tram_tracks=True)]
        content = next_content("tram_details", blank(), operation_batch(specs, 0, "tram-rail"))
        plan = compiled("tram_details", 1, content)
        aliases = {row["label"]: row["id"] for row in plan["objects"]}
        checks = []
        for end, e in (("front", 1), ("rear", -1)):
            for axle, a in enumerate((-78, 78)):
                for track, (side, sign) in enumerate((("r", -1), ("l", 1))):
                    who = f"{end}_wheel{axle}{side}"
                    wheel = next(id for name, id in aliases.items() if name.startswith(f"d_street_tram_{who}_"))
                    rail = next(id for name, id in aliases.items() if name.startswith(f"d_street_segmen_rail{track}_head_"))
                    checks.append({"id": who, "kind": "contact", "subject": wheel, "support": rail,
                                   "tolerance_cm": .02, "points_cm": [[e*496+a, sign*71.75]]})
        result = evaluate_checks(plan, checks)
        self.assertTrue(result["passed"], result)

    def test_all_catalogue_parts_display_as_editable_paper_previews(self):
        specs = [{**placement(kind), "region": "approach"} for kind in KITS]
        original = sample_layout()
        updated = expand_detail_kits(original, specs)
        self.assertEqual(original, sample_layout())
        expected = sum(len(s["components"]) for s in updated["structures"])
        preview = scene(updated)
        self.assertEqual(len(preview["instances"]), expected)
        self.assertTrue(all(not p["proxy"] for p in preview["instances"] if p["structure"] in KITS))
