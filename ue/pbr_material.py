"""Publish a self-contained, editable metallic/roughness material for one UE slot."""

import math
from pathlib import Path
import shutil
import tempfile

import unreal as u

from alct.blockout import BlockoutError


_lib = u.EditorAssetLibrary
_edit = u.MaterialEditingLibrary
_names = {
    "base_color": "BaseColor", "normal": "Normal", "orm": "ORM",
    "ao": "AO", "roughness": "Roughness", "metallic": "Metallic",
}
_orm = {"ao": "R", "roughness": "G", "metallic": "B"}


def _check(condition, message):
    if not condition:
        raise BlockoutError("PBR_MATERIAL", message)


def _package(asset):
    return asset.get_path_name().split(".")[0] if asset else None


def _save(asset):
    _check(_lib.save_loaded_asset(asset, False), f"Could not save {_package(asset)}.")


def _set(obj, **properties):
    for key, value in properties.items():
        obj.set_editor_property(key, value)
    return obj


def _settings(key, spec):
    compression, sampler = {
        "base_color": ("TC_DEFAULT", "COLOR"), "normal": ("TC_NORMALMAP", "NORMAL"),
    }.get(key, ("TC_MASKS", "MASKS"))
    settings = dict(
        compression_settings=getattr(u.TextureCompressionSettings, compression),
        srgb=key == "base_color", virtual_texture_streaming=False,
        flip_green_channel=key == "normal" and spec.get("normal_format", "directx") == "opengl",
    )
    return settings, getattr(u.MaterialSamplerType, "SAMPLERTYPE_" + sampler)


def _import_texture(folder, name, key, spec):
    source = Path(spec["textures"][key])
    stem = f"T_{name}_{_names[key]}"
    package = f"{folder}/{stem}"
    _check(not _lib.does_asset_exist(package), f"Texture path in use: {package}.")
    # Interchange may ignore destination_name. Stage one file per directory to
    # prevent accidental UDIM discovery and restore the artist's reimport path.
    saved = u.Paths.convert_relative_path_to_full(u.Paths.project_saved_dir())
    with tempfile.TemporaryDirectory(prefix="ALCT_Texture_", dir=saved) as scratch:
        staged = Path(scratch) / (stem + source.suffix.lower())
        shutil.copyfile(source, staged)
        task = _set(u.AssetImportTask(), filename=str(staged), destination_path=folder,
                    destination_name=stem, replace_existing=False, automated=True, save=False)
        u.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
        textures = [obj for obj in task.get_objects() if isinstance(obj, u.Texture2D)]
        _check(len(textures) == 1 and _package(textures[0]) == package, f"Could not import {source} as {package}.")
        texture = textures[0]
        texture.get_editor_property("asset_import_data").scripted_add_filename(str(source), 0, "")
        settings, _ = _settings(key, spec)
        _set(texture, **settings)
        _save(texture)
        return texture


def _parameters(spec):
    maps = spec.get("textures", {})
    color = u.LinearColor(*spec.get("base_color", [1, 1, 1]), 1.0)
    # Values are factors when a channel has a map, absolute values otherwise.
    scalars = {"AO": spec.get("ao", 1.0)}
    for key, default in (("metallic", 0.0), ("roughness", 0.5)):
        scalars[_names[key]] = spec.get(key, 1.0 if key in maps or "orm" in maps else default)
    if maps:
        scalars["UVScale"] = spec.get("uv_scale", 1.0)
    if "normal" in maps:
        scalars["NormalStrength"] = spec.get("normal_strength", 1.0)
    return color, scalars


def _graph(master, textures, spec, color, scalars):
    def node(kind, inputs=None, **properties):
        cls = getattr(u, "MaterialExpression" + kind)
        expr = _set(_edit.create_material_expression(master, cls), **properties)
        for pin, value in (inputs or {}).items():
            src, channel = value if isinstance(value, tuple) else (value, "")
            _check(_edit.connect_material_expressions(src, channel, expr, pin), f"Cannot wire {kind}.{pin}.")
        return expr

    def output(prop, expr):
        target = getattr(u.MaterialProperty, "MP_" + prop)
        _check(_edit.connect_material_property(expr, "", target), f"Cannot wire {prop}.")

    params = {k: node("ScalarParameter", parameter_name=k, default_value=v) for k, v in scalars.items()}
    samples = {}
    if textures:
        uv = node("Multiply", {"A": node("TextureCoordinate"), "B": params["UVScale"]})
        for key, texture in textures.items():
            _, sampler = _settings(key, spec)
            samples[key] = node("TextureSampleParameter2D", {"UVs": uv}, texture=texture,
                                sampler_type=sampler, parameter_name=_names[key] + "Map")
    base = node("VectorParameter", parameter_name="BaseColor", default_value=color)
    if "base_color" in samples:
        base = node("Multiply", {"A": base, "B": (samples["base_color"], "RGB")})
    output("BASE_COLOR", base)
    for key, channel in _orm.items():
        value = params[_names[key]]
        if "orm" in samples or key in samples:
            mask = (samples["orm"], channel) if "orm" in samples else (samples[key], "R")
            value = node("Multiply", {"A": value, "B": mask})
        output("AMBIENT_OCCLUSION" if key == "ao" else key.upper(), value)
    if "normal" in samples:
        # UE normal samplers already decode tangent-space XYZ. Scale only XY.
        normal = samples["normal"]
        xy = node("ComponentMask", {"": normal}, r=True, g=True, b=False, a=False)
        xy = node("Multiply", {"A": xy, "B": params["NormalStrength"]})
        z = node("Max", {"A": (normal, "B")}, const_b=1e-5)
        output("NORMAL", node("Normalize", {"": node("AppendVector", {"A": xy, "B": z})}))
    _edit.layout_material_expressions(master)
    _edit.recompile_material(master)


