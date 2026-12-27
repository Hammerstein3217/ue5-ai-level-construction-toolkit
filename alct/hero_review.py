"""Isolated Cycles review passes for the hero asset worker (runs inside Blender)."""

from contextlib import contextmanager
import math
from pathlib import Path
import tempfile

import bpy
from mathutils import Matrix, Vector
import numpy as np


# Camera azimuth from +X, elevation from horizontal. Z is always up.
VIEWS = (("front", -56, 22), ("back", 131, 12), ("high", -134, 61))
LIMITS = {
    "coverage_min": .003, "coverage_max": .86, "margin_min": .025,
    "span_min": .55, "span_max": .95, "offset_max": .14,
    "median_min": .09, "median_max": .90, "p95_min": .19,
    "crushed_max": .40, "clipped_max": .06, "contrast_min": .055,
}


def _checker(mat, uv_name):
    if not mat.node_tree:
        mat.use_nodes = True
    tree = mat.node_tree
    uv = tree.nodes.new("ShaderNodeUVMap")
    uv.uv_map = uv_name  # The atlas is UV0 even when UV1 is active for lightmaps.
    grid = tree.nodes.new("ShaderNodeTexChecker")
    grid.inputs["Color1"].default_value = (.025, .049, .084, 1)
    grid.inputs["Color2"].default_value = (.68, .80, .84, 1)
    grid.inputs["Scale"].default_value = 18
    shader = tree.nodes.get("Principled BSDF")
    shader.inputs["Roughness"].default_value = .78
    tree.links.new(uv.outputs["UV"], grid.inputs["Vector"])
    tree.links.new(grid.outputs["Color"], shader.inputs["Base Color"])


def _normalize(obj):
    # Keep the original mesh and UVs immutable. Work at a constant optical scale
    # even for centimetre meshes with an offset pivot or unapplied transforms.
    co = np.empty((len(obj.data.vertices), 3), dtype=np.float32)
    obj.data.vertices.foreach_get("co", co.ravel())
    m = np.array(obj.matrix_world, dtype=np.float64)
    points = co @ m[:3, :3].T
    low, high = points.min(axis=0), points.max(axis=0)
    extent = float((high - low).max())
    if not np.isfinite(m).all() or not np.isfinite(extent) or extent <= 0:
        raise ValueError("Cannot review zero-size or non-finite geometry")
    center = (high + low) / 2
    m[:3, 3] = -center
    m[:3, :] *= 2 / extent
    return Matrix(m), ((points - center) * (2 / extent)).astype(np.float32)


@contextmanager
def _studio(obj, matrix, size, samples, uv):
    # A separate scene excludes even hidden source objects and preserves the
    # caller's render/bake settings, selected objects, material slots and world.
    original = bpy.context.scene
    scene = bpy.data.scenes.new("Hero review")
    created = [scene]

    def link(name, data):
        ob = bpy.data.objects.new(name, data)
        created.append(ob)
        scene.collection.objects.link(ob)
        return ob

    try:
        hero = link("Subject", obj.data)
        hero.matrix_world = matrix
        if uv:
            mat = bpy.data.materials.new("Review UV")
            created.append(mat)
            _checker(mat, obj.data.uv_layers[0].name)
            scene.view_layers[0].material_override = mat
        else:
            for source, dest in zip(obj.material_slots, hero.material_slots):
                if source.link == "OBJECT":
                    dest.link = "OBJECT"
                    dest.material = source.material

        cam = bpy.data.cameras.new("Review lens")
        created.append(cam)
        cam.sensor_fit = "HORIZONTAL"
        scene.camera = link("Review camera", cam)
        world = bpy.data.worlds.new("Studio ambience")
        created.append(world)
        if not world.node_tree:
            world.use_nodes = True
        scene.world = world
        bg = world.node_tree.nodes.get("Background")
        bg.inputs[0].default_value = (.88, .92, 1, 1)
        bg.inputs[1].default_value = .24
        lights = []
        for name, color, width, height in (
                ("Key", (1, .95, .88), 3.2, 2.8),
                ("Fill", (.81, .90, 1), 3.8, 3.0),
                ("Rim", (.88, .94, 1), 1.4, 3.6)):
            lamp = bpy.data.lights.new(name, "AREA")
            created.append(lamp)
            lamp.shape = "RECTANGLE"
            lamp.size, lamp.size_y, lamp.color = width, height, color
            lights.append(link(name, lamp))
        scene.render.engine = "CYCLES"
        if original.render.engine == "CYCLES":
            scene.cycles.device = original.cycles.device
        scene.cycles.samples = samples
        scene.cycles.max_bounces = 5
        scene.cycles.use_denoising = True
        scene.cycles.denoiser = "OPENIMAGEDENOISE"
        scene.cycles.use_adaptive_sampling = False
        scene.render.film_transparent = True
        scene.render.resolution_x = scene.render.resolution_y = size
        scene.render.resolution_percentage = 100
        scene.view_settings.view_transform = "AgX"
        scene.view_settings.look = "AgX - Medium High Contrast"
        yield scene, lights
    finally:
        if bpy.context.window and bpy.context.window.scene == scene:
            bpy.context.window.scene = original
        bpy.data.batch_remove(ids=created)


