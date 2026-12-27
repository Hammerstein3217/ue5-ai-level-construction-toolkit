"""Cycles high-to-low projection. Only disposable copies are separated for baking."""
import math
from pathlib import Path

import bpy
import numpy as np

from hero_bake import _Graph, _edge_distances, _write_atlas
from hero_tangent import ProjectionDefect


def _separate(source, offsets, created):
    mesh = source.data.copy()
    obj = bpy.data.objects.new("ALCT_Project", mesh)
    created.extend((obj, mesh))
    bpy.context.scene.collection.objects.link(obj)
    ids = np.empty(len(mesh.vertices), np.int32)
    xyz = np.empty((len(ids), 3), np.float32)
    mesh.attributes["alct_part"].data.foreach_get("value", ids)
    mesh.vertices.foreach_get("co", xyz.ravel())
    mesh.attributes.new("ALCT_ID", 'FLOAT', 'POINT').data.foreach_set("value", (ids + 1).astype(np.float32))
    mesh.attributes.new("ALCT_Position", 'FLOAT_VECTOR', 'POINT').data.foreach_set("vector", xyz.ravel())
    mesh.vertices.foreach_set("co", (xyz + offsets[ids]).ravel())
    mesh.update()
    return obj


def _select(low, high=None):
    bpy.ops.object.select_all(action="DESELECT")
    if high:
        high.select_set(True)
    low.select_set(True)
    bpy.context.view_layer.objects.active = low


def _coverage(low, high, targets, size, distance, manual, labels):
    """Compare part IDs before any dilation. Zero is reserved for missing rays."""
    image = bpy.data.images.new("ALCT_Hits", size, size, alpha=True, float_buffer=True)
    image.colorspace_settings.name = 'Non-Color'
    image.generated_color = (0, 0, 0, 0)
    pixels = np.empty((size * size, 4), dtype=np.float32)

    def mask(params):
        _select(low, high if params else None)
        for node in targets:
            node.image = image
            node.id_data.nodes.active = node
        result = bpy.ops.object.bake(type="EMIT", use_clear=True, margin=0, margin_type="EXTEND",
                                    uv_layer=low.data.uv_layers[0].name,
                                    **(params or {"use_selected_to_active": False}))
        if result != {"FINISHED"}:
            raise ValueError("Cycles projection coverage check failed")
        image.pixels.foreach_get(pixels.ravel())
        return np.rint(pixels[:, 0]).astype(np.int32)

    try:
        ideal = mask(None)
        counts = np.bincount(ideal, minlength=len(labels) + 1)[1:]
        if len(counts) != len(labels) or not np.all(counts):
            raise ValueError("A part has no UV pixel coverage. Increase hero.resolution or split the assembly.")
        valid = ideal > 0
        count = int(valid.sum())
        history = []
        for factor in ([1.] if manual else [1., 1.6, 2.4]):
            cage = distance * factor
            params = dict(use_selected_to_active=True, use_cage=True, cage_extrusion=cage,
                          max_ray_distance=2.65 * cage)
            hit = mask(params)
            missed = int((valid & (ideal != hit)).sum())
            offenders = np.unique(ideal[valid & (ideal != hit)], return_counts=True)
            history.append(dict(cage_cm=cage, missed_pixels=missed,
                                missed_parts={labels[k - 1]: int(c) for k, c in zip(*offenders)}))
            print("Projection coverage", count, history[-1], flush=True)
            if not missed:
                break
        if missed:
            raise ProjectionDefect(f"Missed {missed}/{count} projection pixels. Check low_ratio and cage_cm: {history}",
                                   [name for row in history for name in row["missed_parts"]], history)
        return params, dict(passed=True, method="selected_to_active", uv_pixels=count, missed_pixels=missed,
                            cage_cm=cage, max_ray_cm=params["max_ray_distance"], attempts=history,
                            part_pixels=dict(zip(labels, counts.tolist())), isolated_parts=True, probe_margin_px=0), ideal
    finally:
        bpy.data.images.remove(image)


def project(high, low, materials, output_dir, options, topology):
    dest = Path(output_dir) / "projection"
    dest.mkdir(exist_ok=True)
    size, samples = options["resolution"], options["samples"]
    area = sum(p.area for p in high.data.polygons)
    pitch = max(.06, math.sqrt(area / .6) * 3 / size)
    radius = max(.01, min(25., high.dimensions.length * .12))
    distance = options["cage_cm"] or max(topology["max_distance_cm"] * 1.7,
                                          max(high.dimensions) * .0001, .0001)
    # Space component copies farther apart than the longest probe can travel.
    n = len(topology["labels"])
    side = math.ceil(n ** (1 / 3))
    stride = max(high.dimensions) * 1.1 + distance * 10
    offsets = np.asarray([(i % side, i // side % side, i // (side * side)) for i in range(n)],
                         dtype=np.float32) * stride
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    created, targets, graphs = [], [], []
    baked, maps, mask = {}, {}, None
    try:
        h = _separate(high, offsets, created)
        l = _separate(low, offsets, created)
        edge, count = _edge_distances(h.data) if options["wear"] else (None, 0)
        for index, key in enumerate(sorted(materials)):
            src, dst = bpy.data.materials.new("ALCT_Source"), bpy.data.materials.new("ALCT_Target")
            created.extend((src, dst))
            h.data.materials[index], l.data.materials[index] = src, dst
            sg, dg = _Graph(src, ""), _Graph(dst, l.data.uv_layers[0].name)
            for graph in (sg, dg):
                part = graph.node("Attribute", attribute_name="ALCT_ID").outputs["Fac"]
                emitted = graph.node("Emission", {0: part}).outputs[0]
                graph.link(emitted, graph.output.inputs["Surface"])
            target = dg.node("TexImage")
            targets.append(target)
            # Authored maps must stay on the original low UV/tile basis.
            spec = materials[key]
            tex = spec.get("textures", {})
            shading = {k: spec[k] for k in ("base_color", "metallic", "roughness", "ao") if k in spec}
            if "orm" in tex or "roughness" in tex:
                shading["roughness"] = .5
            if "orm" in tex or "ao" in tex:
                shading["ao"] = 1.
            shaders = sg.source(shading, {}, options["detail"], options["wear"], edge.name if count else None,
                                pitch, radius, samples, "")
            graphs.append((sg, shaders, target))
        params, report, owners = _coverage(l, h, targets, size, distance, options["cage_cm"] > 0, topology["labels"])
        scene.cycles.samples = samples
        margin = options["margin_px"]
        for key in ("BaseColor", "Normal", "ORM"):
            _select(l, h)
            baked[key], maps[key], mask = _write_atlas(graphs, l, dest / (key + ".png"),
                                                       size, margin, mask, projection=params,
                                                       transfer=(h.data, owners, topology["labels"]))
        report.update(maps=maps, convex_edges=count, margin_px=margin, resolution=size)
        return baked, report
    finally:
        bpy.data.batch_remove(ids=created)
        _select(low)
