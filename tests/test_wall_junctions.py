import copy
import json
import math
import unittest
from pathlib import Path

from alct.blockout import BlockoutError
from alct_layout.model import compile_layout, component_alias, geometry
from alct_layout.review import check
from alct_layout.scene import scene


def doorway(angle=0, thickness=18):
    """Two separate jambs on x=0, leading to a corridor at the given angle."""
    base = json.loads((Path(__file__).resolve().parents[1] / "examples/paper_layout.json").read_bytes())
    angle_rad = math.radians(angle)
    dx, dy = math.cos(angle_rad), math.sin(angle_rad)
    clear, length = 200, 320
    shell, corridor = [], []
    for sign, side in ((1, "left"), (-1, "right")):
        y = sign * (clear + thickness) / (2 * dx)
        shell.append(
            {
                "id": side,
                "label": side,
                "location_cm": [0, y + sign * 116, 180],
                "shape": {"kind": "box", "size_cm": [24, 200, 360]},
            }
        )
        corridor.append(
            {
                "id": side,
                "label": side,
                "location_cm": [dx * 166, y + dy * 166, 160],
                "yaw_deg": angle,
                "shape": {"kind": "box", "size_cm": [length, thickness, 320]},
            }
        )
    base["structures"] = [
        {
            "id": name,
            "region": "approach",
            "label": name,
            "intent": name,
            "role": "wall",
            "location_cm": [0, 0, -720],
            "components": parts,
        }
        for name, parts in (("room", shell), ("hall", corridor))
    ]
    base["connections"] = [
        {
            **base["connections"][0],
            "id": "door",
            "width_cm": clear,
            "height_cm": 300,
            "points_cm": [[-dx * 90, -dy * 90, -720], [dx * 90, dy * 90, -720]],
            "wall_junctions": [
                {"left": ["room/left:y-", "hall/left:x-"], "right": ["room/right:y+", "hall/right:x-"]}
            ],
        }
    ]
    base["routes"] = [{**base["routes"][0], "connections": ["door"]}]
    return base


