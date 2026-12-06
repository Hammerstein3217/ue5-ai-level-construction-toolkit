"""Apply raid sockets from a Paper Layout to its currently open UE editor level."""
import argparse
import json
import math
from pathlib import Path
import unreal as u


def transforms(socket, part):
    angle = math.radians(socket.get("yaw_deg", 0))
    dx, dy, dz = part["location_cm"]
    x, y, z = socket["location_cm"]
    pos = u.Vector(x + math.cos(angle)*dx - math.sin(angle)*dy,
                   y + math.sin(angle)*dx + math.cos(angle)*dy, z + dz)
    return pos, u.Rotator(yaw=socket.get("yaw_deg", 0) + part.get("yaw_deg", 0))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("layout", type=Path)
    parser.add_argument("--asset-root", default="/Game/Levels/Testing/ALCT/WangshuRaid")
    parser.add_argument("--trigger-half-size", type=float, nargs=3, default=(56, 60, 90))
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    layout = json.loads(args.layout.read_bytes())
    editor = u.get_editor_subsystem(u.UnrealEditorSubsystem)
    subsystem = u.get_editor_subsystem(u.EditorActorSubsystem)
    world = editor.get_editor_world()
    actors = subsystem.get_all_level_actors()
    if editor.get_game_world() or not any(a.actor_has_tag("alct:owner:geo_paper_" + layout["id"]) for a in actors):
        raise ValueError("Open the editor level built from this layout and end PIE first")
    mode = u.EditorAssetLibrary.load_blueprint_class(args.asset_root.rstrip("/") + "/BP_WangshuRaidMode")
    bay = u.EditorAssetLibrary.load_blueprint_class(args.asset_root.rstrip("/") + "/BP_WangshuExtractionBay")
    if not mode or not bay or min(args.trigger_half_size) <= 0:
        raise ValueError("Check generated Blueprint classes and trigger half-size")
    bay_types = {"fixed": bay, "random": u.EditorAssetLibrary.load_blueprint_class(args.asset_root.rstrip("/") + "/BP_WangshuScheduledBay"),
                 "condition": u.EditorAssetLibrary.load_blueprint_class(args.asset_root.rstrip("/") + "/BP_WangshuConditionalBay")}
    if not all(bay_types.values()):
        raise ValueError("Run create_variants.py before applying exit sockets")
    jobs = []
    for socket in layout["structures"]:
        if socket["role"] != "socket":
            continue
        for part in socket["components"]:
            cid = part["id"]
            if socket["id"].startswith("spawn_") and cid == "player_start":
                key, group = socket["id"][6:], "Wangshu.RaidStart"
            elif socket["id"].startswith("exit_") and cid in ("fixed", "random", "condition"):
                key, group = socket["id"][5:], "Wangshu.Exit"
            else:
                continue
            tag = group + "." + key
            matches = [a for a in actors if a.actor_has_tag(tag)]
            cls = u.PlayerStart if cid == "player_start" else bay_types[cid]
            valid = all(isinstance(a, u.PlayerStart) for a in matches) if cid == "player_start" else all(a.get_class() == cls for a in matches)
            if len(matches) > 1 or not valid:
                raise ValueError("Conflicting existing actor for " + tag)
            jobs.append((socket, part, key, group, tag, cls, matches))
    tags = [j[4] for j in jobs]
    if len(set(tags)) != len(tags) or {j[3] for j in jobs} != {"Wangshu.RaidStart", "Wangshu.Exit"}:
        raise ValueError("Expected distinct tagged spawn and exit sockets")
    with u.ScopedEditorTransaction("Apply Paper Layout raid points"):
        for socket, part, key, group, tag, cls, matches in jobs:
            position, rotation = transforms(socket, part)
            actor = matches[0] if matches else subsystem.spawn_actor_from_class(cls, position, rotation)
            if not actor:
                raise RuntimeError("Could not place " + tag)
            actor.modify()
            actor.set_actor_location_and_rotation(position, rotation, False, True)
            actor.set_actor_label(socket["label"])
            actor.set_editor_property("tags", list(dict.fromkeys([str(t) for t in actor.tags] + [group, tag])))
            if group == "Wangshu.RaidStart":
                actor.set_editor_property("player_start_tag", u.Name(key))
            else:


                box = actor.get_component_by_class(u.BoxComponent)
                box.modify()
                box.set_box_extent(u.Vector(*args.trigger_half_size), False)
                box.set_collision_profile_name("Trigger")
                box.set_editor_property("generate_overlap_events", True)
        settings = world.get_world_settings()
        settings.modify()
        settings.set_editor_property("default_game_mode", mode)
    if args.save and not u.EditorLoadingAndSavingUtils.save_map(world, world.get_path_name().split('.')[0]):
        raise RuntimeError("UE could not save the level")


if __name__ == "__main__":
    main()