def _frame(scene, lights, points, view, settings):
    _, az, el = view
    a, e = math.radians(az), math.radians(el)
    direction = Vector((math.cos(a) * math.cos(e), math.sin(a) * math.cos(e), math.sin(e)))
    camera = scene.camera
    camera.location = direction * 5.5
    rotation = (-direction).to_track_quat("-Z", "Y")
    camera.rotation_euler = rotation.to_euler()
    # Fit the *projected vertices*, not a conservative 3D bounding box.
    local = points @ np.array(rotation.to_matrix(), dtype=np.float32)
    projected = local[:, :2] / (5.5 - local[:, 2:])
    low, high = projected.min(axis=0), projected.max(axis=0)
    scale = settings["span"] / max(1e-6, float((high - low).max()))
    camera.data.lens = camera.data.sensor_width * scale
    camera.data.shift_x, camera.data.shift_y = (low + high) * (.5 * scale) + settings["shift"]
    contrast = settings["key_ratio"]
    for light, pos, watts in zip(
            lights, ((-2.6, 3.1, 3.1), (3.4, .45, 2.1), (1.6, 2.6, -2.5)),
            (230 * contrast, 72 / contrast, 205)):
        light.location = rotation @ Vector(pos)
        light.rotation_euler = (-light.location).to_track_quat("-Z", "Y").to_euler()
        light.data.energy = watts
    scene.view_settings.exposure = settings["ev"]


@contextmanager
def _pixels(path, size, display=False):
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        if tuple(image.size) != (size, size):
            raise RuntimeError(f"Unexpected image size for {path.name}: {tuple(image.size)}")
        if display:
            # Inspect the actual AgX-encoded delivery PNG in display space.
            image.colorspace_settings.name = "Non-Color"
        rgba = np.empty((size, size, 4), dtype=np.float32)
        image.pixels.foreach_get(rgba.ravel())
        yield image, rgba
    finally:
        bpy.data.images.remove(image)


def _render(scene, temp, path, size):
    fmt = scene.render.image_settings
    fmt.file_format, fmt.color_mode, fmt.color_depth = "OPEN_EXR", "RGBA", "32"
    scene.render.filepath = str(temp)
    result = bpy.ops.render.render(scene=scene.name, write_still=True)
    if "FINISHED" not in result:
        raise RuntimeError(f"Cycles render failed for {path.name}: {result}")
    with _pixels(temp, size) as (image, rgba):
        invalid = int((~np.isfinite(rgba)).sum())
        if invalid:
            np.nan_to_num(rgba, copy=False, nan=0, posinf=0, neginf=0)
        alpha = rgba[:, :, 3].clip(0, 1)
        # Cycles EXRs store premultiplied scene-linear RGBA. Composite a soft
        # vignette behind the silhouette without letting it affect the metrics.
        t = np.linspace(-1, 1, size, dtype=np.float32)
        falloff = np.exp(-1.6 * ((t[None, :] + .18) ** 2 + (t[:, None] - .27) ** 2))
        weight = (1 - alpha) * (2 ** -scene.view_settings.exposure)
        for channel, base, gain in ((0, .018, .054), (1, .026, .067), (2, .041, .082)):
            rgba[:, :, channel] += weight * (base + gain * falloff)
        rgba[:, :, 3] = 1
        image.pixels.foreach_set(rgba.ravel())
        image.update()
        fmt.file_format, fmt.color_mode, fmt.color_depth = "PNG", "RGB", "8"
        image.save_render(filepath=str(path), scene=scene)
    del rgba, falloff, weight
    with _pixels(path, size, display=True) as (_, png):
        return _measure(alpha, png[:, :, :3], invalid)


