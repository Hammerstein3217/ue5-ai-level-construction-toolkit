"""Shared material graphs and low-UV compositing for the two-stage Cycles baker."""
import math
from pathlib import Path

import bpy
import numpy as np


def _edge_distances(mesh):
    """Corner interpolation gives the perpendicular distance to each convex edge."""
    def array(items, key, width, dtype):
        data = np.empty(len(items) * width, dtype=dtype)
        items.foreach_get(key, data)
        return data.reshape(-1, width)

    vertices = array(mesh.vertices, "co", 3, np.float32)
    loops = array(mesh.loops, "vertex_index", 1, np.int32).reshape(-1, 3)
    edges = array(mesh.loops, "edge_index", 1, np.int32).ravel()
    triangles = vertices[loops]
    sides = np.roll(triangles, -1, axis=1) - triangles
    norms = np.cross(sides[:, 0], -sides[:, 2])
    area2 = np.linalg.norm(norms, axis=1)
    norms /= np.maximum(area2[:, None], 1e-12)

    # Ignore open/non-manifold edges, concave seams and coplanar triangulation.
    ordered = np.argsort(edges)
    counts = np.bincount(edges, minlength=len(mesh.edges))
    pairs = ordered[counts[edges[ordered]] == 2].reshape(-1, 2)
    a, b = pairs[:, 0] // 3, pairs[:, 1] // 3
    relative = triangles[a, (pairs[:, 0] + 2) % 3] - triangles[a, pairs[:, 0] % 3]
    # Shallow facets on smooth cylinders must not read as vertical paint chips.
    convex = ((norms[a] * norms[b]).sum(axis=1) < math.cos(math.radians(15))) & (
        (relative * norms[b]).sum(axis=1) < -1e-6)
    face, side = np.divmod(pairs[convex].ravel(), 3)
    distances = np.full((len(loops), 3, 3), 1e6, dtype=np.float32)
    distances[face, :, side] = 0
    distances[face, (side + 2) % 3, side] = area2[face] / np.maximum(
        np.linalg.norm(sides[face, side], axis=1), 1e-12)
    attr = mesh.attributes.new("ALCT_BakeEdgeCm", "FLOAT_VECTOR", "CORNER")
    attr.data.foreach_set("vector", distances.ravel())
    mesh.update()
    return attr, int(convex.sum())


