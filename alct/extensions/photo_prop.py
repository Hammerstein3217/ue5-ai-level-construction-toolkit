"""Experimental two-view reconstruction for static game-art props."""

import math
from pathlib import Path
import struct
import time
import uuid

from ..blockout import BlockoutError, SLUG, bounded, digest, fields, map_path, validate_plan
from ..editor import file_hash, read_path, write_json


VERSION = 1
ASSET_ROOT = "/Game/Levels/Testing/ALCT/PhotoPropAssets"
MESH_HEADER = struct.Struct("<8sII")
MESH_MAGIC = b"ALCTPH01"


def mesh_buffer_layout(header, byte_count):
    """Validate the packed file before allocating the engine's signed-index arrays."""
    if len(header) < MESH_HEADER.size:
        raise BlockoutError("PHOTO_BUFFER", "Mesh buffer is truncated.")
    magic, vertices, triangles = MESH_HEADER.unpack_from(header)
    if magic != MESH_MAGIC or vertices < 3 or triangles < 4:
        raise BlockoutError("PHOTO_BUFFER", "Mesh buffer header or count is invalid.")
    # ALCTPH01 stores uint32 counts. GeometryScript uses TArray and FIntVector (int32).
    if vertices >= 1 << 31 or triangles >= 1 << 31:
        raise BlockoutError("PHOTO_BUFFER", "Mesh buffer counts cannot be represented by UE int32 arrays.")
    start = MESH_HEADER.size
    color_start = start + 12 * vertices
    index_start = color_start + 4 * vertices
    if byte_count != index_start + 12 * triangles:
        raise BlockoutError("PHOTO_BUFFER", "Mesh buffer length does not match its header.")
    return vertices, triangles, start, color_start, index_start


def mesh_buffer_faces(data, vertices):
    for face in struct.iter_unpack("<III", data):
        if max(face) >= vertices:
            raise BlockoutError("PHOTO_BUFFER", "Triangle vertex index is out of range.")
        yield face


def sources(brief_path):
    brief = read_path(brief_path)
    if not fields(brief, {"id", "description", "views", "length_cm", "estimated_depth_cm"}, {"samples_across"}):
        raise BlockoutError("INVALID_PHOTO_BRIEF", "Provide id, description, two views, length_cm and estimated_depth_cm.")
    if not isinstance(brief["id"], str) or not SLUG.fullmatch(brief["id"]):
        raise BlockoutError("INVALID_PHOTO_BRIEF", "id must be a lowercase ASCII slug.")
    if not isinstance(brief["description"], str) or not brief["description"].strip():
        raise BlockoutError("INVALID_PHOTO_BRIEF", "Describe the visual target.")
    if not bounded(brief["length_cm"], 1, 2000) or not bounded(brief["estimated_depth_cm"], 0.2, brief["length_cm"]):
        raise BlockoutError("INVALID_PHOTO_BRIEF", "Expected positive game-art length and estimated depth.")
    count = brief.get("samples_across", 680)
    if type(count) is not int or not 320 <= count <= 850:
        raise BlockoutError("INVALID_PHOTO_BRIEF", "samples_across must be an integer from 320 to 850.")
    views = brief["views"]
    if not fields(views, {"positive_y", "negative_y"}) or not all(isinstance(p, str) for p in views.values()):
        raise BlockoutError("INVALID_PHOTO_BRIEF", "Supply positive_y and negative_y image paths.")
    images = [Path(brief_path.parent, views[key]).resolve() for key in ("positive_y", "negative_y")]
    if not all(p.is_file() for p in images) or images[0] == images[1]:
        raise BlockoutError("PHOTO_MISSING", "Two distinct reference images are required.")
    return brief, images