class WallJunctionTests(unittest.TestCase):
    def test_both_jambs_close_at_actual_faces_for_straight_and_oblique_entries(self):
        for angle in (0, -32, 45):
            for thickness in (12, 38):
                with self.subTest(angle=angle, thickness=thickness):
                    layout = doorway(angle, thickness)
                    original = copy.deepcopy(layout)
                    content, plan = compile_layout(layout)
                    parts = {(p["structure"], p["component"]): p for p in geometry(layout, plan)}
                    for side, sign in (("left", 1), ("right", -1)):
                        wall = parts["hall", side]
                        # Both points of the corridor end lie on the *outer* shell face at x=12.
                        self.assertEqual(sum(abs(p[0] - 12) < 0.0002 for p in wall["polygon"]), 2)
                        shell = parts["room", side]
                        for point in (p for p in shell["polygon"] if abs(p[1]) < 200):
                            normal = (-math.sin(math.radians(angle)), math.cos(math.radians(angle)))
                            self.assertAlmostEqual(
                                sum(x * y for x, y in zip(point, normal)), sign * 100, places=3
                            )
                        alias = component_alias("hall", side)
                        self.assertEqual(content["objects"][alias]["location_cm"][2], 0)
                        self.assertEqual(wall["z"], [-720, -400])
                    result = check(layout)["wall_junctions"][0]
                    self.assertEqual((result["width_cm"], result["max_seam_cm"]), (200, 0))
                    self.assertEqual(len(scene(layout)["instances"]), 4)
                    self.assertEqual(layout, original)
                    self.assertEqual(compile_layout(json.loads(json.dumps(layout))), (content, plan))

    def test_rotated_parents_and_both_ends_of_one_corridor(self):
        layout = doorway()
        other = copy.deepcopy(layout["structures"][0])
        other.update(id="far", location_cm=[332, 0, -720])
        layout["structures"].append(other)
        link = layout["connections"][0]
        link["wall_junctions"].append(
            {"left": ["far/left:y-", "hall/left:x+"], "right": ["far/right:y+", "hall/right:x+"]}
        )
        link["points_cm"] = [[-90, 0, -720], [400, 0, -720]]
        for s in layout["structures"]:
            x, y, z = s["location_cm"]
            s.update(yaw_deg=90, location_cm=[100 - y, 500 + x, z])
        link["points_cm"] = [[100 - y, 500 + x, z] for x, y, z in link["points_cm"]]
        self.assertEqual([r["max_seam_cm"] for r in check(layout)["wall_junctions"]], [0, 0])
        _, plan = compile_layout(layout)
        wall = next(p for p in geometry(layout, plan) if p["structure"] == "hall")
        self.assertEqual({y for x, y in wall["polygon"]}, {512, 820})

    def test_wrong_ends_missing_sides_clearance_and_floor_fail(self):
        for mode in ("missing", "duplicate", "width", "height", "far", "wrong_floor", "tilted"):
            with self.subTest(mode=mode), self.assertRaises(BlockoutError) as error:
                layout = doorway()
                link = layout["connections"][0]
                joint = link["wall_junctions"][0]
                if mode == "missing":
                    del joint["left"]
                if mode == "duplicate":
                    joint["right"] = joint["left"]
                if mode == "width":
                    link["width_cm"] += 1
                if mode == "height":
                    link["height_cm"] = 330
                if mode == "far":
                    joint["left"][1] = "hall/left:x+"
                if mode == "wrong_floor":
                    layout["structures"][0]["location_cm"][2] = 0
                if mode == "tilted":
                    layout["structures"][1]["components"][0]["pitch_deg"] = 30
                compile_layout(layout)
            self.assertEqual(error.exception.details["code"], "INVALID_WALL_JUNCTION")
            review = check(layout)
            self.assertFalse(review["passed"])
            self.assertIn("INVALID_WALL_JUNCTION", [issue["code"] for issue in review["issues"]])

    def test_corridor_bend_from_nominal_centerline_offsets(self):
        layout = doorway()
        incoming, outgoing = layout["structures"]
        link = layout["connections"][0]
        link["points_cm"] = [[-320, 0, -720], [0, 0, -720], [0, 320, -720]]
        for i, side in enumerate(("left", "right")):
            sign = 1 if i == 0 else -1
            a, b = incoming["components"][i], outgoing["components"][i]
            a.update(location_cm=[-160, sign * 109, 160], shape={"kind": "box", "size_cm": [320, 18, 320]})
            b.update(location_cm=[-sign * 109, 160, 160], yaw_deg=90)
            link["wall_junctions"][0][side] = ["room/" + side + ":x+", "hall/" + side + ":x-"]
        self.assertEqual(check(layout)["wall_junctions"][0]["max_seam_cm"], 0)

    def test_collinear_continuation_and_intentional_opening(self):
        layout = doorway()
        room = layout["structures"][0]
        for c in room["components"]:
            sign = 1 if c["id"] == "left" else -1
            c["location_cm"] = [-166, sign * 109, 160]
            c["shape"]["size_cm"] = [320, 18, 320]
        link = layout["connections"][0]
        for side in ("left", "right"):
            link["wall_junctions"][0][side][0] = "room/" + side + ":x+"
        self.assertEqual(check(layout)["wall_junctions"][0]["max_seam_cm"], 0)
        for box_width in (12, 38):
            for c in room["components"]:
                sign = 1 if c["id"] == "left" else -1
                c["location_cm"][1] = sign * (100 + box_width / 2)
                c["shape"]["size_cm"][1] = box_width
            self.assertEqual(check(layout)["wall_junctions"][0]["width_cm"], 200)
        link["wall_junctions"] = []
        baseline = compile_layout(layout)
        del link["wall_junctions"]
        self.assertEqual(compile_layout(layout), baseline)
