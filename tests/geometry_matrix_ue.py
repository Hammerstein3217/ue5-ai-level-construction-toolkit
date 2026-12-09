"""Opt-in UE integration matrix. Run with ALCT_EDITOR set from the repository root."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]
MODE = sys.argv[1] if len(sys.argv) > 1 else "--base"
DOCUMENT = MODE.removeprefix("--").replace("-", "_") + "_" + str(int(time.time()))
PROJECT_ROOT = Path(os.environ["ALCT_PROJECT"]).resolve().parent if "ALCT_PROJECT" in os.environ else ROOT.parents[1]
OUTPUT = PROJECT_ROOT / "Saved" / "ALCT" / "geometry_matrix"
RESULT = {"document": DOCUMENT, "commands": []}


def run(*args, expected_error=None):
    start = time.perf_counter()
    process = subprocess.run([sys.executable, "-m", "alct", "geometry", *args], cwd=ROOT,
                             text=True, encoding="utf-8", capture_output=True)
    response = json.loads(process.stdout)
    RESULT["commands"].append({"args": args, "seconds": round(time.perf_counter() - start, 3), "response": response})
    if expected_error:
        assert process.returncode == 1 and response["errors"][0]["code"] == expected_error, response
    else:
        assert process.returncode == 0 and response["ok"], response
    return response["data"]


def define(name, shape):
    return {"op": "shape.define", "id": name, "shape": shape}


def create(name, definition=None, at=(0, 0, 0), **extras):
    return {"op": "object.create", "id": name, "definition": definition or name,
            "location_cm": list(at), **extras}


def submit(directory, revision, request, operations, *, preview=False, error=None):
    path = directory / (request + ".json")
    path.write_text(json.dumps({"schema_version": "2.0", "request_id": request,
                                 "expected_revision": revision, "ops": operations}), encoding="utf-8")
    command = ["execute", DOCUMENT, str(path)]
    if preview:
        command.append("--preview")
    return run(*command, expected_error=error)


def exercise(directory):
    rectangle = [[-100, -80], [100, -80], [100, 80], [-100, 80]]
    tetra = [[0, 0, 0], [100, 0, 0], [0, 100, 0], [0, 0, 100]]
    ops = [
        define("ball", {"kind": "sphere", "radius_cm": 80}), create("ball", at=(0, 400, 200)),
        define("ring", {"kind": "torus", "major_radius_cm": 100, "minor_radius_cm": 20}),
        create("ring", at=(0, 0, 200)),
        define("platform", {"kind": "extrusion", "height_cm": 18,
                            "outline_cm": [[0, 0], [240, 0], [240, 80], [90, 80], [90, 220], [0, 220]]}),
        create("platform", at=(450, 450, 0)),
        define("wall", {"kind": "extrusion", "outline_cm": rectangle, "height_cm": 18,
                        "holes_cm": [[[-30, -40], [30, -40], [30, 40], [-30, 40]]]}),
        create("wall", at=(450, 0, 100), roll_deg=-90),
        define("roof", {"kind": "profile_loft", "sections": [
            {"z_cm": 0, "outline_cm": rectangle},
            {"z_cm": 35, "outline_cm": [[-95, -65], [95, -65], [95, 55], [-95, 55]]},
            {"z_cm": 90, "outline_cm": [[-85, -12], [85, -12], [85, 15], [-85, 15]]}
        ]}), create("roof", at=(750, 450, 120)),
        define("poly", {"kind": "mesh", "vertices_cm": tetra,
                        "triangles": [[0, 1, 2], [0, 3, 1], [1, 3, 2], [2, 3, 0]]}),
        create("poly", at=(750, 50, 120)),
        define("assembly", {"kind": "anchor"}), create("assembly", at=(950, 450, 0)),
        define("post", {"kind": "box", "size_cm": [30, 30, 200]}),
        create("post_00", "post", at=(0, 0, 100), parent="assembly"),
    ]
    ops += [{"op": "object.instance", "id": f"post_{i:02}", "source": "post_00",
             "location_cm": [i * 65, 0, 100], "parent": "assembly"} for i in range(1, 20)]
    assert submit(directory, 0, "make", ops, preview=True)["preview"]
    assert run("history", DOCUMENT)["head"] == 0
    first = submit(directory, 0, "make", ops)
    assert first["verification"]["native_solid_instances"] == 26
    assert first["verification"]["torus_collision_traces"] == 1
    assert first["verification"]["profile_openings"] == 1
    assert first["verification"]["profile_lofts"] == 1
    assert first["verification"]["attachments"] == 20
    assert submit(directory, 0, "make", ops)["replayed"]
    assert run("raycast", DOCUMENT, "0", "0", "500", "0", "0", "50")["hit"] is None
    assert run("raycast", DOCUMENT, "100", "0", "500", "100", "0", "50")["hit"]["alias"] == "ring"
    initial = run("query", DOCUMENT, "--id", "poly")
    independent = run("query", DOCUMENT, "--id", "post_00")
    update = [
        {"op": "shape.patch", "target": "post_00", "scope": "instance", "set": {"size_cm": [30, 30, 260]}},
        {"op": "shape.patch", "target": "post", "scope": "definition", "set": {"size_cm": [30, 30, 220]}},
        {"op": "shape.patch", "target": "wall", "scope": "instance", "set": {"height_cm": 24}},
        {"op": "mesh.move_vertices", "target": "poly", "shape_sha256": initial["shape_sha256"],
         "indices": [3], "delta_cm": [0, 0, 35]},
        {"op": "object.transform", "target": "ball", "set": {"location_cm": [50, 400, 200]}},
    ]
    result = submit(directory, 1, "patch", update)
    assert len(result["changes"]["rebuild"]) == 22 and result["changes"]["update"] == ["ball"]
    edited = run("query", DOCUMENT, "--id", "post_00")
    assert edited["object"]["uuid"] == independent["object"]["uuid"]
    assert edited["shape"]["size_cm"][2] == 260 and run("query", DOCUMENT, "--id", "post_01")["shape"]["size_cm"][2] == 220
    submit(directory, 2, "stale_vertex", [update[3]], error="STALE_SELECTION")
    submit(directory, 1, "stale_document", [update[0]], error="STALE_STATE")
    run("undo", DOCUMENT, "--expect-revision", "2", "--request-id", "undo")
    assert run("query", DOCUMENT, "--id", "post_00")["shape_sha256"] == independent["shape_sha256"]
    run("redo", DOCUMENT, "--expect-revision", "3", "--request-id", "redo")
    assert run("query", DOCUMENT, "--id", "post_00")["shape_sha256"] == edited["shape_sha256"]
    assert submit(directory, 4, "patch_reloaded", [
        {"op": "shape.patch", "target": "ring", "scope": "instance", "set": {"minor_radius_cm": 25}}
    ])["changes"]["rebuild"] == ["ring"]


def exercise_advanced(directory):
    sphere = {"op": "sphere", "center_cm": [-27, 0, 0], "radius_cm": 70}
    lobe = {"op": "sphere", "center_cm": [36, 10, 0], "radius_cm": 63}
    boulder = {"op": "smooth_union", "a": sphere, "b": lobe, "radius_cm": 22}
    cavity = {"op": "box", "center_cm": [0, 0, -40], "half_size_cm": [19, 110, 30]}
    hollow = {"op": "subtract", "a": boulder, "b": cavity}
    tube = {"kind": "tube_sweep", "path_cm": [[0, 0, 0], [130, 0, 0], [230, 45, 0], [305, 105, 50]],
            "outer_radius_cm": 24, "inner_radius_cm": 14, "sides": 24}
    tetra = {"kind": "mesh", "vertices_cm": [[0, 0, 0], [100, 0, 0], [0, 100, 0], [0, 0, 100]],
             "triangles": [[0, 1, 2], [0, 3, 1], [1, 3, 2], [2, 3, 0]]}
    control = {"center_cm": [0, 0, 100], "radius_cm": 75, "delta_cm": [0, 0, 22]}
    deform = {"kind": "radial_deform", "base": tetra, "controls": [control]}
    first = submit(directory, 0, "make", [
        define("tube", tube), create("tube", at=(800, 900, 1200)),
        define("rock", {"kind": "sdf", "field": hollow, "bounds_cm": [-120, -100, -100, 120, 110, 100],
                        "cell_cm": 13}), create("rock", at=(3000, 3000, 1800)),
        define("explicit", tetra), create("explicit", at=(4500, 3000, 1800)),
        define("control_shape", deform), create("control_shape", at=(4800, 3000, 1800)),
        define("surface", {"kind": "asset", "path": "/Engine/BasicShapes/Cube"}),
        define("group", {"kind": "anchor"}), create("group", at=(1200, 1400, 1200)),
        create("component", "surface", parent="group"),
        create("component_b", "surface", at=(170, 0, 0), parent="group"),
        {"op": "terrain.create", "origin_cm": [0, 0, 0], "quads": [63, 63], "cell_cm": 100, "base_cm": 0},
        {"op": "terrain.patch", "mode": "raise", "bounds": [8, 8, 54, 54], "value_cm": 1000, "falloff_cells": 14},
    ])
    verification = first["verification"]
    assert verification["dynamic_triangles"] > 384 and verification["asset_instances"] == 2
    assert verification["attachments"] == 2 and verification["heightfield"]["vertices"] == 4096
    original = run("query", DOCUMENT, "--terrain")["heightfield"]
    assert original["patches"][0]["mode"] == "raise"
    assert run("query", DOCUMENT, "--id", "rock")["shape"]["field"]["op"] == "subtract"
    original_mesh = run("query", DOCUMENT, "--id", "explicit")
    split = {"op": "mesh.split_face", "target": "explicit", "shape_sha256": original_mesh["shape_sha256"], "index": 2}
    patch = submit(directory, 1, "platform", [
        {"op": "terrain.patch", "mode": "flatten", "bounds": [22, 22, 38, 38], "value_cm": 820},
        {"op": "shape.patch", "target": "tube", "scope": "definition",
         "set": {"inner_radius_cm": 17, "path_cm": [*tube["path_cm"][:3], [310, 110, 60]]}},
        {"op": "shape.patch", "target": "control_shape", "scope": "definition",
         "set": {"controls": [{**control, "delta_cm": [0, 0, 30]}]}},
        {"op": "object.transform", "target": "component_b", "set": {"location_cm": [200, 0, 0]}},
        split,
    ])
    write = patch["verification"]["heightfield_write"]
    assert write["changed_samples"] == 289 and write["written_regions"] == 1
    assert set(patch["changes"]["rebuild"]) == {"tube", "control_shape", "explicit"}
    assert patch["changes"]["update"] == ["component_b"]
    assert len(run("query", DOCUMENT, "--id", "explicit")["shape"]["triangles"]) == 6
    submit(directory, 2, "stale_face", [split], error="STALE_SELECTION")
    run("undo", DOCUMENT, "--expect-revision", "2", "--request-id", "undo")
    assert run("query", DOCUMENT, "--terrain")["heightfield"] == original
    redo = run("redo", DOCUMENT, "--expect-revision", "3", "--request-id", "redo")
    assert redo["verification"]["heightfield"]["max_collision_error_cm"] <= 1.1
    assert run("query", DOCUMENT, "--id", "tube")["shape"]["inner_radius_cm"] == 17
    hit = run("raycast", DOCUMENT, "3000", "3000", "2100", "3000", "3000", "1300")["hit"]
    assert hit["alias"] == "rock" and 1750 < hit["position_cm"][2] < 1900
    result = submit(directory, 4, "patch_reloaded", [
        {"op": "shape.patch", "target": "rock", "scope": "instance",
         "set": {"field": {**hollow, "b": {**cavity, "half_size_cm": [26, 110, 30]}}}},
        {"op": "terrain.patch", "mode": "raise", "bounds": [31, 31, 32, 32], "value_cm": 20},
    ])
    assert result["changes"]["rebuild"] == ["rock"]
    assert result["verification"]["heightfield_write"]["changed_samples"] == 4
    exercise_clearance(directory, 5)


def exercise_clearance(directory, revision):
    probes = [
        [775, 900, 1200, 900, 900, 1200],
        [775, 920, 1200, 900, 920, 1200],
        [3000, 2800, 1760, 3000, 3200, 1760],
        [2950, 2800, 1760, 2950, 3200, 1760],
        [3000, 3000, 1200, 3000, 3000, 500],
    ]
    path = directory / "clearance.json"
    path.write_text(json.dumps(probes), encoding="utf-8")
    hits = run("raycast", DOCUMENT, "--revision", str(revision), "--file", str(path))["hits"]
    assert hits[0] is None and hits[1]["alias"] == "tube", hits
    assert hits[2] is None and hits[3]["alias"] == "rock", hits
    assert hits[4]["name"] == "ALCT Heightfield" and abs(hits[4]["position_cm"][2] - 820) <= 1.1, hits


def exercise_terrain_history(directory):
    submit(directory, 0, "create", [{"op": "terrain.create", "origin_cm": [100, 200, 30], "quads": [63, 63],
                                     "cell_cm": 100, "base_cm": 10}])
    undo = run("undo", DOCUMENT, "--expect-revision", "1", "--request-id", "undo-create")
    assert undo["verification"]["heightfield_write"]["mode"] == "removed"
    assert run("query", DOCUMENT, "--terrain")["heightfield"] is None


if __name__ == "__main__":
    cases = {"--base": exercise, "--advanced": exercise_advanced, "--terrain-history": exercise_terrain_history}
    if MODE not in cases:
        raise SystemExit("Pass --base, --advanced or --terrain-history.")
    if not os.environ.get("ALCT_EDITOR"):
        raise SystemExit("Set ALCT_EDITOR.")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory() as directory:
            cases[MODE](Path(directory))
        RESULT["ok"] = True
    except Exception as exc:
        RESULT.update(ok=False, error=str(exc))
        raise
    finally:
        path = OUTPUT / f"{DOCUMENT}.json"
        path.write_text(json.dumps(RESULT, ensure_ascii=False, indent=2), encoding="utf-8")
        print(path)
