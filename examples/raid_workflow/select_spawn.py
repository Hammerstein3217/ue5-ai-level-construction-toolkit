"""Rank spawn positions within each nominated region of an ALCT paper draft."""
import argparse
import json
import math
from pathlib import Path
from statistics import median
import sys

from shapely import LineString, Point, Polygon, union_all
from shapely.prepared import prep

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from alct_layout.model import compile_layout, geometry


def candidates(region, parts, structures, seed):
    floor = region["floor_z_cm"]
    room = Polygon(region["outline_cm"])
    local = room.buffer(2600)
    solids, opaque = [], []
    for part in parts:
        if part["role"] in {"floor", "roof", "socket"} or len(part["polygon"]) < 3:
            continue
        low, high = part["z"]
        if low > floor + 195 or high < floor + 7:
            continue
        footprint = Polygon(part["polygon"])
        if not footprint.intersects(local):
            continue
        solids.append(footprint)
        material = structures[part["structure"], part["component"]].get("material_path", "")
        if low < floor + 145 < high and "glass" not in material.lower():
            opaque.append(footprint)
    obstacles = union_all(solids)
    walk = room.buffer(-57).difference(obstacles.buffer(57))
    areas = [walk] if walk.geom_type == "Polygon" else list(walk.geoms)
    areas = [a for a in areas if a.geom_type == "Polygon" and not a.is_empty]
    if not areas:
        return
    area = min(areas, key=lambda a: a.distance(Point(seed[:2])))
    interior = prep(area)
    walls = union_all(opaque)
    directions = [(math.cos(math.radians(j)), math.sin(math.radians(j))) for j in range(0, 360, 10)]
    for x in range(math.ceil(area.bounds[0]/75)*75, math.ceil(area.bounds[2]), 75):
        for y in range(math.ceil(area.bounds[1]/75)*75, math.ceil(area.bounds[3]), 75):
            point = Point(x, y)
            gap = obstacles.distance(point)
            if not interior.covers(point) or not 85 < gap < 174:
                continue
            distances, facings = [], []
            for j, (dx, dy) in enumerate(directions):
                sight = walls.intersection(LineString([(x, y), (x + dx*2200, y + dy*2200)]))
                dist = 2200 if sight.is_empty else point.distance(sight)
                distances.append(dist)
                if interior.covers(LineString([(x, y), (x + dx*235, y + dy*235)])):
                    facings.append((abs(dist-550), j*10))
            if facings:
                score = (60*sum(d > 800 for d in distances) + 10*sum(d > 450 for d in distances)
                         + 0.1*median(distances) + 0.08*abs(gap-125))
                yield score, [x, y, floor+100], min(facings)[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("layout", type=Path)
    parser.add_argument("seeds", type=Path, help="List of objects with region id and pos [x,y,z] in cm")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    layout = json.loads(args.layout.read_bytes())
    seeds = json.loads(args.seeds.read_bytes())
    structures = {(s["id"], p["id"]): p for s in layout["structures"] for p in s["components"]}
    regions = {r["id"]: r for r in layout["regions"]}
    parts = geometry(layout, compile_layout(layout)[1])
    result = []
    for seed in seeds:
        best = min(candidates(regions[seed["id"]], parts, structures, seed["pos"]), default=None)
        if best is None:
            raise ValueError(f"No candidate with standing clearance in {seed['id']}")
        result.append({"id": seed["id"], "pos": best[1], "yaw": best[2]})
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)


if __name__ == "__main__":
    main()
