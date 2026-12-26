"""Prepare immutable, standalone PBR assets. No dependency on an editor map."""

from pathlib import Path
import re
import tempfile

from .blockout import ASSET_PATH, BlockoutError, bounded, digest, fields, vector
from .editor import Editor, file_hash, read_path, write_json
from .geometry import ENGINE_VERSION, GeometryDocument, blank, compiled, next_content, stable_id


# Bump this when baked output changes. Previous versions may still be in use in levels.
PUBLISHER = 1
ACTIONS = ("preview", "build", "verify", "export", "cook")
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,39}")
CHANNELS = {"base_color", "normal", "orm", "ao", "roughness", "metallic"}
FINISH = {
    "bevel_cm": (0, 1000), "bevel_segments": (1, 16), "bevel_angle_deg": (1, 175),
    "normal_angle_deg": (1, 175), "uv_tile_cm": (0.01, 100000), "chord_error_cm": (0.001, 1000),
}


def require(condition, message, code="INVALID_ASSET"):
    if not condition:
        raise BlockoutError(code, message)


def valid_name(value):
    return isinstance(value, str) and NAME.fullmatch(value)


def validate_finish(spec):
    require(fields(spec, set(), {*FINISH, "uv_mode", "lightmap_resolution"}), "Unexpected finish field.")
    for key, limits in FINISH.items():
        if key in spec:
            require(bounded(spec[key], *limits), f"Invalid {key}. Expected {limits}.")
    require(type(spec.get("bevel_segments", 3)) is int, "bevel_segments must be an integer.")
    require(spec.get("uv_mode", "box") in ("box", "unwrap"), "Use box or unwrap for uv_mode.")
    resolution = spec.get("lightmap_resolution", 128)
    require(type(resolution) is int and resolution in (32, 64, 128, 256, 512, 1024, 2048, 4096),
            "Use a power of two between 32 and 4096 for lightmap_resolution.")


def material(spec, base):
    require(fields(spec, set(), {"base_color", "roughness", "metallic", "ao", "normal_strength",
                                 "normal_format", "uv_scale", "textures"}), "Unexpected material field.")
    require(vector(spec.get("base_color", [1, 1, 1]), 3, 0, 1), "base_color must be linear RGB in [0,1].")
    for key in ("roughness", "metallic", "ao"):
        require(bounded(spec.get(key, 1), 0, 1), f"{key} must be in [0,1].")
    require(bounded(spec.get("normal_strength", 1), 0, 10), "Invalid normal_strength.")
    require(bounded(spec.get("uv_scale", 1), .001, 10000), "Invalid uv_scale.")
    require(spec.get("normal_format", "directx") in ("directx", "opengl"), "Unknown normal_format.")
    maps = spec.get("textures", {})
    require(fields(maps, set(), CHANNELS), "Unexpected texture channel.")
    require("orm" not in maps or not maps.keys() & {"ao", "roughness", "metallic"},
            "Use either ORM or separate AO, roughness and metallic maps.")
    require("normal" in maps or not ({"normal_strength", "normal_format"} & spec.keys()),
            "normal_strength and normal_format require a normal texture.")
    require(maps or "uv_scale" not in spec, "uv_scale requires a texture.")
    paths, hashes = {}, {}
    for key, filename in maps.items():
        require(isinstance(filename, str) and Path(filename).suffix.lower() in (".png", ".tga"),
                f"Expected a PNG or TGA file for {key}.")
        path = (base / filename).resolve()
        require(path.is_file(), f"Texture not found: {path}", "TEXTURE_NOT_FOUND")
        paths[key], hashes[key] = path.as_posix(), file_hash(path)
    return {**spec, "textures": paths}, {**spec, "textures": hashes}


def geometry(editor, source, base):
    if fields(source, {"document", "revision"}):
        doc, rev = source["document"], source["revision"]
        require(type(rev) is int and 1 <= rev <= 999, "Select a saved geometry revision.")
        entry = GeometryDocument(editor, doc).entry(rev)
        content = entry["content"]
        require(entry["revision"] == rev and digest(content) == entry["source_sha256"]
                and entry.get("generator_version", 1) == ENGINE_VERSION, "Geometry revision changed.", "STALE_STATE")
    elif fields(source, {"batch"}):
        require(isinstance(source["batch"], str), "Expected a Geometry 2.0 batch file.")
        batch = read_path(base / source["batch"])
        require(isinstance(batch, dict) and batch.get("expected_revision") == 0,
                "Use a self-contained batch starting at revision 0, or a saved document.")
        doc, rev = "asset", 1
        content = next_content(doc, blank(), batch)
    elif fields(source, {"shape"}):
        doc, rev = "asset", 1
        shape = source["shape"]
        require(isinstance(shape, dict) and isinstance(shape.get("kind"), str), "Missing shape kind.")
        content = {"definitions": {"body": shape},
                   "objects": {"body": {"definition": "body", "location_cm": [0, 0, 0],
                                        "uuid": stable_id(doc, "body")}}}
    else:
        raise BlockoutError("INVALID_ASSET", "Provide a shape, batch path, or document and revision.")
    require("heightfield" not in content, "A Landscape cannot be published as a Static Mesh.")
    rows = compiled(doc, rev, content)["objects"]
    require(all(row["shape"]["kind"] != "asset" for row in rows),
            "Use generated shapes. A UE asset reference already has its own UVs and materials.")
    return rows


