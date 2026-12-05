"""Render ALCT source as reusable viewport meshes."""

from alct.blockout import digest
from alct.tessellation import ANCHOR_PREVIEW_BOUNDS, preview_mesh
from .model import compile_layout, geometry


def scene(layout):
    _, plan = compile_layout(layout)
    shapes = {row["label"]: row["shape"] for row in plan["objects"]}
    meshes, instances = {}, []
    for part in geometry(layout, plan):
        shape = shapes[part["alias"]]
        key = digest([shape, part["bounds"]])[:24]
        if key not in meshes:
            meshes[key] = preview_mesh(shape, part["bounds"])
        instance = {k: part[k] for k in ("alias", "structure", "component", "region", "role", "position", "basis")}
        instances.append({**instance, **({"color_hex": part["color_hex"]} if "color_hex" in part else {}),
                          "mesh": key, "proxy": shape["kind"] == "asset",
                          "bounds": ANCHOR_PREVIEW_BOUNDS if shape["kind"] == "anchor" else part["bounds"]})
    if "heightfield" in plan:
        from .graybox import terrain_preview
        mesh, bounds = terrain_preview(plan["heightfield"])
        meshes["landscape"] = mesh
        instances.insert(0, {"alias": "landscape", "structure": "landscape", "component": "heightfield",
            "region": layout["regions"][0]["id"], "role": "terrain", "position": [0,0,0],
            "basis": [[1,0,0],[0,1,0],[0,0,1]], "color_hex": "#AAA794", "mesh": "landscape",
            "proxy": False, "bounds": bounds})
    return {"meshes": meshes, "instances": instances}