class _Graph:
    def __init__(self, mat, uv):
        if not mat.node_tree:
            mat.use_nodes = True
        self.tree = mat.node_tree
        self.tree.nodes.clear()
        self.output = self.node("OutputMaterial")
        self.output.location = (650, 100)
        self.uv = uv

    def link(self, value, socket):
        if isinstance(value, bpy.types.NodeSocket):
            self.tree.links.new(value, socket)
        else:
            socket.default_value = value

    def node(self, kind, pins=None, **settings):
        n = self.tree.nodes.new("ShaderNode" + kind)
        for key, value in settings.items():
            setattr(n, key, value)
        for key, value in (pins or {}).items():
            self.link(value, n.inputs[key])
        return n

    def math(self, op, a, b, clamp=False):
        return self.node("Math", {0: a, 1: b}, operation=op, use_clamp=clamp).outputs[0]

    def multiply(self, a, b):
        return self.math("MULTIPLY", a, b)

    def mix(self, a, b, factor, mode="MIX"):
        return self.node("MixRGB", {0: factor, 1: a, 2: b}, blend_type=mode).outputs[0]

    def source(self, spec, images, detail, wear, edge, pitch, ao_radius, samples, source_uv, projected=None):
        """Return the unlit albedo, tangent normal shader and linear packed masks."""
        uv = self.node("UVMap", uv_map=source_uv).outputs[0]
        if spec.get("uv_scale", 1) != 1:
            uv = self.node("VectorMath", {0: uv, "Scale": spec["uv_scale"]}, operation="SCALE").outputs[0]
        maps = {}
        for key, filename in spec.get("textures", {}).items():
            colorspace = "sRGB" if key == "base_color" else "Non-Color"
            cache_key = (str(filename), colorspace)
            if cache_key not in images:
                img = bpy.data.images.load(str(filename), check_existing=False)
                images[cache_key] = img
                img.colorspace_settings.name = colorspace
                img.alpha_mode = "CHANNEL_PACKED"
                if not img.size[0] or not img.has_data:
                    raise RuntimeError(f"Cannot load source texture: {filename}")
            maps[key] = self.node("TexImage", {0: uv}, image=images[cache_key]).outputs[0]

        color = (*spec.get("base_color", [1, 1, 1]), 1.0)
        if "base_color" in maps:
            color = self.mix(color, maps["base_color"], 1.0, "MULTIPLY")
        packed = self.node("SeparateXYZ", {0: maps["orm"]}) if "orm" in maps else None

        def scalar(key, channel, default):
            if packed:
                value = packed.outputs[channel]
            elif key in maps:
                value = self.node("SeparateXYZ", {0: maps[key]}).outputs[0]
            else:
                return spec.get(key, default)
            return self.multiply(value, spec.get(key, 1.0))

        ao = scalar("ao", 0, 1.0)
        rough = scalar("roughness", 1, 0.5)
        metal = scalar("metallic", 2, 0.0)
        normal = None
        if "normal" in maps:
            # Match UE's NormalStrength: scale tangent XY, not the entire normal.
            x = spec.get("normal_strength", 1.0)
            y = x if spec.get("normal_format", "directx") == "opengl" else -x
            encoded = self.node("VectorMath", {0: maps["normal"], 1: (x, y, 1),
                                2: ((1 - x) * .5, (1 - y) * .5, 0)}, operation="MULTIPLY_ADD")
            normal = self.node("NormalMap", {"Color": encoded.outputs[0]}, uv_map=source_uv).outputs[0]

        if projected:
            # Source artwork is defined on the low UVs (or a physical tile layer).
            # High-mesh tint, scalar factors, wear and microdetail are already baked.
            atlas = self.node("UVMap", uv_map=self.uv).outputs[0]
            layers = {k: self.node("TexImage", {0: atlas}, image=v).outputs[0] for k, v in projected.items()}
            color = layers["BaseColor"]
            if "base_color" in maps:
                color = self.mix(color, maps["base_color"], 1., "MULTIPLY")
            channels = self.node("SeparateXYZ", {0: layers["ORM"]}).outputs
            ao, rough, metal = channels[0], channels[1], channels[2]
            if packed or "ao" in maps:
                ao = self.multiply(ao, scalar("ao", 0, 1))
            if packed or "roughness" in maps:
                rough = self.math("ADD", scalar("roughness", 1, 1), self.math("SUBTRACT", rough, .5), True)
            if packed or "metallic" in maps:
                metal = scalar("metallic", 2, 1)
            surface = self.node("NormalMap", {"Color": layers["Normal"]}, uv_map=self.uv).outputs[0]
            if normal is not None:
                # The two tangent bases may differ. Add the authored perturbation
                # in shading space, then normalize before re-encoding in UV0.
                n = self.node("NewGeometry").outputs["Normal"]
                delta = self.node("VectorMath", {0: normal, 1: n}, operation="SUBTRACT").outputs[0]
                summed = self.node("VectorMath", {0: surface, 1: delta}, operation="ADD").outputs[0]
                surface = self.node("VectorMath", {0: summed}, operation="NORMALIZE").outputs[0]
            normal = surface
        # Object-space grain stays continuous across UV seams. Keep the finest
        # features several atlas texels apart even on large props.
        pos = (self.node("Attribute", attribute_name="ALCT_Position").outputs["Vector"] if not projected
               else self.node("TexCoord").outputs["Object"])
        def noise(period):
            return self.node("TexNoise", {"Vector": pos, "Scale": 1.0 / period,
                             "Detail": 2.0, "Roughness": .5}).outputs[0]

        fine = noise(pitch)
        cloud = noise(6 * pitch)
        if detail:
            grain = self.math("SUBTRACT", fine, .5)
            patina = self.math("SUBTRACT", cloud, .5)
            variation = self.math("ADD", self.multiply(patina, .64), self.multiply(grain, .24))
            tint = self.math("ADD", 1.0, self.multiply(variation, detail))
            color = self.mix(color, tint, 1.0, "MULTIPLY")
            relief = self.math("ADD", self.multiply(grain, .43), self.multiply(patina, .59))
            rough = self.math("ADD", rough, self.multiply(relief, detail), clamp=True)
            pins = {"Height": fine, "Strength": detail, "Distance": .22 * pitch}
            if normal is not None:
                pins["Normal"] = normal
            normal = self.node("Bump", pins).outputs[0]

        if wear and edge:
            distance = self.node("Attribute", attribute_name=edge).outputs["Vector"]
            x, y, z = self.node("SeparateXYZ", {0: distance}).outputs
            d = self.math("MINIMUM", self.math("MINIMUM", x, y), z)
            falloff = self.math("SUBTRACT", 1.0, self.multiply(d, 1.4 / pitch), clamp=True)
            # Break up long highlights with patches at two physical scales.
            grain_mask = self.math("ADD", self.multiply(fine, 7.0), self.multiply(cloud, 4.0))
            chips = self.math("SUBTRACT", grain_mask, 5.32, clamp=True)
            worn = self.multiply(self.multiply(falloff, chips), wear)
            color = self.mix(color, (.55, .52, .48, 1.0), worn)
            rough = self.multiply(rough, self.math("SUBTRACT", 1.0, self.multiply(.56, worn)))

        visibility = self.node("AmbientOcclusion", {"Distance": ao_radius},
                               samples=samples, only_local=True).outputs["AO"]
        occlusion = self.math("MINIMUM", ao, visibility) if projected else self.multiply(ao, visibility)
        masks = self.node("CombineXYZ", {0: occlusion, 1: rough, 2: metal})
        pins = {"Normal": normal} if normal is not None else {}
        shader = self.node("BsdfPrincipled", pins).outputs[0]
        return {"BaseColor": self.node("Emission", {0: color}).outputs[0],
                "Normal": shader, "ORM": self.node("Emission", {0: masks.outputs[0]}).outputs[0]}

    def preview(self, images):
        """Display the actual on-disk atlas. AO stays separate from albedo."""
        uv = self.node("UVMap", uv_map=self.uv)
        uv.location = (-900, 0)
        nodes = {}
        for key, y in (("BaseColor", 470), ("ORM", 130), ("Normal", -210)):
            n = self.node("TexImage", {0: uv.outputs[0]}, image=images[key])
            n.location = (-655, y)
            n.label = key
            nodes[key] = n.outputs[0]
        channels = self.node("SeparateXYZ", {0: nodes["ORM"]})
        channels.label = "X: AO   Y: Roughness   Z: Metallic"
        channels.location = (-255, 75)
        normal = self.node("NormalMap", {"Color": nodes["Normal"]}, uv_map=self.uv)
        normal.location = (-255, -195)
        surface = self.node("BsdfPrincipled", {"Base Color": nodes["BaseColor"],
                            "Roughness": channels.outputs[1], "Metallic": channels.outputs[2],
                            "Normal": normal.outputs[0]})
        surface.location = (170, 150)
        self.link(surface.outputs[0], self.output.inputs[0])


