"""Batch same-material Paper boxes at UE build time without changing the editable layout."""

from collections import defaultdict
from copy import deepcopy
from functools import lru_cache
import math

from alct.blockout import digest
from alct.geometry import compiled, stable_id

from .model import axes, transform
from .scene import preview_mesh


CELL_CM = 2600
MAX_BOXES = 96
ROLES = {"structure", "furniture", "landmark", "roof", "wall"}


@lru_cache(maxsize=256)
def box_buffers(size):
    half = [value / 2 for value in size]
    return preview_mesh({"kind":"box"}, ([-value for value in half], half))


def box_mesh(boxes, center):
    vertices, triangles, occupied = [], [], set()
    for obj, size in boxes:
        mesh = box_buffers(tuple(size))
        pose = axes(obj)
        loc = [a-b for a,b in zip(obj["location_cm"], center)]
        local = [tuple(round(x, 6) for x in transform(point, pose, loc)) for point in mesh["vertices"]]
        # Keep touching shells independent. Exact duplicate positions are rejected by the mesh validator.
        nudge = 0
        while any(point in occupied for point in local):
            nudge += 1
            local = [(x,y,round(z+.001,6)) for x,y,z in local]
        if nudge > 20:
            return None
        base = len(vertices)
        occupied.update(local)
        vertices.extend([list(point) for point in local])
        triangles.extend([[base+a,base+c,base+b] for a,b,c in mesh["triangles"]])
    return {"kind":"mesh","vertices_cm":vertices,"triangles":triangles,"normal_angle_deg":40}


def cluster(layout, content, revision, keep_individual=()):
    source = content["objects"]
    materialized = deepcopy(content)
    objects, definitions = materialized["objects"], materialized["definitions"]
    roles = {"s_"+row["id"]:row["role"] for row in layout["structures"]}
    buckets = defaultdict(list)
    for name,obj in source.items():
        group = obj.get("parent")
        shape = content["definitions"][obj["definition"]]
        if obj["uuid"] in keep_individual or roles.get(group) not in ROLES or shape["kind"]!="box":
            continue
        size = shape["size_cm"]
        if max(size)>CELL_CM:
            continue
        xyz = tuple(math.floor(value/CELL_CM) for value in obj["location_cm"])
        material = obj.get("material_path", "")
        color = obj.get("color_hex", "")
        buckets[(group,xyz,material,color)].append((name,obj,size))
    clusters = saved = 0
    document = "paper_"+layout["id"]
    for key,items in sorted(buckets.items()):
        group,xyz,material,color = key
        items.sort(key=lambda t:t[0])
        for index in range(0,len(items),MAX_BOXES):
            members = items[index:index+MAX_BOXES]
            if len(members)<2:
                continue
            name = "m_"+digest([key,index])[:24]
            ident = stable_id(document, name)
            if ident in keep_individual:
                continue
            center = [(axis+.5)*CELL_CM for axis in xyz]
            shape = box_mesh([(obj,size) for _,obj,size in members],center)
            if shape is None:
                continue
            definition = "g_"+digest(shape)[:24]
            definitions[definition] = shape
            objects[name] = {"uuid":ident,"definition":definition,"parent":group,"location_cm":center,
                             "cluster_sources":[obj["uuid"] for _,obj,_ in members]}
            objects[name].update({k:v for k,v in (("material_path",material),("color_hex",color)) if v})
            for alias,_,_ in members:
                del objects[alias]
            clusters += 1
            saved += len(members)-1
    used = {obj["definition"] for obj in objects.values()}
    materialized["definitions"] = {key:value for key,value in definitions.items() if key in used}
    optimized = compiled(document, revision, materialized)
    return materialized, optimized, {"source_actors":len(source),"ue_actors":len(objects),
                                      "geometry_clusters":clusters,"actor_reduction":saved}
