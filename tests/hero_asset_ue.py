"""Opt-in real Blender + UE smoke test. Only writes into disposable Saved projects."""
import argparse
import os
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alct.editor import Editor, read_path, write_json
from alct.game_asset import publish, stage_project


def run(editor):
    isolated = stage_project(editor)
    recipe = ROOT / "examples/hero_socket.asset.json"
    preview = publish(isolated, recipe, "preview")
    with patch.dict(os.environ, ALCT_BLENDER=str(isolated.saved / "missing.exe")):
        standard = publish(isolated, recipe, "build", quality="standard")
        assert "hero" not in standard and standard["mesh"] != preview["mesh"]
    build = publish(isolated, recipe, "build")
    hero, checked = build["hero"], build["verified"]
    assert build["created"] and build["mesh"] == preview["mesh"]
    assert Path(hero["blend"]).is_file() and hero["passed"] and hero["beauty_rounds"] == 2
    report = read_path(hero["review"])
    assert report["unwrap"][-1]["overlapping_faces"] == 0
    transfer = report["projection"]
    assert transfer["method"] == "selected_to_active" and transfer["isolated_parts"]
    assert transfer["uv_pixels"] > 0 and transfer["missed_pixels"] == transfer["probe_margin_px"] == 0
    assert transfer["maps"]["Normal"]["mean_unit_error"] < .05
    assert transfer["maps"]["Normal"]["backfacing_pixels"] == 0
    assert len(transfer["part_pixels"]) == 7 and min(transfer["part_pixels"].values()) > 0
    topology = report["retopology"]
    assert 0 < topology["low_triangles"] == checked["triangles"] < topology["high_triangles"]
    assert all(p["max_distance_cm"] <= p["limit_cm"] and p["high_topology"]["genera"] == p["low_topology"]["genera"]
               for p in topology["parts"].values())
    assert len(report["uv"]["rounds"][0]["views"]) == 2
    assert all(len(r["views"]) == 3 for r in report["beauty"]["rounds"])
    assert checked["materials"]["Paint"]["textures"] == checked["materials"]["Steel"]["textures"]
    assert checked["materials"]["Paint"]["textures"]["normal"]["flip_green_channel"]
    with patch.dict(os.environ, ALCT_BLENDER=str(isolated.saved / "missing.exe")):
        assert not publish(isolated, recipe, "build")["created"]
        exported = publish(isolated, recipe, "export")["verified"]
        assert exported["hero_corners"] == checked["hero_corners"]
        assert Path(exported["fbx"]).read_bytes().count(b"LayerElementUV") >= 4
        cook = publish(isolated, recipe, "cook")["cook"]
        assert len(set(cook["packages"])) == 8

    # A subsequent paint pass must preserve the layout on the actual UE mesh.
    source = read_path(recipe)
    source["source"]["batch"] = str(recipe.parent / source["source"]["batch"])
    source["hero"].update(source_uv_sha256=hero["mesh_uv_sha256"], detail=0, wear=0)
    color = str(Path(hero["directory"]) / "BaseColor.png")
    source["materials"]["Paint"] = {"textures": {"base_color": color}}
    painted = isolated.project.parent / "painted.json"
    write_json(painted, source)
    revision = publish(isolated, painted, "build")
    assert revision["created"] and revision["verified"]["hero_corners"] == checked["hero_corners"]
    assert read_path(revision["hero"]["review"])["reused_layout"]
    print("Verified", build["mesh"], hero["review"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--editor", required=True)
    args = parser.parse_args()
    run(Editor(args.project, args.editor))
