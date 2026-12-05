"""Persistent UE materials for the optional ALCT sRGB object color."""

import unreal as u

from alct.blockout import BlockoutError


FOLDER = "/Game/ALCT/Generated/BlockoutColors"
MASTER_NAME = "M_ALCT_BlockoutColor"
PARAMETER = "BlockoutColor"
TAG = "ALCT_BlockoutColor"
lib = u.EditorAssetLibrary
edit = u.MaterialEditingLibrary


def color_path(hex_color):
    return f"{FOLDER}/MI_ALCT_{hex_color[1:].upper()}"


def material_path(obj):
    return color_path(obj["color_hex"]) if "color_hex" in obj else obj.get("material_path")


def linear_color(hex_color):
    def decode(text):
        srgb = int(text, 16) / 255
        return srgb / 12.92 if srgb <= 0.04045 else ((srgb + 0.055) / 1.055) ** 2.4

    return u.LinearColor(*(decode(hex_color[i:i+2]) for i in (1, 3, 5)), 1.0)


def checked_color(asset, hex_color):
    if not isinstance(asset, u.MaterialInstanceConstant) or asset.get_path_name().split(".")[0] != color_path(hex_color):
        return False
    parent = asset.get_editor_property("parent")
    if not parent or lib.get_metadata_tag(parent, TAG) != "master:1":
        return False
    expected = linear_color(hex_color)
    actual = edit.get_material_instance_vector_parameter_value(asset, PARAMETER)
    return all(abs(getattr(actual, c) - getattr(expected, c)) < 0.0001 for c in "rgba")


def save(asset):
    if not lib.save_loaded_asset(asset, False):
        raise BlockoutError("MATERIAL_FAILED", f"Could not save {asset.get_path_name()}.")


def ensure_master():
    path = f"{FOLDER}/{MASTER_NAME}"
    if lib.does_asset_exist(path):
        asset = u.load_asset(path)
        if not isinstance(asset, u.Material) or lib.get_metadata_tag(asset, TAG) != "master:1":
            raise BlockoutError("MATERIAL_CONFLICT", f"Reserved ALCT color path is already in use: {path}.")
        return asset
    tools = u.AssetToolsHelpers.get_asset_tools()
    asset = tools.create_asset(MASTER_NAME, FOLDER, u.Material, u.MaterialFactoryNew())
    if not asset:
        raise BlockoutError("MATERIAL_FAILED", f"Could not create {path}.")
    swatch = edit.create_material_expression(asset, u.MaterialExpressionVectorParameter, -280, 0)
    swatch.set_editor_property("parameter_name", PARAMETER)
    swatch.set_editor_property("default_value", u.LinearColor(0.5, 0.5, 0.5, 1))
    rough = edit.create_material_expression(asset, u.MaterialExpressionConstant, -280, 160)
    rough.set_editor_property("r", 0.83)
    if not (edit.connect_material_property(swatch, "", u.MaterialProperty.MP_BASE_COLOR)
            and edit.connect_material_property(rough, "", u.MaterialProperty.MP_ROUGHNESS)):
        raise BlockoutError("MATERIAL_FAILED", "Could not connect the ALCT color material.")
    edit.recompile_material(asset)
    lib.set_metadata_tag(asset, TAG, "master:1")
    save(asset)
    return asset


def ensure_colors(hex_colors):
    result = {}
    colors = {value.upper() for value in hex_colors}
    if not colors:
        return result
    master = ensure_master()
    tools = u.AssetToolsHelpers.get_asset_tools()
    for hex_color in sorted(colors):
        path = color_path(hex_color)
        if lib.does_asset_exist(path):
            asset = u.load_asset(path)
            if not checked_color(asset, hex_color):
                raise BlockoutError("MATERIAL_CONFLICT", f"Saved material does not match {hex_color}: {path}.")
        else:
            name = path.rsplit("/", 1)[1]
            asset = tools.create_asset(name, FOLDER, u.MaterialInstanceConstant, u.MaterialInstanceConstantFactoryNew())
            if not asset:
                raise BlockoutError("MATERIAL_FAILED", f"Could not create {path}.")
            edit.set_material_instance_parent(asset, master)
            value = u.VectorParameterValue(u.MaterialParameterInfo(PARAMETER), linear_color(hex_color))
            asset.set_editor_property("vector_parameter_values", [value])
            edit.update_material_instance(asset)
            if not checked_color(asset, hex_color):
                raise BlockoutError("MATERIAL_FAILED", f"Could not read back the color {hex_color} on {path}.")
            save(asset)
        result[path] = asset
    return result