def prepare(editor, recipe):
    data = read_path(recipe)
    require(fields(data, {"schema_version", "name", "source", "materials"},
                   {"slots", "pivot_cm", "finish", "collision", "nanite", "folder"})
            and data["schema_version"] == "1.0", "Expected a game-asset 1.0 recipe.")
    name = data["name"]
    root = data.get("folder", "/Game/ALCT/Assets")
    require(valid_name(name), "Provide an ASCII asset name up to 40 characters.")
    reserved = {"developers", "editor", "collections", "__externalactors__", "__externalobjects__"}
    require(isinstance(root, str) and root.startswith("/Game/") and ASSET_PATH.fullmatch(root)
            and not reserved.intersection(root.lower().split("/")), "Use a runtime Content folder under /Game/.")
    pivot = data.get("pivot_cm", [0, 0, 0])
    require(vector(pivot, 3, -1e6, 1e6), "Invalid pivot_cm.")
    collision = data.get("collision", "convex")
    require(collision in ("convex", "box", "complex"), "Use convex, box or complex collision.")
    nanite = data.get("nanite", False)
    require(type(nanite) is bool, "nanite must be boolean.")
    finish = data.get("finish", {})
    validate_finish(finish)
    materials = data["materials"]
    require(isinstance(materials, dict) and materials and all(valid_name(k) for k in materials)
            and len({k.lower() for k in materials}) == len(materials), "Use distinct ASCII material slot names.")
    params, hashes = {}, {}
    for key, spec in sorted(materials.items()):
        params[key], hashes[key] = material(spec, recipe.parent)
    rows = geometry(editor, data["source"], recipe.parent)
    parts = {obj["label"] for obj in rows if obj["shape"]["kind"] != "anchor"}
    require(parts, "No solid geometry to publish.")
    slots = data.get("slots", {})
    require(isinstance(slots, dict) and slots.keys() <= parts, "Unknown object in slots.")
    if len(params) == 1:
        slots = {part: slots.get(part, next(iter(params))) for part in parts}
    require(slots.keys() == parts and all(isinstance(s, str) for s in slots.values())
            and set(slots.values()) == params.keys(), "Assign each solid to a material slot and use every slot.")
    settings = dict(name=name, finish=finish, pivot_cm=pivot, slots=slots, collision=collision, nanite=nanite)
    signature = digest(dict(publisher=PUBLISHER, geometry=rows, materials=hashes, **settings))
    folder = f"{root}/{name}_{signature[:12]}"
    require(len(folder) + len(max(params, key=len)) + len(name) + 16 <= 240, "Shorten the output package path.")
    target = content_path(editor, folder)
    job = dict(folder=folder, signature=signature, materials=params, **settings)
    return job, rows, target


def content_path(editor, folder):
    content = (editor.project.parent / "Content").resolve()
    target = content / folder[6:]
    require(target.resolve().is_relative_to(content) and not target.is_symlink(),
            "Asset folder resolves outside Content.")
    return target


def stage_project(editor):
    # Avoid writing partial UE packages to Content. The staging project mounts
    # only its own Content, without the target level or game modules.
    root = editor.saved / "asset_jobs"
    root.mkdir(exist_ok=True, parents=True)
    stage = Path(tempfile.mkdtemp(dir=root))
    project = stage / "ALCTAsset.uproject"
    (stage / "Content").mkdir()
    (stage / "Config").mkdir()
    (stage / "Config" / "DefaultEngine.ini").write_text(
        "[/Script/WindowsTargetPlatform.WindowsTargetSettings]\n"
        "DefaultGraphicsRHI=DefaultGraphicsRHI_DX12\n"
        "-D3D12TargetedShaderFormats=PCD3D_SM5\n+D3D12TargetedShaderFormats=PCD3D_SM6\n"
        "+D3D11TargetedShaderFormats=PCD3D_SM5\n", encoding="utf-8")
    write_json(project, {"FileVersion": 3, "EngineAssociation": "5.8"})
    return Editor(project, editor.executable)


def publish(editor, recipe, action):
    require(action in ACTIONS, "Unknown asset action.")
    job, rows, target = prepare(editor, recipe)
    package = job["folder"] + "/SM_" + job["name"]
    report = dict(mesh=package, signature=job["signature"], parts=len(job["slots"]),
                  material_slots=list(job["materials"]), collision=job["collision"], nanite=job["nanite"])
    if action == "preview":
        return {**report, "exists": target.exists(), "finish": job["finish"], "slots": job["slots"]}
    with editor.apply_lock():
        if action == "build" and not target.exists():
            stage = stage_project(editor)
            report["geometry"] = stage.run("asset_build", objects=rows, **job)
            # Verify serialized assets in a fresh process before publishing any file.
            report["verified"] = stage.run("asset_verify", **job)
            require(prepare(editor, recipe)[0]["signature"] == job["signature"],
                    "Source changed while publishing.", "STALE_STATE")
            output = content_path(stage, job["folder"])
            require(output.is_dir() and not target.exists(), f"Output folder occupied: {target}", "ASSET_CONFLICT")
            target.parent.mkdir(parents=True, exist_ok=True)
            output.rename(target)
            report["created"] = True
        else:
            require(target.is_dir(), "Build this recipe before verifying or cooking it.", "ASSET_NOT_FOUND")
            report["verified"] = editor.run("asset_verify", export_fbx=action == "export", **job)
            report["created"] = False
        if action == "cook":
            from .asset_cook import cook

            report["cook"] = cook(stage_project(editor), target, job["folder"], report["verified"])
        receipt = editor.saved / "assets" / (digest(package) + "." + action + ".json")
        receipt.parent.mkdir(parents=True, exist_ok=True)
        write_json(receipt, {"recipe": str(recipe), "action": action, **report})
        return {**report, "receipt": str(receipt)}
