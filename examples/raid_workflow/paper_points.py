"""Write Unreal raid actors into a copy of an editable ALCT Paper Layout.

In the UE editor console: py "<script>" "<layout.json>" "<new-layout.json>"
The current editor world supplies the actors. Input and output use UTF-8.
"""
import argparse
import copy
import json
import math
from pathlib import Path


def tagged_points(actors, unreal):
    """Read the persistent editor world, including the exit mode and box size."""
    points = {}
    groups = ("RaidStart", "Exit", "BayLight", "WorkLight")
    for actor in actors:
        for group in groups:
            prefix = "Wangshu." + group + "."
            keys = [str(tag)[len(prefix):] for tag in actor.tags if str(tag).startswith(prefix)]
            if not keys:
                continue
            if len(keys) != 1 or (group, keys[0]) in points:
                raise ValueError(f"Ambiguous actor tag {prefix}{keys}")
            value = dict(label=actor.get_actor_label(), location=list(actor.get_actor_location().to_tuple()),
                         yaw=actor.get_actor_rotation().yaw)
            if group == "RaidStart" and not isinstance(actor, unreal.PlayerStart):
                raise ValueError(f"Expected PlayerStart at {prefix}{keys[0]}")
            if group == "Exit":
                box = actor.get_component_by_class(unreal.BoxComponent)
                value["size"] = [round(2 * v, 3) for v in box.get_unscaled_box_extent().to_tuple()]
                if actor.get_editor_property("NeedsCondition"):
                    value["mode"] = "condition"
                elif actor.get_editor_property("RandomService"):
                    value["mode"] = "random"
                else:
                    value["mode"] = "fixed"
            if group in ("BayLight", "WorkLight"):
                light = actor.get_component_by_class(unreal.PointLightComponent)
                value["intensity"] = light.get_editor_property("intensity")
                value["radius"] = light.get_editor_property("attenuation_radius")
            points[group, keys[0]] = value
    return points


def component(parent, key, label, point):
    angle = math.radians(parent["yaw_deg"])
    dx, dy, dz = [p - o for p, o in zip(point["location"], parent["location_cm"])]
    local = [math.cos(angle)*dx + math.sin(angle)*dy, -math.sin(angle)*dx + math.cos(angle)*dy, dz]
    return dict(id=key, label=label, location_cm=[round(v, 5) for v in local],
                yaw_deg=round((point["yaw"] - parent["yaw_deg"] + 180) % 360 - 180, 5),
                shape={"kind": "anchor"})


def write_points(source, points):
    layout = copy.deepcopy(source)
    regions = {r["id"]: r for r in layout["regions"]}
    existing = {s["id"]: i for i, s in enumerate(layout["structures"])}
    if not any(group == "RaidStart" for group, key in points):
        raise ValueError("No tagged raid starts in the current world")
    if not any(group == "Exit" for group, key in points):
        raise ValueError("No tagged exits in the current world")
    for group, key in sorted(points):
        if group in ("BayLight", "WorkLight"):
            if ("Exit", key) not in points:
                raise ValueError(f"Orphan light {group}.{key}")
            continue
        spawn = group == "RaidStart"
        point = points[group, key]
        region = key if spawn else "evac_" + key
        sid = ("spawn_" if spawn else "exit_") + key
        if region not in regions or len(sid) > 24:
            raise ValueError(f"Cannot bind {sid} to region {region}")
        intent = "Tagged random player start. Local X is the initial facing direction." if spawn else (
            regions[region]["function"] + " Trigger size in local XYZ (cm): " + str(point["size"])
        )
        obj = dict(id=sid, region=region, label=point["label"], intent=intent, role="socket",
                   location_cm=point["location"], yaw_deg=point["yaw"], components=[])
        obj["components"].append(component(obj, "player_start" if spawn else point["mode"], point["label"], point))
        if not spawn:
            for light_group, cid in (("BayLight", "equipment_light"), ("WorkLight", "work_light")):
                lamp = points.get((light_group, key))
                if lamp:
                    label = f"{lamp['label']} ({lamp['intensity']:g}, R={lamp['radius']:g} cm)"
                    obj["components"].append(component(obj, cid, label, lamp))
        if sid in existing:
            index = existing[sid]
            if layout["structures"][index]["role"] != "socket":
                raise ValueError(f"{sid} belongs to a non-socket structure")
            layout["structures"][index] = obj
        else:
            layout["structures"].append(obj)
        for building in layout.get("building_access", []):
            for level in building["levels"]:
                if region in level["regions"] and sid not in level["structures"]:
                    level["structures"].append(sid)
    return layout


def main():
    import unreal
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    result = write_points(json.loads(args.source.read_bytes()),
                          tagged_points(subsystem.get_all_level_actors(), unreal))
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()
