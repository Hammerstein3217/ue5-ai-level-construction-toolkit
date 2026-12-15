"""Render ALCT source as reusable viewport meshes."""

from alct.blockout import digest
from alct.assets.bundle import preview_key
from alct.tessellation import ANCHOR_PREVIEW_BOUNDS, preview_mesh
from .model import compile_layout, geometry


def scene(layout, library=None, known_meshes=frozenset()):
    _, plan = compile_layout(layout)
    shapes = {row["label"]: row["shape"] for row in plan["objects"]}
    meshes, instances = {}, []
    preview_versions = {}
    for part in geometry(layout, plan):
        shape = shapes[part["alias"]]
        mesh_source = [shape, part["bounds"]]
        real_preview = False
        if library and shape["kind"] == "asset":
            path = preview_key(shape)
            if path not in preview_versions:
                try:
                    stat = library.preview_path(path).stat()
                    preview_versions[path] = (stat.st_mtime_ns, stat.st_size)
                except FileNotFoundError:
                    preview_versions[path] = None
            if preview_versions[path] is not None:
                real_preview = True
                mesh_source.append(preview_versions[path])
        key = digest(mesh_source)[:24]
        if key not in meshes and key not in known_meshes:
            mesh = library.preview(path) if real_preview else None
            meshes[key] = mesh or preview_mesh(shape, part["bounds"])
        instance = {k: part[k] for k in ("alias", "structure", "component", "region", "role", "position", "basis")}
        instances.append({**instance, **({"color_hex": part["color_hex"]} if "color_hex" in part else {}),
                          "mesh": key, "proxy": shape["kind"] == "asset" and not real_preview,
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
