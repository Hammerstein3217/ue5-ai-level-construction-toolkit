"""Opt-in source fidelity checks with real UE triangulation and Cycles graybox views."""
from pathlib import Path
import os
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alct.blockout import BlockoutError
from alct.editor import Editor, read_path, write_json
from alct.game_asset import publish, stage_project


def run(editor):
    isolated = stage_project(editor)
    recipe = isolated.project.parent / "review.asset.json"
    print(isolated.project, flush=True)
    shape = dict(kind="profile_loft", sections=[
        dict(z_cm=0, outline_cm=[[-10,-10],[10,-10],[10,10],[-10,10]]),
        dict(z_cm=5, outline_cm=[[10,-10],[10,10],[-10,10],[-10,-10]])],
        holes_cm=[[[7,7],[8,7],[8,8],[7,8]]])
    group = dict(objects=["body"], form="varying", basis="specified", evidence="Aligned square ends with corner hole",
                 reason="Explicit correspondence across two editable stations",
                 tolerance_cm=.001, probes=[dict(axis="z", at_cm=[7.13,7.88], hits_cm=[]),
                                            dict(axis="y", at_cm=[0,1.5], hits_cm=[-10,10]),
                                            dict(axis="y", at_cm=[0,3.5], hits_cm=[-10,10])])
    data = dict(schema_version="1.0", name="LoftQA", source={"shape":shape},
                materials={"Neutral":{}}, design={"use":"first_person","groups":{"panel":group}})
    write_json(recipe, data)
    try:
        publish(isolated, recipe, "preview")
    except BlockoutError as exc:
        assert exc.details["code"] == "INVALID_BLOCKOUT_PLAN", exc
        print("Rejected crossed loft walls", flush=True)
    else:
        raise AssertionError("Unmarked, obstructed loft was accepted")
    shape["sections"][0]["point_ids"] = ["sw","se","ne","nw"]
    shape["sections"][1]["point_ids"] = ["se","ne","nw","sw"]
    write_json(recipe, data)
    passed = publish(isolated, recipe, "graybox")["graybox"]
    print(passed["report"], flush=True)
    checks = read_path(passed["report"])["checks"]
    assert checks[0]["actual_cm"] == [] and all(c["passed"] for c in checks) and len(checks) == 3
    # Keep the XZ silhouette, change the depth at just one end and leave the drawing untouched.
    for point in shape["sections"][1]["outline_cm"]:
        point[1] *= .9
    write_json(recipe, data)
    try:
        publish(isolated, recipe, "graybox")
    except BlockoutError as exc:
        assert exc.details["code"] == "GRAYBOX_FAILED" and "panel" in str(exc), exc
        print(exc, flush=True)
    else:
        raise AssertionError("The invalid section passed")
    assert not (isolated.saved / "hero").exists()
    assert not list((isolated.project.parent / "Content").rglob("*.uasset"))
    print("Crossed loft, feature alignment, through opening and depth mismatch verified")


if __name__ == "__main__":
    run(Editor(os.environ["ALCT_PROJECT"], os.environ["ALCT_EDITOR"]))