def _measure(alpha, rgb, invalid):
    n = len(alpha)
    mask = alpha >= .5
    issues = []
    if invalid or not np.isfinite(rgb).all():
        issues.append("non_finite_pixels")
    result = {"coverage": float(alpha.mean()), "non_finite_values": invalid, "issues": issues}
    if not mask.any():
        issues.append("empty_foreground")
        return result
    silhouette = alpha > .05
    xs = np.flatnonzero(silhouette.any(axis=0))
    ys = np.flatnonzero(silhouette.any(axis=1))
    x0, x1, y0, y1 = int(xs[0]), int(xs[-1]) + 1, int(ys[0]), int(ys[-1]) + 1
    margin = min(x0, y0, n - x1, n - y1) / n
    span = max(x1 - x0, y1 - y0) / n
    offset = [(x0 + x1 - n) / (2 * n), (y0 + y1 - n) / (2 * n)]
    foreground = rgb[mask]
    luma = foreground @ np.array([.2126, .7152, .0722], dtype=np.float32)
    p05, median, p95 = map(float, np.percentile(luma, (5, 50, 95)))
    crushed = float((luma <= .025).mean())
    clipped = float((luma >= .985).mean())
    result.update(bounds_px=[x0, n - y1, x1, n - y0], margin=margin, span=span, offset=offset,
                  p05=p05, median=median, p95=p95, contrast=p95 - p05,
                  crushed=crushed, clipped=clipped)
    if not LIMITS["coverage_min"] <= result["coverage"] <= LIMITS["coverage_max"]:
        issues.append("foreground_coverage")
    if margin < LIMITS["margin_min"]:
        issues.append("cut_edge" if margin == 0 else "insufficient_margin")
    if not LIMITS["span_min"] <= span <= LIMITS["span_max"]:
        issues.append("framing")
    if max(map(abs, offset)) > LIMITS["offset_max"]:
        issues.append("off_center")
    if median < LIMITS["median_min"] or p95 < LIMITS["p95_min"] or crushed > LIMITS["crushed_max"]:
        issues.append("underexposed")
    if median > LIMITS["median_max"] or clipped > LIMITS["clipped_max"]:
        issues.append("overexposed")
    if p95 - p05 < LIMITS["contrast_min"]:
        issues.append("low_contrast")
    return result


def _adjust(settings, view):
    if "span" not in view:
        return settings
    # Use the measured silhouette to refine framing, and meter midtones with
    # highlight protection. A dark finish should remain darker than a white one.
    factor = .845 / view["span"] if view["margin"] else .8
    span = min(1.35, max(.35, settings["span"] * factor))
    shift = [(s + d) * span / settings["span"] for s, d in zip(settings["shift"], view["offset"])]
    mid = max(.01, view["median"])
    high = max(.01, view["p95"])
    delta = min(1.5 * math.log2(.49 / mid), 3 * math.log2(.86 / high))
    if "overexposed" in view["issues"]:
        delta = min(-1.25, delta)
    elif "underexposed" in view["issues"]:
        delta = max(1.35, delta)
    ev = max(-5, min(5, settings["ev"] + max(-3, min(3, delta))))
    # Shape the actual key-to-fill balance in addition to metering exposure.
    # A flat face needs more directional light, a harsh specular edge less.
    ratio = settings["key_ratio"] * 2 ** (.65 * (.42 - view["contrast"]))
    if "low_contrast" in view["issues"]:
        ratio *= 1.4
    return {"span": span, "shift": shift, "ev": ev, "key_ratio": min(3, max(.7, ratio))}


def review(obj, output_dir, options, phase):
    """Render a checker pair or 2–5 measured beauty passes. Last pass gates delivery."""
    if phase not in {"uv", "beauty"}:
        raise ValueError("Expected uv or beauty review")
    uv = phase == "uv"
    size, samples = options["review_size"], options["samples"]
    count = 1 if uv else options["rounds"]
    if not (256 <= size <= 2048 and 1 <= samples <= 128 and (uv or 2 <= count <= 5)):
        raise ValueError("Invalid review size, sample count or round count")
    if obj.type != "MESH" or not obj.data.polygons or (uv and not obj.data.uv_layers):
        raise ValueError("Review requires a mesh with faces and a UV layer for checker review")
    output_dir = Path(output_dir).resolve()
    folder = output_dir / "review"
    folder.mkdir(exist_ok=True, parents=True)
    angles = VIEWS[:2] if uv else VIEWS
    settings = [{"span": .835 if uv else .775, "shift": [0., 0.], "ev": 0., "key_ratio": 1.}
                for _ in angles]
    matrix, points = _normalize(obj)
    rounds = []
    with tempfile.TemporaryDirectory() as tmp, _studio(obj, matrix, size, samples, uv) as rig:
        scene, lights = rig
        for number in range(1, count + 1):
            views = []
            for index, view in enumerate(angles):
                path = folder / f"{phase}_{number:02d}_{index+1:02d}.png"
                _frame(scene, lights, points, view, settings[index])
                metrics = _render(scene, Path(tmp) / "subject.exr", path, size)
                views.append(dict(file=path.relative_to(output_dir).as_posix(), angle=view[0],
                                  azimuth=view[1], elevation=view[2], settings=settings[index],
                                  passed=not metrics["issues"], **metrics))
                settings[index] = _adjust(settings[index], metrics)
            rounds.append(dict(round=number, views=views, passed=all(v["passed"] for v in views)))
    return dict(phase=phase, passed=rounds[-1]["passed"], rounds=rounds, limits=LIMITS,
                engine="CYCLES", samples=samples, size=size)
