"""Derive human-readable actor names and logical parts from Paper source."""
from collections import Counter

from alct.outliner import readable, segment

ROLES = {"floor": "地坪", "wall": "墙体", "roof": "屋面", "structure": "构筑物",
         "furniture": "陈设", "landmark": "地标", "socket": "定位点", "ramp": "坡道", "stairs": "楼梯"}


def unique_name(text, counts, limit=80):
    key = text[:limit].strip()
    counts[key] += 1
    suffix = "" if counts[key] == 1 else f" · {counts[key]:02}"
    return key[:limit-len(suffix)].rstrip() + suffix


def structure_names(layout, structures):
    regions = {r["id"]: segment(r["label"], r["id"]) for r in layout["regions"]}
    root = segment(layout["title"], layout["id"])
    counts = Counter()
    for row in structures:
        category = segment(row.get("category", ""), ROLES[row["role"]])
        ident = readable(row["id"], "")
        fallback = category + " · " + ident if ident else category
        name = unique_name(readable(row["label"], fallback), counts, 48)
        path = [root, regions[row["region"]], category]
        yield row, {"label": name, "folders": path}


def component_name(parent, part, counts):
    group = segment(part.get("part", ""), "")
    label = readable(part["label"], readable(part["id"], "构件").replace("_", " "))
    caption = group + " · " + label if group else label
    return {"label": unique_name(caption, counts),
            "folders": [*parent["folders"], segment(parent["label"], "组件"), *([group] if group else [])]}


def cluster_name(members, index):
    names = [obj["outliner"] for _, obj, _ in members if "outliner" in obj]
    if not names:
        return {}
    folders = names[0]["folders"]
    for item in names[1:]:
        path = item["folders"]
        for i in range(min(len(folders), len(path))):
            if folders[i] != path[i]:
                folders = folders[:i]
                break
        else:
            folders = folders[:len(path)]
    label = names[0]["label"] if len(folders) >= 4 else "组合构件"
    return {"outliner": {"label": f"{label[:52]}等 {len(members)} 件 · {index:02}", "folders": folders}}
