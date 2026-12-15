"""Batch Paper meshes at UE build time while keeping editable source components."""

from collections import defaultdict
from copy import deepcopy
from functools import lru_cache
import math

from alct.blockout import cross, digest, outline_area
from alct.geometry import compiled, stable_id
from alct.mesh_data import valid_shell

from .model import axes, transform
from .naming import cluster_name
from .scene import preview_mesh


CELL_CM = 2600
MAX_BOXES = 96
ROLES = {"structure", "furniture", "landmark", "roof", "wall"}


@lru_cache(maxsize=256)
def box_buffers(size):
    half = [value / 2 for value in size]
    return preview_mesh({"kind":"box"}, ([-value for value in half], half))


def box_mesh(boxes, center):
    shells = []
    for obj,size in boxes:
        mesh=box_buffers(tuple(size))
        pose = axes(obj)
        location=[a-b for a,b in zip(obj["location_cm"],center)]
        shells.append(([transform(point,pose,location) for point in mesh["vertices"]],
                       [(a,c,b) for a,b,c in mesh["triangles"]]))
    return combine_shells(shells, (0,0,0))


def combine_shells(shells, center):
    vertices, triangles, occupied = [], [], set()
    for points,faces in shells:
        local = [tuple(round(a-b,6) for a,b in zip(point,center)) for point in points]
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
        triangles.extend([[base+a,base+b,base+c] for a,b,c in faces])
    return {"kind":"mesh","vertices_cm":vertices,"triangles":triangles,"normal_angle_deg":40}


def prism_shell(shape):
    """Triangulate a simple extrusion cap using its original vertices."""
    outline=shape["outline_cm"]
    count=len(outline)
    boundary=list(range(count))
    if outline_area(outline)<0:
        boundary.reverse()
    ring=boundary.copy()
    caps=[]
    while len(ring)>3:
        for offset,b in enumerate(ring):
            a,c=ring[offset-1],ring[(offset+1)%len(ring)]
            pa,pb,pc=outline[a],outline[b],outline[c]
            if cross(pa,pb,pc)<=1e-8:
                continue
            if any(min(cross(pa,pb,outline[v]),cross(pb,pc,outline[v]),cross(pc,pa,outline[v]))>=-1e-8
                   for v in ring if v not in (a,b,c)):
                continue
            caps.append((a,b,c))
            del ring[offset]
            break
        else:
            return None
    caps.append(tuple(ring))
    height=shape["height_cm"]
    vertices=[(x,y,z) for z in (0,height) for x,y in outline]
    faces=[]
    for a,b,c in caps:
        faces.extend(((a,b,c),(a+count,c+count,b+count)))
    for a,b in zip(boundary,boundary[1:]+boundary[:1]):
        faces.extend(((a,b+count,b),(a,a+count,b+count)))
    return vertices,faces


def grouped_shell(obj, parent, shape):
    # Textured assets keep their native UVs. Recesses and building openings keep their own collision probes.
    if obj.get("material_path"):
        return None
    kind=shape["kind"]
    if kind=="box":
        mesh=box_buffers(tuple(shape["size_cm"]))
        vertices=mesh["vertices"]
        faces=[(a,c,b) for a,b,c in mesh["triangles"]]
    elif kind=="extrusion" and not (shape.get("holes_cm") or shape.get("recesses")):
        shell=prism_shell(shape)
        if shell is None:
            return None
        vertices,faces=shell
    else:
        return None
    rotation,location=axes(obj),obj["location_cm"]
    parent_rotation,parent_location=axes(parent),parent["location_cm"]
    return [transform(transform(p,rotation,location),parent_rotation,parent_location) for p in vertices],faces


