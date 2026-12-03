import copy
import math
from pathlib import Path
import unittest

from alct.blockout import BlockoutError, validate_plan
from alct.editor import read_path
from alct.terrain import HEIGHT_ZERO, base_heights, solve_terrain, terrain_changes


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class ForestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.first = validate_plan(read_path(EXAMPLES / "forest_agls.json"))
        cls.second = validate_plan(read_path(EXAMPLES / "forest_agls_r002.json"))
        cls.solved = solve_terrain(cls.first["terrain"])

    def test_seed_and_routes_are_reproducible(self):
        self.assertEqual(self.solved, solve_terrain(self.first["terrain"]))
        for road in self.solved["roads"].values():
            points = road["points"]
            grades = [abs(b[2] - a[2]) / math.dist(a[:2], b[:2]) for a, b in zip(points, points[1:])]
            self.assertLessEqual(max(grades), road["max_grade"])
            self.assertLessEqual(road["peak_cut_fill_cm"], 250)

    def test_road_build_keeps_flat_camps_and_avoid_rectangle(self):
        spec = self.first["terrain"]
        base, core = base_heights(spec)
        stride = spec["quads"][0] + 1
        x0, y0, x1, y1 = spec["avoid_cells"][0]
        protected = {y * stride + x for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)}
        for i in core | protected:
            self.assertEqual(self.solved["heights"][i] - HEIGHT_ZERO, base[i])

    def test_raise_one_camp_only_rebuilds_connected_road(self):
        later = solve_terrain(self.second["terrain"])
        change = terrain_changes(self.solved, later)
        self.assertEqual(change["roads"]["rebuild"], ["road_bc"])
        self.assertEqual(change["roads"]["unchanged"], ["road_ab"])
        self.assertGreater(change["changed_samples"], 0)
        self.assertLess(change["changed_samples"], change["samples"] / 4)
        self.assertEqual(later["camps"]["camp_c"][2] - self.solved["camps"]["camp_c"][2], 300)

    def test_no_route_is_distinct_from_a_valid_preview(self):
        spec = copy.deepcopy(self.first["terrain"])
        spec["avoid_cells"] = [[83, 0, 88, 252]]
        with self.assertRaises(BlockoutError) as failed:
            solve_terrain(spec)
        self.assertEqual(failed.exception.details["code"], "ROAD_INFEASIBLE")
        self.assertEqual(failed.exception.details["object_id"], "road_ab")