def reconstruct(brief, paths, output):
    try:
        import numpy as np
        from PIL import Image, ImageOps
        from scipy import ndimage as nd
        from skimage.measure import marching_cubes
    except ImportError as exc:
        raise BlockoutError("PHOTO_DEPENDENCY", "photo-prop requires NumPy, Pillow, SciPy and scikit-image.") from exc

    def foreground(color):
        signal = (color.min(axis=2) < 225) | (color.mean(axis=2) < 236)
        mask = nd.binary_closing(signal, structure=np.ones((3, 3), dtype=bool))
        groups, _ = nd.label(mask)
        counts = np.bincount(groups.ravel())
        counts[0] = 0
        return groups == counts.argmax() if counts.any() else np.zeros_like(mask)

    def crop(path, mirror):
        with Image.open(path) as raw:
            picture = ImageOps.exif_transpose(raw).convert("RGB")
            picture.thumbnail((1800, 1800))
        if mirror:
            picture = ImageOps.mirror(picture)
        mask = foreground(np.asarray(picture))
        yi, xi = np.nonzero(mask)
        if yi.size < 1000 or yi.size > mask.size * 0.8:
            raise BlockoutError("PHOTO_SEGMENTATION", f"Could not isolate a prop on a white background in {path.name}.")
        return picture.crop((int(xi.min()), int(yi.min()), int(xi.max() + 1), int(yi.max() + 1)))

    front, back = [crop(path, mirror) for path, mirror in zip(paths, (False, True))]
    width = brief.get("samples_across", 680)
    height = round(width * (front.height / front.width + back.height / back.width) / 2)
    if not 35 <= height <= 700:
        raise BlockoutError("PHOTO_ASPECT", "Expected a horizontal prop with a usable silhouette.")
    padding = 6
    colors, distances = [], []
    for crop_image in (front, back):
        rgb = np.asarray(crop_image.resize((width, height), Image.Resampling.LANCZOS))
        rgb = np.pad(rgb, ((padding, padding), (padding, padding), (0, 0)), constant_values=255)
        mask = foreground(rgb)
        interior = nd.distance_transform_edt(mask)
        exterior, nearest = nd.distance_transform_edt(~mask, return_indices=True)
        distances.append((interior - exterior).astype(np.float32))
        colors.append(rgb[tuple(nearest)].astype(np.float32) / 255.0)

    # Derive a continuous outer surface. Two side photographs constrain X/Z and
    # their surface colors. Depth is an authored game-art budget, with shallow
    # relief inferred from brightness and rounded edges from the foreground mask.
    average = (distances[0] + distances[1]) * 0.5
    px_cm = brief["length_cm"] / (width - 1)
    half_px = brief["estimated_depth_cm"] / (2 * px_cm)
    depth = half_px * (0.36 + 0.64 * (1 - np.exp(-np.maximum(average, 0) / 6.0)))
    faces = []
    for color, distance in zip(colors, distances):
        lightness = color @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
        local_relief = nd.gaussian_filter(lightness, 1.15) - nd.gaussian_filter(lightness, 6.0)
        faces.append(depth + np.clip(local_relief * 6.0, -0.95, 0.95) * np.clip(distance / 3, 0, 1))

    depth_radius = math.ceil(half_px) + 4
    if depth_radius > 65 or (height + padding * 2) * (width + padding * 2) * (2 * depth_radius + 1) > 24_000_000:
        raise BlockoutError("PHOTO_VOLUME_LIMIT", "Reduce sample count or depth to fit the reconstruction budget.")
    field = np.empty((height + padding * 2, depth_radius * 2 + 1, width + padding * 2), dtype=np.float32)
    for index, depth_coord in enumerate(range(-depth_radius, depth_radius + 1)):
        local_half_depth = faces[0] if depth_coord >= 0 else faces[1]
        normalized = np.clip(abs(depth_coord) / np.maximum(local_half_depth, 0.5), 0, 1)
        photo_weight = 0.5 + np.sign(depth_coord) * normalized * 0.5
        planar = distances[0] * photo_weight + distances[1] * (1 - photo_weight)
        edge_rounding = 1.65 * (1 - np.sqrt(1 - normalized * normalized))
        field[:, index, :] = np.minimum(planar - edge_rounding, local_half_depth - abs(depth_coord))

    groups, _ = nd.label(field > 0)
    counts = np.bincount(groups.ravel())
    counts[0] = 0
    if not counts.any():
        raise BlockoutError("PHOTO_EMPTY", "The paired projections did not produce a volume.")
    main_group = counts.argmax()
    field[(field > 0) & (groups != main_group)] = -0.1
    del groups
    vertices, triangles, _, _ = marching_cubes(field, level=0, step_size=1, allow_degenerate=False)
    row, y, col = vertices.T
    y = y - depth_radius
    distances_to_face = nd.map_coordinates(depth, [row, col], order=1, mode="nearest")
    front_weight = np.clip(0.5 + y / np.maximum(distances_to_face, 0.75) * 0.85, 0, 1)[:, None]
    samples = [np.column_stack([nd.map_coordinates(rgb[..., channel], [row, col], order=1, mode="nearest")
                                for channel in range(3)]) for rgb in colors]
    color = samples[0] * front_weight + samples[1] * (1 - front_weight)
    color *= 0.94 + np.abs(front_weight - 0.5) * 0.12
    rough = np.clip(0.72 - (color.max(axis=1) - color.min(axis=1)) * 0.22, 0.49, 0.76)
    vertex_colors = np.rint(np.column_stack([np.clip(color, 0, 1), rough]) * 255).astype("u1")
    xyz = np.column_stack([col, y, -row]).astype(np.float32) * px_cm
    box_min, box_max = xyz.min(axis=0), xyz.max(axis=0)
    xyz -= (box_min + box_max) * 0.5
    xyz[:, 0] *= brief["length_cm"] / float(box_max[0] - box_min[0])

    p, q, r = (xyz[triangles[:, i]] for i in range(3))
    if np.einsum("ij,ij->", p, np.cross(q, r)) > 0:
        triangles = triangles[:, [0, 2, 1]]
    with output.open("wb") as target:
        target.write(MESH_HEADER.pack(MESH_MAGIC, len(xyz), len(triangles)))
        target.write(xyz.astype("<f4").tobytes())
        target.write(vertex_colors.tobytes())
        target.write(triangles.astype("<u4").tobytes())
    return {"vertices": len(xyz), "triangles": len(triangles),
            "extent_cm": [round(float(v), 4) for v in np.ptp(xyz, axis=0)],
            "view_pixels": [width, height], "voxel_depth": field.shape[1]}