def grouped_batches(layout, source, objects, definitions, document, keep_individual):
    groups={row["id"]:{"id":row["id"],"source_actors":0,"ue_actors":0} for row in layout.get("ue_actor_groups",())}
    assigned={"s_"+structure:row["id"] for row in layout.get("ue_actor_groups",()) for structure in row["structures"]}
    buckets=defaultdict(list)
    library_roots = {"s_" + row["id"] for row in layout["structures"] if row.get("library_id")}
    local_groups = {row["id"]: "s_" + row["structures"][0] for row in layout.get("ue_actor_groups", ())
                    if len(row["structures"]) == 1 and "s_" + row["structures"][0] in library_roots}
    for name,obj in sorted(source.items()):
        parent=obj.get("parent")
        key=assigned.get(parent)
        if key is None:
            continue
        stat=groups[key]
        stat["source_actors"]+=1
        stat["ue_actors"]+=1
        if obj["uuid"] not in keep_individual:
            frame = {"location_cm": [0, 0, 0]} if key in local_groups else source[parent]
            shell=grouped_shell(obj,frame,definitions[obj["definition"]])
            if shell is not None:
                # Explicit part boundaries must survive even a cross-structure actor group.
                partition = (parent, obj["part"]) if "part" in obj else ()
                buckets[key,obj.get("color_hex",""),partition].append((name,obj,shell))
    clusters=0
    for (key,color,partition),members in sorted(buckets.items()):
        batches=[[]]
        vertices=triangles=0
        for member in members:
            points,faces=member[2]
            if vertices+len(points)>8192 or triangles+len(faces)>16384:
                batches.append([])
                vertices=triangles=0
            batches[-1].append(member)
            vertices+=len(points)
            triangles+=len(faces)
        for index,batch in enumerate(batches):
            if len(batch)<2:
                continue
            bucket_id = digest([color, [row[0] for row in batch]])[:10] if partition else digest(color)[:6]
            name=f"batch_{key}_{bucket_id}_{index+1:02d}"
            ident=stable_id(document,name)
            if ident in keep_individual:
                continue
            buffers=[row[2] for row in batch]
            bounds=zip(*(p for vertices,_ in buffers for p in vertices))
            center=[round((min(a)+max(a))/2,6) for a in bounds]
            shape=combine_shells(buffers,center)
            if shape is None or not valid_shell(shape["vertices_cm"],shape["triangles"]):
                continue
            definition="g_"+digest(shape)[:24]
            definitions[definition]=shape
            objects[name]={"uuid":ident,"definition":definition,"location_cm":center,
                           "cluster_sources":[obj["uuid"] for _,obj,_ in batch]}
            objects[name].update(cluster_name(batch, index+1))
            if key in local_groups:
                objects[name]["parent"] = local_groups[key]
            if color:
                objects[name]["color_hex"]=color
            for alias,_,_ in batch:
                del objects[alias]
            groups[key]["ue_actors"]-=len(batch)-1
            clusters+=1
    return assigned,list(groups.values()),clusters


def cluster(layout, content, revision, keep_individual=(), *, combine_boxes=True):
    source = content["objects"]
    materialized = deepcopy(content)
    objects, definitions = materialized["objects"], materialized["definitions"]
    document = "paper_"+layout["id"]
    assigned, actor_groups, clusters=grouped_batches(layout,source,objects,definitions,document,keep_individual)
    roles = {"s_"+row["id"]:row["role"] for row in layout["structures"]}
    buckets = defaultdict(list)
    for name,obj in source.items():
        group = obj.get("parent")
        shape = content["definitions"][obj["definition"]]
        if (not combine_boxes or group in assigned or obj["uuid"] in keep_individual
                or roles.get(group) not in ROLES or shape["kind"]!="box"):
            continue
        size = shape["size_cm"]
        if max(size)>CELL_CM:
            continue
        xyz = tuple(math.floor(value/CELL_CM) for value in obj["location_cm"])
        material = obj.get("material_path", "")
        color = obj.get("color_hex", "")
        key = (group,xyz,material,color)
        buckets[key + ((obj["part"],) if "part" in obj else ())].append((name,obj,size))
    for key,items in sorted(buckets.items()):
        group,xyz,material,color = key[:4]
        items.sort(key=lambda t:t[0])
        for index in range(0,len(items),MAX_BOXES):
            members = items[index:index+MAX_BOXES]
            if len(members)<2:
                continue
            identity = [key[:4], [row[0] for row in members]] if len(key) > 4 else [key, index]
            name = "m_"+digest(identity)[:24]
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
            objects[name].update(cluster_name(members, index//MAX_BOXES+1))
            objects[name].update({k:v for k,v in (("material_path",material),("color_hex",color)) if v})
            for alias,_,_ in members:
                del objects[alias]
            clusters += 1
    used = {obj["definition"] for obj in objects.values()}
    materialized["definitions"] = {key:value for key,value in definitions.items() if key in used}
    optimized = compiled(document, revision, materialized)
    return materialized, optimized, {"source_actors":len(source),"ue_actors":len(objects),
                                      "geometry_clusters":clusters,"actor_reduction":len(source)-len(objects),
                                      **({"actor_groups":actor_groups} if actor_groups else {})}