def _write_atlas(graphs, obj, path, resolution, margin, mask, *, projection=None, transfer=None):
    name = path.stem
    colorspace = "sRGB" if name == "BaseColor" else "Non-Color"
    image = bpy.data.images.new("ALCT_" + name, resolution, resolution, alpha=True)
    image.colorspace_settings.name = colorspace
    image.generated_color = (0, 0, 0, 0)
    try:
        for graph, shaders, target in graphs:
            graph.link(shaders[name], graph.output.inputs["Surface"])
            target.image = image
            target.id_data.nodes.active = target
        result = bpy.ops.object.bake(type="NORMAL" if name == "Normal" else "EMIT",
                                    normal_space="TANGENT", normal_r="POS_X", normal_g="POS_Y",
                                    normal_b="POS_Z", margin=margin, margin_type="EXTEND",
                                    use_clear=True, uv_layer=obj.data.uv_layers[0].name,
                                    **(projection or {"use_selected_to_active": False}))
        if result != {"FINISHED"}:
            raise RuntimeError(f"Cycles {name} bake returned {result}")
        pixels = np.empty(resolution * resolution * 4, dtype=np.float32)
        image.pixels.foreach_get(pixels)
        rgba = pixels.reshape(-1, 4)
        if mask is None:
            mask = rgba[:, 3] > .5
            if not mask.any():
                raise RuntimeError("Empty atlas. Check UV0 coverage and material slots.")
        repair_stats = None
        if name == "Normal" and projection:
            from hero_tangent import repair
            high, owners, labels = transfer
            repair_stats = repair(obj.data, high, rgba, mask, resolution, margin, projection, owners, labels)
            print("Projected normals", repair_stats, flush=True)
        visible = rgba[mask, :3]
        if not np.isfinite(visible).all():
            raise RuntimeError(f"Non-finite {name} bake")
        stats = {"colorspace": colorspace, "min": visible.min(axis=0).tolist(),
                 "max": visible.max(axis=0).tolist(),
                 "mean": visible.mean(axis=0, dtype=np.float64).tolist(),
                 "stddev": visible.std(axis=0, dtype=np.float64).tolist()}
        if name == "Normal":
            if repair_stats is not None:
                stats["repair"] = repair_stats
            error = np.abs(np.linalg.norm(visible * 2 - 1, axis=1) - 1)
            stats["mean_unit_error"] = float(error.mean())
            stats["backfacing_pixels"] = int(np.count_nonzero(visible[:, 2] < .49))
            if stats["backfacing_pixels"]:
                raise RuntimeError(f"Backfacing pixels in {path}. Check the cage or normal map orientation.")
            if stats["mean_unit_error"] > .05:
                raise RuntimeError("Invalid tangent-space normal lengths")
            rgba[~mask, :3] = [.5, .5, 1]
        elif name == "ORM":
            rgba[~mask, :3] = [1, .5, 0]
        rgba[:, 3] = 1
        image.pixels.foreach_set(pixels)
        image.update()
        image.file_format = "PNG"
        image.save(filepath=str(path))
    finally:
        bpy.data.images.remove(image)
    saved = bpy.data.images.load(str(path), check_existing=False)
    saved.colorspace_settings.name = colorspace
    if tuple(saved.size) != (resolution, resolution):
        raise RuntimeError(f"Cannot reload {path.name}")
    return saved, stats, mask


