"""UE 5.8 integration check. Run from ALCT with --project and --editor."""

import argparse
import json
from math import cos, sin, tau
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alct.editor import Editor, write_json
from alct.game_asset import publish, stage_project


def torus(m=144, n=72):
    vertices, triangles = [], []
    for i in range(m):
        u = tau*i/m
        for j in range(n):
            v = tau*j/n
            r = 30 + 8*cos(v)
            vertices.append([r*cos(u), r*sin(u), 8*sin(v)])
            a, b = i*n+j, ((i+1) % m)*n+j
            c, d = ((i+1) % m)*n+(j+1) % n, i*n+(j+1) % n
            triangles.extend([[a, b, c], [a, c, d]])
    return dict(kind="mesh", vertices_cm=vertices, triangles=triangles, normal_angle_deg=42)


def fixture(root, packed):
    # Constant channel values test texture import and sampler settings, independent of an art library.
    textures = {"base_color": (142, 83, 34), "normal": (128, 132, 255)}
    if packed:
        textures["orm"] = (255, 110, 75)
    else:
        textures.update(ao=(252, 252, 252), roughness=(110, 110, 110), metallic=(20, 20, 20))
    for key, rgb in textures.items():
        header = struct.pack("<BBB9xHHBB", 0, 0, 2, 16, 16, 24, 32)
        (root / f"{key}.tga").write_bytes(header + bytes(reversed(rgb))*256)
    spec = {"textures": {k: k + ".tga" for k in textures}, "normal_strength": .7,
            "normal_format": "directx" if packed else "opengl"}
    recipe = root / ("packed.json" if packed else "separate.json")
    shape = torus() if packed else dict(kind="box", size_cm=[42, 17, 8])
    write_json(recipe, dict(schema_version="1.0", name="DenseRing" if packed else "Coating",
                            source={"shape": shape}, materials={"Paint": spec},
                            pivot_cm=[0, 0, -8], collision="complex" if packed else "convex",
                            finish={"lightmap_resolution": 256, "bevel_cm": 0 if packed else .22}))
    return recipe


def run(editor):
    isolated = stage_project(editor)
    root = isolated.project.parent
    print("Test project:", isolated.project, flush=True)
    records = []
    for recipe in (fixture(root, True), fixture(root, False), ROOT / "examples/pipe_socket.asset.json"):
        preview = publish(isolated, recipe, "preview")
        build = publish(isolated, recipe, "build")
        assert build["created"] and preview["mesh"] == build["mesh"]
        result = publish(isolated, recipe, "cook")
        check = result["verified"]
        assert check == build["verified"]
        if recipe.stem == "packed":
            assert (check["vertices"], check["triangles"]) == (10368, 20736)
            assert build["geometry"]["parts"]["body"]["normal_angle_deg"] == 42
            assert len(result["cook"]["packages"]) == 6 and abs(check["bounds_cm"][0][2]) < .001
        elif recipe.stem == "separate":
            assert check["materials"]["Paint"]["textures"]["normal"]["flip_green_channel"]
            assert check["triangles"] > 12 and len(result["cook"]["packages"]) == 8
        else:
            assert check["nanite"] and check["uv0"]["packed"] and len(check["materials"]) == 2
            assert abs(check["bounds_cm"][0][0] + 9) < .001 and len(result["cook"]["packages"]) == 5
            fbx = Path(publish(isolated, recipe, "export")["verified"]["fbx"])
            data = fbx.read_bytes()
            assert data.count(b"LayerElementUV") >= 4
            index_count, = struct.unpack_from("<I", data, data.index(b"PolygonVertexIndex") + len(b"PolygonVertexIndex") + 1)
            assert index_count == 3 * check["triangles"]
        records.append({"build": build, "cook": result["cook"]})
        write_json(root / "results.json", records)
        print(json.dumps({"mesh": check["mesh"], "vertices": check["vertices"],
                          "triangles": check["triangles"], "packages": len(result["cook"]["packages"])}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--editor", required=True)
    args = parser.parse_args()
    run(Editor(args.project, args.editor))
