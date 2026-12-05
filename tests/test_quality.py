from pathlib import Path
import unittest

from alct.blockout import BlockoutError
from alct.editor import read_path
from alct.extensions.photo_prop import stage_plan
from alct.quality import evaluate_checks
from alct_layout.review import check


ROOT = Path(__file__).resolve().parents[1]


class QualityTests(unittest.TestCase):
    def test_signed_contact_and_flat_paving(self):
        plan = {"objects": [
            {"id":"floor","location_cm":[0,0,-10],"shape":{"kind":"box","size_cm":[500,500,20]}},
            {"id":"tire_axle","location_cm":[0,15,30],"shape":{"kind":"box","size_cm":[60,24,60]}},
        ]}
        rows=[
            {"id":"grounded","kind":"contact","subject":"tire_axle","support":"floor","points_cm":[[0,15],[0,20]]},
            {"id":"even","kind":"level","subject":"floor","elevation_cm":0,"points_cm":[[200,200],[-200,-200]]},
        ]
        self.assertTrue(evaluate_checks(plan,rows)["passed"])
        for offset in (-4, 17):
            plan["objects"][1]["location_cm"][2]=30+offset
            result=evaluate_checks(plan,rows)
            self.assertFalse(result["passed"])
            self.assertEqual(result["checks"][0]["samples"][0]["deviation_cm"],offset)

    def test_recess_and_rotated_parent(self):
        plan={"objects":[
            {"id":"parent","location_cm":[400,200,5],"yaw_deg":90,"shape":{"kind":"anchor"}},
            {"id":"wall","parent_id":"parent","location_cm":[0,0,0],"shape":{
                "kind":"extrusion","height_cm":30,"outline_cm":[[-100,-100],[100,-100],[100,100],[-100,100]],
                "holes_cm":[[[-20,-20],[20,-20],[20,20],[-20,20]]]}},
        ]}
        hole={"kind":"clearance","id":"wheel_opening","subject":"wall","points_cm":[[400,200,20]]}
        self.assertTrue(evaluate_checks(plan,[hole])["passed"])
        hole["points_cm"].append([400,270,20])
        self.assertFalse(evaluate_checks(plan,[hole])["passed"])

    def test_bad_paper_quality_sample_blocks_preview(self):
        layout=read_path(ROOT/"examples/paper_layout.json")
        layout["quality_checks"]=[{"kind":"level","id":"mismatch","subject":"approach_floor/body",
                                    "points_cm":[[200,0]],"elevation_cm":15}]
        review=check(layout)
        self.assertFalse(review["passed"])
        self.assertIn("QUALITY_CHECK_FAILED",{i["code"] for i in review["issues"]})
        layout["quality_checks"][0]["subject"]="missing/object"
        with self.assertRaises(BlockoutError):
            check(layout)

    def test_new_photo_review_is_grounded_at_its_actual_extent(self):
        plan=stage_plan({"id":"ga_fixture"},"/Game/Tests/SM_Prop",42)
        self.assertEqual(plan["objects"][0]["location_cm"][2],21)