def bake(obj, materials, output_dir, options, *, projected, source_uv=None):
    """Bake a shared three-map atlas, without replacing geometry, UVs or face slot indices."""
    size, samples = int(options.get("resolution", 1024)), int(options.get("samples", 8))
    detail, wear = float(options.get("detail", .35)), float(options.get("wear", .12))
    mesh = obj.data
    slots = sorted(materials)
    if (not slots or len(mesh.materials) != len(slots) or not mesh.uv_layers or
            not mesh.polygons or len(mesh.loops) != 3 * len(mesh.polygons)):
        raise ValueError("Baking requires triangles, a UV0 atlas and one placeholder per material")
    if size < 1 or samples < 1 or not (0 <= detail <= 1 and 0 <= wear <= 1):
        raise ValueError("Invalid bake parameters")
    dest = Path(output_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    uv = mesh.uv_layers[0].name
    scene = bpy.context.scene
    area = sum(p.area for p in mesh.polygons)
    pitch = max(.06, math.sqrt(area / .6) * 3 / size)
    radius = max(.01, min(25.0, obj.dimensions.length * .12))
    margin = options["margin_px"]
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = False
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj

    originals = list(mesh.materials)
    graphs, sources, baked, maps = [], {}, {}, {}
    temps, mask = [], None
    try:
        for index, key in enumerate(slots):
            mat = bpy.data.materials.new("ALCT_Bake_" + key)
            temps.append(mat)
            mesh.materials[index] = mat
            graph = _Graph(mat, uv)
            shaders = graph.source(materials[key], sources, 0, 0, None, pitch, radius, samples,
                                   source_uv or uv, projected=projected)
            graphs.append((graph, shaders, graph.node("TexImage")))
        for key in ("BaseColor", "Normal", "ORM"):
            if key == "Normal" and not any("normal" in m["textures"] for m in materials.values()):
                # The exact projected tangent frame already matches this low UV layout.
                # Re-baking it would add a second round of grazing-angle interpolation.
                import shutil
                path = dest / "Normal.png"
                shutil.copyfile(dest / "projection" / "Normal.png", path)
                baked[key] = bpy.data.images.load(str(path), check_existing=False)
                baked[key].colorspace_settings.name = "Non-Color"
                maps[key] = dict(source="projection/Normal.png", colorspace="Non-Color")
                continue
            baked[key], maps[key], mask = _write_atlas(
                graphs, obj, dest / (key + ".png"), size, margin, mask)
    finally:
        for i, original in enumerate(originals):
            mesh.materials[i] = original
        for mat in temps:
            bpy.data.materials.remove(mat)
        for img in sources.values():
            bpy.data.images.remove(img)
    for index, key in enumerate(slots):
        mat = mesh.materials[index]
        if mat is None or mat.users > 1:
            mat = bpy.data.materials.new(key)
            mesh.materials[index] = mat
        _Graph(mat, uv).preview(baked)
    return {"engine": "Cycles CPU", "method": "high_to_low_then_uv_layers", "resolution": size,
            "samples": samples, "slots": slots, "normal_space": "tangent_opengl", "source_uv": source_uv or uv,
            "orm": ["ambient_occlusion", "roughness", "metallic"], "maps": maps,
            "detail": detail, "wear": wear, "margin_px": margin,
            "ao_radius_cm": radius, "grain_pitch_cm": pitch,
            "coverage_with_margin": float(mask.mean())}
