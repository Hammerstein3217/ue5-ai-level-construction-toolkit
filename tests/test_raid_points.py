import importlib.util
import math
from pathlib import Path
import unittest


module_path = Path(__file__).resolve().parents[1] / "examples/raid_workflow/paper_points.py"
spec = importlib.util.spec_from_file_location("paper_points", module_path)
paper_points = importlib.util.module_from_spec(spec)
spec.loader.exec_module(paper_points)


class RaidPointTest(unittest.TestCase):
    def setUp(self):
        self.layout = {"regions": [{"id": name, "function": name} for name in ("room", "evac_dock")],
                       "structures": [], "building_access": [{"levels": [
                           {"regions": ["room", "evac_dock"], "structures": []}]}]}
        self.points = {
            ("RaidStart", "room"): dict(location=[0, 0, 100], yaw=0, label="entry"),
            ("Exit", "dock"): dict(location=[100, 200, 80], yaw=90, label="dock",
                                   mode="condition", size=[112, 120, 180]),
            ("WorkLight", "dock"): dict(location=[90, 240, 120], yaw=0, label="lamp",
                                        intensity=880, radius=655),
        }

    def test_round_trip_replaces_sockets_with_parent_relative_light(self):
        result = paper_points.write_points(self.layout, self.points)
        self.assertEqual(self.layout["structures"], [])
        self.assertEqual(paper_points.write_points(result, self.points), result)
        socket = next(row for row in result["structures"] if row["id"] == "exit_dock")
        self.assertEqual(socket["components"][0]["id"], "condition")
        lamp = socket["components"][1]
        self.assertLess(math.dist(lamp["location_cm"], [40, 10, 40]), 0.0001)
        self.assertEqual(lamp["yaw_deg"], -90)
        self.assertEqual(set(result["building_access"][0]["levels"][0]["structures"]), {"spawn_room", "exit_dock"})

    def test_does_not_replace_a_wall_with_a_point(self):
        self.layout["structures"] = [{"id": "exit_dock", "role": "wall"}]
        with self.assertRaisesRegex(ValueError, "non-socket"):
            paper_points.write_points(self.layout, self.points)

    def test_rejects_light_without_exit(self):
        self.points["WorkLight", "other"] = self.points["WorkLight", "dock"]
        with self.assertRaisesRegex(ValueError, "Orphan light"):
            paper_points.write_points(self.layout, self.points)