def stage_plan(brief, asset, height_cm):
    ident = brief["id"]

    def uid(label):
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"alct:photo-prop:{ident}:{label}"))

    return validate_plan({
        "schema_version": "1.0", "plan_id": ident, "revision": 1,
        "player_start_cm": [-130, -95, 98],
        "objects": [
            {"id": uid("sample"), "label": "ALCT | Photo prop output", "location_cm": [0, 0, height_cm/2],
             "shape": {"kind": "asset", "path": asset}},
            {"id": uid("floor"), "label": "Review stage", "location_cm": [0, 0, -6],
             "shape": {"kind": "box", "size_cm": [450, 340, 12]}},
        ],
    })


def build(brief_path, editor):
    start = time.perf_counter()
    brief, images = sources(brief_path)
    source_hashes = [file_hash(path) for path in images]
    signature = digest({"version": VERSION, "brief": brief, "images": source_hashes})
    root = editor.saved / "PhotoProp" / brief["id"]
    root.mkdir(parents=True, exist_ok=True)
    output = root / "mesh.alctbin"
    receipt = root / "reconstruction.json"
    if receipt.is_file():
        existing = read_path(receipt)
        if signature != existing["signature"]:
            raise BlockoutError("PHOTO_DIFFERENT_INPUT", "Choose a new id for a changed brief or reference.")
        if output.is_file() and file_hash(output) == existing["mesh_sha256"]:
            mesh = existing["mesh"]
            mesh_reused = True
        else:
            raise BlockoutError("PHOTO_MESH_CHANGED", "The cached mesh fingerprint changed.")
    else:
        mesh = reconstruct(brief, images, output)
        mesh_reused = False
        write_json(receipt, {"signature": signature, "mesh_sha256": file_hash(output), "mesh": mesh})
    reconstruction_seconds = time.perf_counter() - start

    if abs(mesh["extent_cm"][0]-brief["length_cm"]) > .05 or min(mesh["extent_cm"]) <= 0:
        raise BlockoutError("PHOTO_SCALE_MISMATCH", "Reconstructed source dimensions do not match the game-art scale.")
    asset = f"{ASSET_ROOT}/{brief['id']}/SM_Exterior"
    before_bake = time.perf_counter()
    baked = editor.run("photo_bake", buffer=str(output), asset=asset, signature=signature)
    bake_seconds = time.perf_counter() - before_bake
    stage_path = root / "stage_plan.json"
    plan = stage_plan(brief, asset, mesh["extent_cm"][2])
    before_stage = time.perf_counter()
    if editor.level_file(map_path(plan)).exists():
        if stage_path.is_file():
            plan = validate_plan(read_path(stage_path))
        stage = editor.verify(plan)
    else:
        write_json(stage_path, plan)
        preview = editor.preview(plan)
        stage = editor.apply(plan, preview["preview_token"])
    report = {
        "method": "two_view_reference_projection_and_rounded_volume",
        "description": brief["description"],
        "source_names": [path.name for path in images], "source_sha256": source_hashes,
        "asset": baked, "stage": stage, "mesh": mesh, "reused_reconstruction": mesh_reused,
        "manual_model_edits": 0, "external_generation_calls": 0,
        "seconds": {"image_and_volume": round(reconstruction_seconds, 2), "ue_asset_bake": round(bake_seconds, 2),
                    "ue_stage_and_reload": round(time.perf_counter() - before_stage, 2),
                    "total": round(time.perf_counter() - start, 2)},
        "inferred": ["depth_between_side_photos", "side_photo_lighting_as_surface_color", "single_connected_shell"],
    }
    write_json(root / "benchmark.json", report)
    return report
