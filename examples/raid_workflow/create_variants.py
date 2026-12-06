"""Create the random and conditional exit classes after compiling the base Blueprint."""
import argparse
import unreal as u


def create_variants(asset_root):
    root = asset_root.rstrip("/")
    parent = u.EditorAssetLibrary.load_blueprint_class(root + "/BP_WangshuExtractionBay")
    if not parent:
        raise ValueError("Generate the extraction bay Blueprint first")
    for name, flag in (("BP_WangshuScheduledBay", "RandomService"), ("BP_WangshuConditionalBay", "NeedsCondition")):
        path = root + "/" + name
        asset = u.EditorAssetLibrary.load_asset(path) if u.EditorAssetLibrary.does_asset_exist(path) else None
        if not asset:
            factory = u.BlueprintFactory()
            factory.set_editor_property("parent_class", parent)
            asset = u.AssetToolsHelpers.get_asset_tools().create_asset(name, root, u.Blueprint, factory)
        cls = u.EditorAssetLibrary.load_blueprint_class(path)
        if not asset or not cls or not isinstance(u.get_default_object(cls), type(u.get_default_object(parent))):
            raise RuntimeError(f"Unexpected Blueprint class at {path}")
        defaults = u.get_default_object(cls)
        if defaults.get_editor_property(flag):
            continue
        asset.modify()
        defaults.modify()
        defaults.set_editor_property(flag, True)
        if not u.EditorAssetLibrary.save_loaded_asset(asset, False):
            raise RuntimeError("Failed to save " + path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asset-root", default="/Game/Levels/Testing/ALCT/WangshuRaid")
    create_variants(parser.parse_args().asset_root)