def build_material(folder, name, spec, *, atlas=None):
    """Create new packages only. Validation and output reservation belong to the publisher."""
    tools = u.AssetToolsHelpers.get_asset_tools()
    for prefix in ("M_", "MI_"):
        path = f"{folder}/{prefix}{name}"
        _check(not _lib.does_asset_exist(path), f"Material path in use: {path}.")
    # Hero slots retain independent instances but sample the same three textures.
    textures = {} if atlas is None else atlas
    for key in spec.get("textures", {}):
        if key not in textures:
            textures[key] = _import_texture(folder, spec.get("atlas_name", name), key, spec)
    color, scalars = _parameters(spec)
    master = tools.create_asset("M_" + name, folder, u.Material, u.MaterialFactoryNew())
    _check(master, f"Could not create M_{name}.")
    _graph(master, textures, spec, color, scalars)
    _save(master)
    instance = tools.create_asset("MI_" + name, folder, u.MaterialInstanceConstant, u.MaterialInstanceConstantFactoryNew())
    _check(instance, f"Could not create MI_{name}.")
    _edit.set_material_instance_parent(instance, master)
    _edit.set_material_instance_vector_parameter_value(instance, "BaseColor", color)
    for key, value in scalars.items():
        _edit.set_material_instance_scalar_parameter_value(instance, key, value)
    for key, texture in textures.items():
        _edit.set_material_instance_texture_parameter_value(instance, _names[key] + "Map", texture)
    _edit.update_material_instance(instance)
    _save(instance)
    return instance


def verify_material(material, folder, name, spec):
    """Verify serialized shader inputs and dependencies without reopening source images."""
    _check(isinstance(material, u.MaterialInstanceConstant) and _package(material) == f"{folder}/MI_{name}",
           f"Missing material instance MI_{name}.")
    master = material.get_editor_property("parent")
    _check(isinstance(master, u.Material) and _package(master) == f"{folder}/M_{name}", f"Wrong parent of MI_{name}.")
    maps = spec.get("textures", {})
    outputs = ["BASE_COLOR", "AMBIENT_OCCLUSION", "METALLIC", "ROUGHNESS"]
    if "normal" in maps:
        outputs.append("NORMAL")
    for key in outputs:
        prop = getattr(u.MaterialProperty, "MP_" + key)
        _check(_edit.get_material_property_input_node(master, prop), f"{name} has no {key} input.")
    color, scalars = _parameters(spec)
    actual = _edit.get_material_instance_vector_parameter_value(material, "BaseColor")
    _check(all(abs(getattr(actual, c) - getattr(color, c)) < 1e-5 for c in "rgba"), f"Wrong tint on {name}.")
    available = {str(k) for k in _edit.get_scalar_parameter_names(material)}
    for key, expected in scalars.items():
        value = _edit.get_material_instance_scalar_parameter_value(material, key)
        _check(key in available and math.isclose(value, expected, rel_tol=1e-5, abs_tol=1e-6),
               f"Wrong {key} on {name}.")
    samples = {
        str(expr.get_editor_property("parameter_name")): expr
        for expr in _edit.get_material_expressions(master) if isinstance(expr, u.MaterialExpressionTextureSampleParameter2D)
    }
    textures = {}
    for key in maps:
        param = _names[key] + "Map"
        tex = _edit.get_material_instance_texture_parameter_value(material, param)
        path = f"{folder}/T_{spec.get('atlas_name', name)}_{_names[key]}"
        _check(isinstance(tex, u.Texture2D) and _package(tex) == path
               and _edit.get_material_default_texture_parameter_value(master, param) == tex,
               f"Missing or incorrect {param} dependency on {name}.")
        settings, sampler = _settings(key, spec)
        _check(param in samples and samples[param].get_editor_property("sampler_type") == sampler,
               f"Wrong texture sampler for {param} on {name}.")
        for field, expected in settings.items():
            _check(tex.get_editor_property(field) == expected, f"Wrong {field} on {path}.")
        size = [tex.blueprint_get_size_x(), tex.blueprint_get_size_y()]
        _check(min(size) > 0, f"Empty texture {path}.")
        textures[key] = dict(path=path, size=size, srgb=settings["srgb"], sampler=sampler.name,
                             flip_green_channel=settings["flip_green_channel"],
                             compression=settings["compression_settings"].name)
    return dict(instance=_package(material), master=_package(master), textures=textures,
                base_color=[actual.r, actual.g, actual.b], parameters=scalars)
